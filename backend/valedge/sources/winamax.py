"""Collecteur Winamax.fr direct via WebSocket Socket.IO (curl_cffi Chrome)."""
from __future__ import annotations

import json
import re
import select
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from curl_cffi import CurlECode, CurlError, CurlInfo, CurlWsFlag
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

URL_WS = "wss://sports-eu-west-3.winamax.fr/uof-sports-server/socket.io/?EIO=4&transport=websocket"
ORIGIN = "https://www.winamax.fr"

SPORTS_WINAMAX: tuple[tuple[int, str], ...] = (
    (1, "football"),
    (5, "tennis"),
    (2, "basket"),
    (4, "hockey"),
    (12, "rugby"),
    (6, "handball"),
    (23, "volley"),
    (16, "football_americain"),
)

# Filtres bulk supplémentaires (totaux/handicaps/BTTS/DNB)
EXTRA_FILTERS: tuple[tuple[str, int, str], ...] = (
    ("sport:1", 6, "football"),    # Totaux foot
    ("sport:1", 44, "football"),   # Handicaps foot
    ("sport:1", 69, "football"),   # BTTS foot
    ("sport:1", 19, "football"),   # DNB foot
    ("sport:2", 207, "basket"),    # Totaux basket
    ("sport:2", 208, "basket"),    # Handicaps basket
    ("sport:4", 247, "hockey"),    # Totaux hockey
    ("sport:5", 107, "tennis"),    # Totaux jeux tennis
)

_CODE_3WAY = {"1": "DOM", "x": "NUL", "X": "NUL", "2": "EXT"}
_RE_SPEC_TOTAL = re.compile(r"(?:^|\|)total=([0-9]+(?:\.[0-9]+)?)(?:$|\|)")
_RE_SPEC_HCP = re.compile(r"(?:^|\|)hcp=([+-]?[0-9]+(?:\.[0-9]+)?)(?:$|\|)")


def recv_bounded(ws: Any, deadline_mono: float) -> str:
    sock = ws.curl.getinfo(CurlInfo.ACTIVESOCKET)
    chunks: list[bytes] = []
    while True:
        try:
            chunk, frame = ws.recv_fragment()
        except CurlError as exc:
            if exc.code != CurlECode.AGAIN:
                raise
            rem = deadline_mono - time.monotonic()
            if rem <= 0:
                raise TimeoutError("Winamax WS timeout") from None
            select.select([sock], [], [], min(0.4, rem))
            continue
        if frame.flags & (CurlWsFlag.PING | CurlWsFlag.PONG):
            continue
        if frame.flags & CurlWsFlag.CLOSE:
            raise OSError("Winamax WS closed")
        chunks.append(chunk)
        if frame.bytesleft == 0 and not (frame.flags & CurlWsFlag.CONT):
            return b"".join(chunks).decode("utf-8")
        if time.monotonic() >= deadline_mono:
            raise TimeoutError("Winamax WS frame timeout")


def _send_route(ws: Any, route: str, rid: str, deadline_mono: float, filter_id: int | None = None) -> dict | None:
    body: dict[str, Any] = {"route": route, "requestId": rid}
    if filter_id is not None:
        body["filterId"] = filter_id
    ws.send_str("42" + json.dumps(["m", body], separators=(",", ":")))
    for _ in range(12):
        frame = recv_bounded(ws, deadline_mono)
        if frame == "2":
            ws.send_str("3")
            continue
        if not frame.startswith("42"):
            continue
        try:
            arr = json.loads(frame[2:])
        except ValueError:
            continue
        payload = arr[1] if isinstance(arr, list) and len(arr) > 1 else None
        if isinstance(payload, dict) and payload.get("requestId") == rid:
            return payload
    return None


def _outcome_2way(oc: dict[str, Any], home: str, away: str) -> str | None:
    code = str(oc.get("code") or "")
    if code in ("1", "1714"):
        return "DOM"
    if code in ("2", "1715"):
        return "EXT"
    lbl = str(oc.get("label") or "").strip().casefold()
    if lbl.startswith(home.casefold()):
        return "DOM"
    if lbl.startswith(away.casefold()):
        return "EXT"
    return None


