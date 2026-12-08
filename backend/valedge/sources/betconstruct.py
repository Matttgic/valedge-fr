"""Collecteur BetConstruct Swarm WebSocket pour Vbet.fr et OlyBet.fr (agréés ANJ)."""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from curl_cffi.requests import Session

from valedge.config import HORIZON_HOURS
from valedge.models import BookQuote
from valedge.sources.base import (
    FetchResult,
    build_bookmaker_links,
    parse_utc_dt,
    safe_float,
    safe_odds,
)
from valedge.sources.winamax import recv_bounded

SITES: dict[str, dict[str, Any]] = {
    "vbet": {
        "bookmaker": "vbet",
        "label": "Vbet",
        "url": "wss://swarm-2.vbet.fr",
        "origin": "https://www.vbet.fr",
        "site_id": 277,
    },
    "olybet": {
        "bookmaker": "olybet",
        "label": "OlyBet",
        "url": "wss://eu-swarm-reverse.betconstruct.com/",
        "origin": "https://sports.olybet.fr",
        "site_id": 18769041,
    },
}

SPORTS_BC: dict[str, str] = {
    "Soccer": "football",
    "Tennis": "tennis",
    "Basketball": "basket",
    "IceHockey": "hockey",
    "Handball": "handball",
    "Volleyball": "volley",
    "RugbyUnion": "rugby",
    "AmericanFootball": "football_americain",
    "Baseball": "baseball",
}

MARKET_TYPES = [
    "P1XP2",
    "P1P2",
    "OverUnder",
    "MatchTotal",
    "MatchTotal2",
    "TotalPointsOver/Under",
    "TotalGamesOver/Under",
    "AsianHandicap",
    "Handicap",
    "MatchHandicap",
    "MatchHandicap2",
    "BothTeamsToScore",
    "DrawNoBet",
    "MatchResultEP",
    "Team1OverUnder",
    "Team2OverUnder",
    "HalfTimeResult",
    "TotalbySets",
    "FirstHalfOverUnder",
]


def _ws_req(ws: Any, payload: dict[str, Any], deadline: float) -> dict[str, Any]:
    rid = payload["rid"]
    ws.send_str(json.dumps(payload, separators=(",", ":")))
    while True:
        txt = recv_bounded(ws, deadline)
        try:
            doc = json.loads(txt)
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("rid") == rid:
            return doc


