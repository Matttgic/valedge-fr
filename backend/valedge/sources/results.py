"""Collecteur gratuit de résultats finaux pour auto-règlement (ESPN Scoreboard API + NHL API)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from valedge.math.matching import match_pair_score
from valedge.sources.base import parse_utc_dt

ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"
ESPN_PATHS: dict[str, list[str]] = {
    "football": ["soccer/all"],
    "basket": ["basketball/nba", "basketball/wnba"],
    "hockey": ["hockey/nhl"],
    "football_americain": ["football/nfl"],
    "baseball": ["baseball/mlb"],
    "tennis": ["tennis/atp", "tennis/wta"],
}


@dataclass
class MatchScore:
    sport: str
    home: str
    away: str
    kickoff: datetime
    home_score: float
    away_score: float
    reg_home_score: float | None = None
    reg_away_score: float | None = None
    source: str = "espn"
    retired: bool = False


def fetch_recent_results(days_back: int = 2) -> list[MatchScore]:
    """Récupère les matchs terminés des N derniers jours depuis ESPN et la NHL officielle."""
    now = datetime.now(UTC)
    dates = [(now - timedelta(days=d)).strftime("%Y%m%d") for d in range(days_back + 1)]
    out: list[MatchScore] = []

    with httpx.Client(timeout=10.0) as client:
        for sport, paths in ESPN_PATHS.items():
            for path in paths:
                for d_str in dates:
                    try:
                        r = client.get(f"{ESPN_BASE}/{path}/scoreboard", params={"dates": d_str})
                        if r.status_code != 200:
                            continue
                        doc = r.json()
                        for ev in doc.get("events") or []:
                            if not isinstance(ev, dict):
                                continue
                            if sport == "tennis":
                                for grp in ev.get("groupings") or []:
                                    for comp in grp.get("competitions") or []:
                                        ms = _parse_espn_comp(comp, sport)
                                        if ms:
                                            out.append(ms)
                            else:
                                for comp in ev.get("competitions") or []:
                                    ms = _parse_espn_comp(comp, sport)
                                    if ms:
                                        out.append(ms)
                    except Exception:
                        continue

        # NHL Officiel (temps réglementaire vs prolongation/shootout)
        for d in range(days_back + 1):
            d_iso = (now - timedelta(days=d)).strftime("%Y-%m-%d")
            try:
                r = client.get(f"https://api-web.nhle.com/v1/score/{d_iso}")
                if r.status_code != 200:
                    continue
                for g in (r.json() or {}).get("games") or []:
                    if g.get("gameState") not in ("OFF", "FINAL"):
                        continue
                    ht = (g.get("homeTeam") or {})
                    at = (g.get("awayTeam") or {})
                    hname = (ht.get("name") or {}).get("default") or ht.get("abbrev")
                    aname = (at.get("name") or {}).get("default") or at.get("abbrev")
                    ko = parse_utc_dt(g.get("startTimeUTC"))
                    hs, as_ = ht.get("score"), at.get("score")
                    if hname and aname and ko and hs is not None and as_ is not None:
                        period_type = str((g.get("gameOutcome") or {}).get("lastPeriodType") or "REG")
                        reg_h, reg_a = float(hs), float(as_)
                        if period_type in ("OT", "SO"):
                            # En NHL, le perdant en OT/SO a le même score réglementaire que le gagnant
                            reg_min = min(reg_h, reg_a)
                            reg_h, reg_a = reg_min, reg_min
                        out.append(
                            MatchScore(
                                sport="hockey",
                                home=str(hname),
                                away=str(aname),
                                kickoff=ko,
                                home_score=float(hs),
                                away_score=float(as_),
                                reg_home_score=reg_h,
                                reg_away_score=reg_a,
                                source="nhl_official",
                            )
                        )
            except Exception:
                continue

    return out


def _parse_espn_comp(comp: dict[str, Any], sport: str) -> MatchScore | None:
    if not isinstance(comp, dict):
        return None
    status_name = str(((comp.get("status") or {}).get("type") or {}).get("name") or "")
    if status_name not in ("STATUS_FULL_TIME", "STATUS_FINAL", "STATUS_RETIRED"):
        return None
    ko = parse_utc_dt(comp.get("date"))
    if not ko:
        return None
    comps = comp.get("competitors") or []
    if len(comps) != 2:
        return None
    home_c = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
    away_c = next((c for c in comps if c.get("homeAway") == "away"), comps[1])

    def _cname(c: dict) -> str:
        return str((c.get("team") or {}).get("displayName") or (c.get("athlete") or {}).get("displayName") or "").strip()

    home, away = _cname(home_c), _cname(away_c)
    if not home or not away:
        return None
    try:
        hs = float(home_c.get("score"))
        as_ = float(away_c.get("score"))
    except (TypeError, ValueError):
        return None
    return MatchScore(
        sport=sport,
        home=home,
        away=away,
        kickoff=ko,
        home_score=hs,
        away_score=as_,
        reg_home_score=hs if sport == "football" else None,
        reg_away_score=as_ if sport == "football" else None,
        source="espn",
        retired=(status_name == "STATUS_RETIRED"),
    )


def settle_bet_against_results(
    bet: dict[str, Any], results: list[MatchScore]
) -> tuple[str, str, str] | None:
    """Retourne `(status, score_text, source)` si le pari est réglable, sinon None."""
    ko = parse_utc_dt(bet.get("kickoff"))
    if not ko:
        return None
    sport = str(bet["sport"])
    home = str(bet["home"])
    away = str(bet["away"])
    market = str(bet["market"])
    period = str(bet["period"])
    outcome = str(bet["outcome"])
    line = bet.get("line")

    for res in results:
        if res.sport != sport:
            continue
        m = match_pair_score(home, away, ko, res.home, res.away, res.kickoff, sport=sport, min_side=0.75, min_avg=0.82)
        if not m:
            continue
        _score, inverted = m
        if res.retired and sport == "tennis":
            return "void", "Abandon", res.source

        hs, as_ = (res.away_score, res.home_score) if inverted else (res.home_score, res.away_score)
        if period == "TEMPS_REG" and res.reg_home_score is not None and res.reg_away_score is not None:
            hs, as_ = (res.reg_away_score, res.reg_home_score) if inverted else (res.reg_home_score, res.reg_away_score)

        score_txt = f"{int(hs)}-{int(as_)}"
        if market in ("RESULTAT_1N2", "VAINQUEUR"):
            winner = "DOM" if hs > as_ else ("EXT" if as_ > hs else "NUL")
            if market == "VAINQUEUR" and winner == "NUL":
                return "void", score_txt, res.source
            return ("won" if outcome == winner else "lost"), score_txt, res.source
        if market == "DRAW_NO_BET":
            if hs == as_:
                return "void", score_txt, res.source
            winner = "DOM" if hs > as_ else "EXT"
            return ("won" if outcome == winner else "lost"), score_txt, res.source
        if market == "BOTH_TEAMS_TO_SCORE":
            btts = hs > 0 and as_ > 0
            won = (outcome == "YES" and btts) or (outcome == "NO" and not btts)
            return ("won" if won else "lost"), score_txt, res.source
        if market == "TOTAL" and line is not None:
            tot = hs + as_
            if tot == float(line):
                return "void", score_txt, res.source
            won = (outcome == "PLUS" and tot > float(line)) or (outcome == "MOINS" and tot < float(line))
            return ("won" if won else "lost"), score_txt, res.source
        if market == "HANDICAP" and line is not None:
            diff = (hs + float(line)) - as_
            if diff == 0.0:
                return "void", score_txt, res.source
            won = (outcome == "DOM" and diff > 0) or (outcome == "EXT" and diff < 0)
            return ("won" if won else "lost"), score_txt, res.source
    return None
