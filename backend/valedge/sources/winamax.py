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
    is_excluded_market,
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

# Filtres bulk complets (Totaux, Handicaps, Totaux équipe, 1re mi-temps, BTTS, DNB)
EXTRA_FILTERS: tuple[tuple[str, int, str], ...] = (
    # Football
    ("sport:1", 6, "football"),
    ("sport:1", 44, "football"),
    ("sport:1", 69, "football"),
    ("sport:1", 19, "football"),
    ("sport:1", 58, "football"),
    ("sport:1", 59, "football"),
    ("sport:1", 48, "football"),
    ("sport:1", 45, "football"),
    ("sport:1", 4, "football"),
    ("sport:1", 70, "football"),
    ("sport:1", 71, "football"),
    # Basket
    ("sport:2", 207, "basket"),
    ("sport:2", 208, "basket"),
    ("sport:2", 228, "basket"),
    ("sport:2", 229, "basket"),
    ("sport:2", 231, "basket"),
    ("sport:2", 237, "basket"),
    # Tennis
    ("sport:5", 107, "tennis"),
    ("sport:5", 108, "tennis"),
    ("sport:5", 116, "tennis"),
    ("sport:5", 121, "tennis"),
    ("sport:5", 122, "tennis"),
    ("sport:5", 123, "tennis"),
    # Hockey
    ("sport:4", 247, "hockey"),
    ("sport:4", 248, "hockey"),
    ("sport:4", 249, "hockey"),
    ("sport:4", 253, "hockey"),
    ("sport:4", 255, "hockey"),
    # Volley, Handball, Foot US
    ("sport:23", 135, "volley"),
    ("sport:23", 136, "volley"),
    ("sport:6", 334, "handball"),
    ("sport:6", 333, "handball"),
    ("sport:16", 364, "football_americain"),
    ("sport:16", 365, "football_americain"),
    ("sport:16", 381, "football_americain"),
    ("sport:16", 382, "football_americain"),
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
    for _ in range(14):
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


def collect_winamax(horizon_h: float = HORIZON_HOURS, timeout_s: float = 55.0) -> FetchResult:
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

    def _register_matches(doc: dict[str, Any], sport: str) -> None:
        for m_key, m in (doc.get("matches") or {}).items():
            if not isinstance(m, dict) or m.get("status") != "PREMATCH":
                continue
            mid = str(m.get("matchId") or m_key)
            if mid in match_meta:
                continue
            home = str(m.get("competitor1Name") or "").strip()
            away = str(m.get("competitor2Name") or "").strip()
            ko = parse_utc_dt(m.get("matchStart"))
            if not home or not away or not ko or ko <= now or ko > horizon_dt:
                continue
            league = str(m.get("tournamentName") or m.get("categoryName") or "").strip()
            url, sec_url = build_bookmaker_links("winamax", mid, sport, league, home, away)
            match_meta[mid] = {
                "sport": sport,
                "home": home,
                "away": away,
                "ko": ko,
                "league": league,
                "url": url,
                "sec_url": sec_url,
                "main_bid": str(m.get("mainBetId") or ""),
            }

    def _add_quote(
        mid: str,
        meta: dict[str, Any],
        mname: str,
        per: str,
        ln: float | None,
        oc: str,
        odds: float,
        ep: bool = False,
    ) -> None:
        key = (mid, mname, per, ln, oc)
        if key in seen_keys:
            return
        seen_keys.add(key)
        seen_matches.add(mid)
        quotes.append(
            BookQuote(
                bookmaker="winamax",
                bookmaker_label="Winamax",
                sport=meta["sport"],
                league=meta["league"],
                match_id=f"winamax|{mid}",
                home=meta["home"],
                away=meta["away"],
                kickoff=meta["ko"],
                market=mname,
                period=per,
                line=ln,
                outcome=oc,
                odds=odds,
                collected_at=now,
                url=meta["url"],
                secondary_url=meta["sec_url"],
                ep_included=ep,
            )
        )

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
            if time.monotonic() >= deadline - 12.0:
                break
            try:
                doc = _send_route(ws, f"sport:{sid}", f"ve_{sid}", min(deadline, time.monotonic() + 6.0))
            except TimeoutError:
                errors.append(f"{sport}: timeout")
                continue
            if not isinstance(doc, dict):
                continue

            _register_matches(doc, sport)
            bets_raw = doc.get("bets") or {}
            outcomes_raw = doc.get("outcomes") or {}
            odds_raw = doc.get("odds") or {}

            bets_by_mid: dict[str, list[dict]] = {}
            for b in bets_raw.values():
                if not isinstance(b, dict) or b.get("available") is False or b.get("betTypeIsLive"):
                    continue
                if int(b.get("marketId") or 0) in main_mids:
                    bets_by_mid.setdefault(str(b.get("matchId") or ""), []).append(b)

            for mid, cands in bets_by_mid.items():
                meta = match_meta.get(mid)
                if not meta or not cands:
                    continue
                main_bid = meta["main_bid"]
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
                    oc = _CODE_3WAY.get(str(oc_obj.get("code") or "")) if is_3way else _outcome_2way(oc_obj, meta["home"], meta["away"])
                    if oc:
                        _add_quote(mid, meta, mname, per, None, oc, odds, ep=ep)

        # 2. Filtres secondaires complets
        for route, fid, sport in EXTRA_FILTERS:
            if time.monotonic() >= deadline - 2.0:
                break
            try:
                doc = _send_route(ws, route, f"vf_{fid}", min(deadline, time.monotonic() + 3.8), filter_id=fid)
            except TimeoutError:
                continue
            if not isinstance(doc, dict):
                continue
            _register_matches(doc, sport)
            bets_raw = doc.get("bets") or {}
            outcomes_raw = doc.get("outcomes") or {}
            odds_raw = doc.get("odds") or {}

            for b in bets_raw.values():
                if not isinstance(b, dict) or b.get("available") is False or b.get("betTypeIsLive"):
                    continue
                if is_excluded_market(str(b.get("betTitle") or "")):
                    continue
                mid = str(b.get("matchId") or "")
                meta = match_meta.get(mid)
                if not meta:
                    continue
                mkt_id = int(b.get("marketId") or 0)
                spec = str(b.get("specialBetValue") or "")
                oc_ids = b.get("outcomes") or []

                # A. Totaux match / MT1 / équipe
                total_spec: tuple[str, str] | None = None
                if mkt_id in (18, 225, 412, 446):
                    total_spec = ("TOTAL", "MATCH")
                elif mkt_id == 68:
                    total_spec = ("TOTAL", "MT1")
                elif mkt_id in (189, 204):
                    total_spec = ("JEUX_TOTAL", "MATCH")
                elif mkt_id == 314:
                    total_spec = ("SETS_TOTAL", "MATCH")
                elif mkt_id == 238:
                    total_spec = ("POINTS_TOTAL" if sport == "volley" else "TOTAL", "MATCH")
                elif mkt_id in (19, 227) or (mkt_id == 190 and sport == "tennis"):
                    total_spec = ("TOTAL_DOM", "MATCH")
                elif mkt_id in (20, 228) or (mkt_id == 191 and sport == "tennis"):
                    total_spec = ("TOTAL_EXT", "MATCH")
                elif mkt_id == 69:
                    total_spec = ("TOTAL_DOM", "MT1")
                elif mkt_id == 70:
                    total_spec = ("TOTAL_EXT", "MT1")

                if total_spec:
                    m_tot = _RE_SPEC_TOTAL.search(spec)
                    if not m_tot:
                        continue
                    ln = safe_float(m_tot.group(1))
                    if ln is None:
                        continue
                    mname, per = total_spec
                    for oid in oc_ids:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        if not odds:
                            continue
                        lbl = str(oc_obj.get("label") or "").lower()
                        code = str(oc_obj.get("code") or "").lower()
                        oc = "PLUS" if ("plus" in lbl or "over" in code) else ("MOINS" if ("moins" in lbl or "under" in code) else None)
                        if oc:
                            _add_quote(mid, meta, mname, per, ln, oc, odds)
                    continue

                # B. Handicaps 2 issues uniquement
                hcp_spec: tuple[str, str] | None = None
                if mkt_id in (16, 223, 410, 460, 7016):
                    hcp_spec = ("HANDICAP", "MATCH")
                elif mkt_id == 66:
                    hcp_spec = ("HANDICAP", "MT1")
                elif mkt_id == 187:
                    hcp_spec = ("JEUX_HANDICAP", "MATCH")
                elif mkt_id == 188:
                    hcp_spec = ("SETS_HANDICAP", "MATCH")
                elif mkt_id == 237:
                    hcp_spec = ("POINTS_HANDICAP" if sport == "volley" else "HANDICAP", "MATCH")

                if hcp_spec:
                    if len(oc_ids) != 2:
                        continue
                    m_hcp = _RE_SPEC_HCP.search(spec)
                    if not m_hcp:
                        continue
                    ln = safe_float(m_hcp.group(1))
                    if ln is None:
                        continue
                    mname, per = hcp_spec
                    for oid in oc_ids:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        if not odds:
                            continue
                        oc = _outcome_2way(oc_obj, meta["home"], meta["away"])
                        if oc:
                            _add_quote(mid, meta, mname, per, ln, oc, odds)
                    continue

                # C. 1N2 1re mi-temps
                if mkt_id == 60 and len(oc_ids) == 3:
                    for oid in oc_ids:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        oc = _CODE_3WAY.get(str(oc_obj.get("code") or ""))
                        if odds and oc:
                            _add_quote(mid, meta, "RESULTAT_1N2", "MT1", None, oc, odds)
                    continue

                # D. BTTS (29/452 = MATCH, 75 = MT1)
                if mkt_id in (29, 452, 75):
                    per = "MT1" if mkt_id == 75 else "MATCH"
                    for oid in oc_ids:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        if not odds:
                            continue
                        lbl = str(oc_obj.get("label") or "").strip().lower()
                        code = str(oc_obj.get("code") or "")
                        oc = "YES" if (code == "74" or lbl == "oui") else ("NO" if (code == "76" or lbl == "non") else None)
                        if oc:
                            _add_quote(mid, meta, "BOTH_TEAMS_TO_SCORE", per, None, oc, odds)
                    continue

                # E. DNB (11/459 = MATCH, 64 = MT1)
                if mkt_id in (11, 459, 64):
                    per = "MT1" if mkt_id == 64 else "MATCH"
                    for oid in oc_ids:
                        oc_obj = outcomes_raw.get(str(oid))
                        if not isinstance(oc_obj, dict) or oc_obj.get("available") is False:
                            continue
                        odds = safe_odds(odds_raw.get(str(oid)))
                        if not odds:
                            continue
                        oc = _outcome_2way(oc_obj, meta["home"], meta["away"])
                        if oc:
                            _add_quote(mid, meta, "DRAW_NO_BET", per, None, oc, odds)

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