def _parse_game_markets(
    bookmaker: str,
    label: str,
    sport: str,
    league: str,
    game: dict[str, Any],
    markets: dict[str, Any] | list[Any],
    now: datetime,
) -> list[BookQuote]:
    home = str(game.get("team1_name") or "").strip()
    away = str(game.get("team2_name") or "").strip()
    if not home or not away:
        return []
    ko = parse_utc_dt(game.get("start_ts"))
    if not ko:
        return []
    gid = str(game.get("id"))
    url, sec_url = build_bookmaker_links(bookmaker, gid, sport, league, home, away)

    mkt_list = list(markets.values()) if isinstance(markets, dict) else (markets if isinstance(markets, list) else [])
    quotes: list[BookQuote] = []
    seen: set[tuple] = set()

    def add(mname: str, per: str, ln: float | None, oc: str, odds: float, ep: bool = False) -> None:
        k = (mname, per, ln, oc)
        if k in seen:
            return
        seen.add(k)
        quotes.append(
            BookQuote(
                bookmaker=bookmaker,
                bookmaker_label=label,
                sport=sport,
                league=league,
                match_id=f"{bookmaker}|{gid}",
                home=home,
                away=away,
                kickoff=ko,
                market=mname,
                period=per,
                line=ln,
                outcome=oc,
                odds=odds,
                collected_at=now,
                url=url,
                secondary_url=sec_url,
                ep_included=ep,
            )
        )

    for m in mkt_list:
        if not isinstance(m, dict):
            continue
        tp = str(m.get("type") or "").strip()
        mname_raw = str(m.get("name") or "").lower()
        base_val = safe_float(m.get("base"))
        evs = list((m.get("event") or {}).values()) if isinstance(m.get("event"), dict) else list(m.get("event") or [])

        if tp in ("P1XP2", "HalfTimeResult"):
            per = "MT1" if tp == "HalfTimeResult" else ("TEMPS_REG" if sport == "hockey" else "MATCH")
            for ev in evs:
                odds = safe_odds(ev.get("price"))
                et = str(ev.get("type") or "")
                oc = {"P1": "DOM", "W1": "DOM", "X": "NUL", "Draw": "NUL", "P2": "EXT", "W2": "EXT"}.get(et)
                if not oc:
                    nm = str(ev.get("name") or "").strip().lower()
                    oc = "NUL" if nm in ("nul", "x", "match nul") else ("DOM" if nm == home.lower() else ("EXT" if nm == away.lower() else None))
                if odds and oc:
                    add("RESULTAT_1N2", per, None, oc, odds)
        elif tp == "P1P2":
            for ev in evs:
                odds = safe_odds(ev.get("price"))
                et = str(ev.get("type") or "")
                oc = {"P1": "DOM", "W1": "DOM", "P2": "EXT", "W2": "EXT"}.get(et)
                if not oc:
                    nm = str(ev.get("name") or "").strip().lower()
                    oc = "DOM" if nm == home.lower() else ("EXT" if nm == away.lower() else None)
                if odds and oc:
                    add("VAINQUEUR", "MATCH", None, oc, odds)
        elif tp == "DrawNoBet":
            for ev in evs:
                odds = safe_odds(ev.get("price"))
                et = str(ev.get("type") or "")
                oc = {"P1": "DOM", "W1": "DOM", "P2": "EXT", "W2": "EXT"}.get(et)
                if odds and oc:
                    add("DRAW_NO_BET", "MATCH", None, oc, odds)
        elif tp in (
            "OverUnder",
            "MatchTotal",
            "MatchTotal2",
            "TotalPointsOver/Under",
            "TotalGamesOver/Under",
            "FirstHalfOverUnder",
            "TotalbySets",
            "Team1OverUnder",
            "Team2OverUnder",
        ):
            if base_val is None:
                continue
            per = "MT1" if tp == "FirstHalfOverUnder" else "MATCH"
            if tp == "Team1OverUnder":
                mname = "TOTAL_DOM"
            elif tp == "Team2OverUnder":
                mname = "TOTAL_EXT"
            elif tp == "TotalbySets" or (sport == "tennis" and "set" in mname_raw):
                mname = "SETS_TOTAL"
            elif sport == "tennis" or tp == "TotalGamesOver/Under":
                mname = "JEUX_TOTAL"
            elif sport == "volley" and tp == "TotalPointsOver/Under":
                mname = "POINTS_TOTAL"
            else:
                mname = "TOTAL"
            for ev in evs:
                odds = safe_odds(ev.get("price"))
                et = str(ev.get("type") or "").lower()
                nm = str(ev.get("name") or "").lower()
                oc = "PLUS" if (et == "over" or "plus" in nm) else ("MOINS" if (et == "under" or "moins" in nm) else None)
                if odds and oc:
                    add(mname, per, base_val, oc, odds)
        elif tp in ("AsianHandicap", "Handicap", "MatchHandicap", "MatchHandicap2"):
            if len(evs) != 2:
                continue
            if sport == "tennis":
                if "set" in mname_raw:
                    mname = "SETS_HANDICAP"
                elif "jeu" in mname_raw or "game" in mname_raw:
                    mname = "JEUX_HANDICAP"
                else:
                    continue
            elif sport == "volley":
                if "set" in mname_raw and "point" not in mname_raw:
                    mname = "SETS_HANDICAP"
                elif "point" in mname_raw:
                    mname = "POINTS_HANDICAP"
                else:
                    continue
            else:
                mname = "HANDICAP"
            home_ev = next((e for e in evs if str(e.get("type") or "").lower() in ("home", "p1", "w1")), None)
            away_ev = next((e for e in evs if str(e.get("type") or "").lower() in ("away", "p2", "w2")), None)
            home_line = safe_float(home_ev.get("base")) if isinstance(home_ev, dict) and home_ev.get("base") is not None else base_val
            if home_line is None and isinstance(away_ev, dict) and away_ev.get("base") is not None:
                aw_l = safe_float(away_ev.get("base"))
                home_line = -aw_l if aw_l is not None else None
            if home_line is None:
                continue
            for ev in evs:
                odds = safe_odds(ev.get("price"))
                et = str(ev.get("type") or "").lower()
                oc = "DOM" if et in ("home", "p1", "w1") else ("EXT" if et in ("away", "p2", "w2") else None)
                if odds and oc:
                    add(mname, "MATCH", home_line, oc, odds)
        elif tp == "BothTeamsToScore":
            for ev in evs:
                odds = safe_odds(ev.get("price"))
                et = str(ev.get("type") or "").lower()
                nm = str(ev.get("name") or "").strip().lower()
                oc = "YES" if (et == "yes" or nm == "oui") else ("NO" if (et == "no" or nm == "non") else None)
                if odds and oc:
                    add("BOTH_TEAMS_TO_SCORE", "MATCH", None, oc, odds)
        elif tp == "MatchResultEP" and sport == "football":
            for ev in evs:
                odds = safe_odds(ev.get("price"))
                nm = str(ev.get("name") or "").strip()
                oc = "DOM" if nm == "W1" else ("EXT" if nm == "W2" else None)
                if odds and oc:
                    add("RESULTAT_1N2", "MATCH", None, oc, odds, ep=True)

    return quotes