def collect_winamax(horizon_h: float = HORIZON_HOURS, timeout_s: float = 22.0) -> FetchResult:
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes: list[BookQuote] = []
    seen_keys: set[tuple] = set()
    seen_matches: set[str] = set()
    errors: list[str] = []

    match_meta: dict[str, dict[str, Any]] = {}
    ws = None

    try:
        sess = Session(impersonate="chrome")
        ws = sess.ws_connect(URL_WS, headers={"Origin": ORIGIN}, timeout=8.0)
        msg0 = recv_bounded(ws, min(deadline, time.monotonic() + 5.0))
        if not msg0.startswith("0"):
            raise OSError("Handshake Engine.IO invalide")
        ws.send_str("40")
        msg40 = recv_bounded(ws, min(deadline, time.monotonic() + 5.0))
        if not msg40.startswith("40"):
            raise OSError("Namespace Socket.IO refusé")

        # 1. Routes principales par sport
        main_mids = {1, 186, 219, 406, 443}
        for sid, sport in SPORTS_WINAMAX:
            if time.monotonic() >= deadline - 6.0:
                break
            try:
                doc = _send_route(ws, f"sport:{sid}", f"ve_{sid}", min(deadline, time.monotonic() + 5.0))
            except TimeoutError:
                errors.append(f"{sport}: timeout")
                continue
            if not isinstance(doc, dict):
                continue

            matches_raw = doc.get("matches") or {}
            bets_raw = doc.get("bets") or {}
            outcomes_raw = doc.get("outcomes") or {}
            odds_raw = doc.get("odds") or {}

            bets_by_mid: dict[str, list[dict]] = {}
            for b in bets_raw.values():
                if not isinstance(b, dict) or b.get("available") is False or b.get("betTypeIsLive"):
                    continue
                if int(b.get("marketId") or 0) in main_mids:
                    bets_by_mid.setdefault(str(b.get("matchId") or ""), []).append(b)

            for m_key, m in matches_raw.items():
                if not isinstance(m, dict) or m.get("status") != "PREMATCH":
                    continue
                home = str(m.get("competitor1Name") or "").strip()
                away = str(m.get("competitor2Name") or "").strip()
                ko = parse_utc_dt(m.get("matchStart"))
                if not home or not away or not ko or ko <= now or ko > horizon_dt:
                    continue
                mid = str(m.get("matchId") or m_key)
                league = str(m.get("tournamentName") or m.get("categoryName") or "").strip()
                url, sec_url = build_bookmaker_links("winamax", mid, sport, league, home, away)
                match_meta[mid] = {"sport": sport, "home": home, "away": away, "ko": ko, "league": league, "url": url}

                cands = bets_by_mid.get(mid) or []
                if not cands:
                    continue
                main_bid = str(m.get("mainBetId") or "")
                chosen = next((b for b in cands if str(b.get("betId") or "") == main_bid), cands[0])
                mkt_id = int(chosen.get("marketId") or 0)
                is_3way = mkt_id in (1, 443) or len(chosen.get("outcomes") or []) == 3
                guar = str(chosen.get("eligibleGuarantee") or "")
                ep = guar in ("TWO_GOALS_AHEAD_GUARANTEE", "FIFTEEN_POINTS_AHEAD_GUARANTEE")

                mname = "RESULTAT_1N2" if is_3way else "VAINQUEUR"
                per = "TEMPS_REG" if (sport == "hockey" and is_3way) else "MATCH"

                for oid in chosen.get("outcomes") or []:
                    oc_obj = outcomes_raw.get(str(oid))
                    if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                        continue
                    odds = safe_odds(odds_raw.get(str(oid)))
                    if not odds:
                        continue
                    oc = _CODE_3WAY.get(str(oc_obj.get("code") or "")) if is_3way else _outcome_2way(oc_obj, home, away)
                    if not oc:
                        continue
                    key = (mid, mname, per, None, oc)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        seen_matches.add(mid)
                        quotes.append(
                            BookQuote(
                                bookmaker="winamax",
                                bookmaker_label="Winamax",
                                sport=sport,
                                league=league,
                                match_id=f"winamax|{mid}",
                                home=home,
                                away=away,
                                kickoff=ko,
                                market=mname,
                                period=per,
                                line=None,
                                outcome=oc,
                                odds=odds,
                                collected_at=now,
                                url=url,
                                secondary_url=sec_url,
                                ep_included=ep,
                            )
                        )

        # 2. Filtres secondaires (Totaux, Handicaps, BTTS, DNB)
        for route, fid, sport in EXTRA_FILTERS:
            if time.monotonic() >= deadline - 1.5:
                break
            try:
                doc = _send_route(ws, route, f"vf_{fid}", min(deadline, time.monotonic() + 3.5), filter_id=fid)
            except TimeoutError:
                continue
            if not isinstance(doc, dict):
                continue
            bets_raw = doc.get("bets") or {}
            outcomes_raw = doc.get("outcomes") or {}
            odds_raw = doc.get("odds") or {}
            for b in bets_raw.values():
                if not isinstance(b, dict) or b.get("available") is False or b.get("betTypeIsLive"):
                    continue
                mid = str(b.get("matchId") or "")
                meta = match_meta.get(mid)
                if not meta:
                    continue
                mkt_id = int(b.get("marketId") or 0)
                spec = str(b.get("specialBetValue") or "")

                if mkt_id in (18, 225, 412, 446, 189):
                    m_tot = _RE_SPEC_TOTAL.search(spec)
                    if not m_tot:
                        continue
                    ln = safe_float(m_tot.group(1))
                    if ln is None:
                        continue
                    mname = "JEUX_TOTAL" if sport == "tennis" else "TOTAL"
                    for oid in b.get("outcomes") or []:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        if not odds:
                            continue
                        lbl = str(oc_obj.get("label") or "").lower()
                        code = str(oc_obj.get("code") or "").lower()
                        oc = "PLUS" if ("plus" in lbl or "over" in code) else ("MOINS" if ("moins" in lbl or "under" in code) else None)
                        if not oc:
                            continue
                        key = (mid, mname, "MATCH", ln, oc)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            quotes.append(
                                BookQuote(
                                    bookmaker="winamax",
                                    bookmaker_label="Winamax",
                                    sport=sport,
                                    league=meta["league"],
                                    match_id=f"winamax|{mid}",
                                    home=meta["home"],
                                    away=meta["away"],
                                    kickoff=meta["ko"],
                                    market=mname,
                                    period="MATCH",
                                    line=ln,
                                    outcome=oc,
                                    odds=odds,
                                    collected_at=now,
                                    url=meta["url"],
                                )
                            )
                elif mkt_id == 29:
                    for oid in b.get("outcomes") or []:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        if not odds:
                            continue
                        lbl = str(oc_obj.get("label") or "").strip().lower()
                        code = str(oc_obj.get("code") or "")
                        oc = "YES" if (code == "74" or lbl == "oui") else ("NO" if (code == "76" or lbl == "non") else None)
                        if not oc:
                            continue
                        key = (mid, "BOTH_TEAMS_TO_SCORE", "MATCH", None, oc)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            quotes.append(
                                BookQuote(
                                    bookmaker="winamax",
                                    bookmaker_label="Winamax",
                                    sport=sport,
                                    league=meta["league"],
                                    match_id=f"winamax|{mid}",
                                    home=meta["home"],
                                    away=meta["away"],
                                    kickoff=meta["ko"],
                                    market="BOTH_TEAMS_TO_SCORE",
                                    period="MATCH",
                                    line=None,
                                    outcome=oc,
                                    odds=odds,
                                    collected_at=now,
                                    url=meta["url"],
                                )
                            )
                elif mkt_id in (11, 64):
                    for oid in b.get("outcomes") or []:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        if not odds:
                            continue
                        oc = _outcome_2way(oc_obj, meta["home"], meta["away"])
                        if not oc:
                            continue
                        key = (mid, "DRAW_NO_BET", "MATCH", None, oc)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            quotes.append(
                                BookQuote(
                                    bookmaker="winamax",
                                    bookmaker_label="Winamax",
                                    sport=sport,
                                    league=meta["league"],
                                    match_id=f"winamax|{mid}",
                                    home=meta["home"],
                                    away=meta["away"],
                                    kickoff=meta["ko"],
                                    market="DRAW_NO_BET",
                                    period="MATCH",
                                    line=None,
                                    outcome=oc,
                                    odds=odds,
                                    collected_at=now,
                                    url=meta["url"],
                                )
                            )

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
        source_name="winamax",
        display_name="Winamax",
        role="bookmaker",
        ok=len(quotes) > 0,
        book_quotes=quotes,
        matches_count=len(seen_matches),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes else None,
    )