def collect_betconstruct(site_key: str, horizon_h: float = HORIZON_HOURS, timeout_s: float = 35.0) -> FetchResult:
    cfg = SITES[site_key]
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    now = datetime.now(UTC)
    quotes: list[BookQuote] = []
    seen_matches: set[str] = set()
    errors: list[str] = []
    ws = None

    try:
        sess = Session(impersonate="chrome")
        ws = sess.ws_connect(cfg["url"], headers={"Origin": cfg["origin"]}, timeout=7.0)
        ses_rep = _ws_req(
            ws,
            {
                "command": "request_session",
                "params": {"site_id": cfg["site_id"], "language": "fra", "source": 42},
                "rid": "ses",
            },
            min(deadline, time.monotonic() + 5.0),
        )
        if ses_rep.get("code") != 0:
            raise OSError(f"request_session code={ses_rep.get('code')}")

        now_ts = int(now.timestamp())
        max_ts = int((now + timedelta(hours=horizon_h)).timestamp())

        rep_games = _ws_req(
            ws,
            {
                "command": "get",
                "params": {
                    "source": "betting",
                    "what": {
                        "sport": ["alias"],
                        "competition": ["name"],
                        "game": ["id", "team1_name", "team2_name", "start_ts"],
                    },
                    "where": {
                        "sport": {"alias": {"@in": list(SPORTS_BC.keys())}},
                        "game": {"type": {"@in": [0, 2]}, "start_ts": {"@gt": now_ts, "@lt": max_ts}},
                    },
                },
                "rid": "games",
            },
            min(deadline, time.monotonic() + 7.0),
        )

        games_meta: dict[int, tuple[str, str, dict]] = {}
        data_sp = (((rep_games.get("data") or {}).get("data") or {}).get("sport") or {})
        for sp in data_sp.values():
            if not isinstance(sp, dict):
                continue
            sport_norm = SPORTS_BC.get(str(sp.get("alias") or ""))
            if not sport_norm:
                continue
            for comp in (sp.get("competition") or {}).values():
                if not isinstance(comp, dict):
                    continue
                league = str(comp.get("name") or "")
                for g in (comp.get("game") or {}).values():
                    if isinstance(g, dict) and g.get("id") and g.get("team1_name") and g.get("team2_name"):
                        games_meta[int(g["id"])] = (sport_norm, league, g)

        sorted_games = sorted(games_meta.items(), key=lambda x: float(x[1][2].get("start_ts") or 0.0))[:420]
        for idx in range(0, len(sorted_games), 30):
            if time.monotonic() >= deadline - 1.5:
                break
            batch_ids = [gid for gid, _ in sorted_games[idx : idx + 30]]
            try:
                rep_m = _ws_req(
                    ws,
                    {
                        "command": "get",
                        "params": {
                            "source": "betting",
                            "what": {
                                "game": ["id", "team1_name", "team2_name", "start_ts"],
                                "market": ["type", "name", "base"],
                                "event": ["name", "type", "price", "base"],
                            },
                            "where": {
                                "game": {"id": {"@in": batch_ids}},
                                "market": {"type": {"@in": MARKET_TYPES}},
                            },
                        },
                        "rid": f"m_{idx}",
                    },
                    min(deadline, time.monotonic() + 5.0),
                )
            except TimeoutError:
                continue
            gm_data = (((rep_m.get("data") or {}).get("data") or {}).get("game") or {})
            for gid_s, gm_obj in gm_data.items():
                if not isinstance(gm_obj, dict):
                    continue
                meta = games_meta.get(int(gid_s))
                if not meta:
                    continue
                sport_norm, league, g_info = meta
                qs = _parse_game_markets(
                    cfg["bookmaker"],
                    cfg["label"],
                    sport_norm,
                    league,
                    {**g_info, **gm_obj},
                    gm_obj.get("market") or {},
                    now,
                )
                for q in qs:
                    seen_matches.add(q.match_id)
                quotes.extend(qs)

    except Exception as exc:
        errors.append(type(exc).__name__)
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name=cfg["bookmaker"],
        display_name=cfg["label"],
        role="bookmaker",
        ok=len(quotes) > 0,
        book_quotes=quotes,
        matches_count=len(seen_matches),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes else None,
    )
