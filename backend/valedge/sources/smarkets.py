"""Collecteur Smarkets Exchange v3 (API publique, Back/Lay temps réel sans compte)."""
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from curl_cffi.requests import Session

from valedge.config import HORIZON_HOURS
from valedge.math.devig import exchange_fair_prob
from valedge.models import SharpQuote
from valedge.sources.base import FetchResult, parse_utc_dt, safe_float

BASE = "https://api.smarkets.com/v3"

EVENT_TYPES: dict[str, str] = {
    "football_match": "football",
    "tennis_match": "tennis",
    "basketball_match": "basket",
    "ice_hockey_match": "hockey",
    "handball_match": "handball",
    "volleyball_match": "volley",
    "rugby_union_match": "rugby",
    "american_football_match": "football_americain",
    "baseball_match": "baseball",
}


def _decimal(price: Any) -> float | None:
    n = safe_float(price)
    if n is None or not (0 < n < 10000):
        return None
    return round(10000.0 / n, 4)


def _liq(qty: Any) -> float:
    n = safe_float(qty) or 0.0
    return round(n / 10000.0, 2)


def collect_smarkets(horizon_h: float = HORIZON_HOURS, timeout_s: float = 15.0) -> FetchResult:
    t0 = time.monotonic()
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes_out: list[SharpQuote] = []
    match_ids: set[str] = set()
    errors: list[str] = []

    try:
        sess = Session(impersonate="chrome")
        events: list[dict[str, Any]] = []
        for etype, sport in EVENT_TYPES.items():
            if time.monotonic() - t0 > timeout_s * 0.55:
                break
            r = sess.get(
                f"{BASE}/events/",
                params={
                    "type": etype,
                    "state": "upcoming",
                    "start_datetime_min": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "start_datetime_max": horizon_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "limit": 40,
                },
                timeout=6,
            )
            if r.status_code == 403 or r.status_code == 429:
                errors.append(f"HTTP {r.status_code}")
                break
            if r.status_code != 200:
                continue
            for ev in (r.json() or {}).get("events") or []:
                if isinstance(ev, dict) and ev.get("bettable"):
                    ev["_sport"] = sport
                    events.append(ev)

        # Limiter aux 35 prochains événements pour respecter la cadence 60 req/min
        events.sort(key=lambda e: str(e.get("start_datetime") or ""))
        target_events = events[:35]
        ev_by_id = {str(e["id"]): e for e in target_events if e.get("id")}

        # Batch fetch markets (jusqu'à 20 IDs par requête)
        eids = list(ev_by_id.keys())
        markets_all: list[dict[str, Any]] = []
        for i in range(0, len(eids), 20):
            if time.monotonic() - t0 > timeout_s - 2.0:
                break
            chunk = ",".join(eids[i : i + 20])
            r_m = sess.get(f"{BASE}/events/{chunk}/markets/", timeout=6)
            if r_m.status_code != 200:
                continue
            for mk in (r_m.json() or {}).get("markets") or []:
                if isinstance(mk, dict) and mk.get("state") == "open":
                    markets_all.append(mk)

        # Filtrer marchés principaux 1N2 / Vainqueur / BTTS / Over-Under
        wanted_markets: list[dict[str, Any]] = []
        for mk in markets_all:
            mtype = str((mk.get("market_type") or {}).get("name") or "")
            if mtype in ("WINNER_3_WAY", "WINNER_2_WAY", "BTTS", "OVER_UNDER", "WINNER_DNB"):
                wanted_markets.append(mk)

        # Fetch quotes par lots de 25 marchés
        mids = [str(mk["id"]) for mk in wanted_markets if mk.get("id")]
        quotes_map: dict[str, dict[str, Any]] = {}
        for i in range(0, len(mids), 25):
            if time.monotonic() - t0 > timeout_s - 1.0:
                break
            chunk = ",".join(mids[i : i + 25])
            r_q = sess.get(f"{BASE}/markets/{chunk}/quotes/", timeout=6)
            if r_q.status_code == 200:
                doc = r_q.json()
                if isinstance(doc, dict):
                    quotes_map.update(doc)

        # Fetch contracts par lots de 25 marchés
        contracts_by_market: dict[str, list[dict[str, Any]]] = {}
        for i in range(0, len(mids), 25):
            if time.monotonic() - t0 > timeout_s - 0.5:
                break
            chunk = ",".join(mids[i : i + 25])
            r_c = sess.get(f"{BASE}/markets/{chunk}/contracts/", timeout=6)
            if r_c.status_code == 200:
                for c in (r_c.json() or {}).get("contracts") or []:
                    if isinstance(c, dict) and c.get("market_id"):
                        contracts_by_market.setdefault(str(c["market_id"]), []).append(c)

        for mk in wanted_markets:
            mid = str(mk.get("id") or "")
            eid = str(mk.get("event_id") or "")
            ev = ev_by_id.get(eid)
            if not ev:
                continue
            name = str(ev.get("name") or "")
            if " vs " not in name:
                continue
            home, away = [x.strip() for x in name.split(" vs ", 1)]
            kickoff = parse_utc_dt(ev.get("start_datetime"))
            if not kickoff:
                continue
            sport = ev["_sport"]
            mtype = str((mk.get("market_type") or {}).get("name") or "")
            param = str((mk.get("market_type") or {}).get("param") or "")

            if mtype == "WINNER_3_WAY":
                market_code = "RESULTAT_1N2"
                period = "TEMPS_REG" if sport == "hockey" else "MATCH"
                line = None
            elif mtype == "WINNER_2_WAY":
                market_code, period, line = "VAINQUEUR", "MATCH", None
            elif mtype == "WINNER_DNB":
                market_code, period, line = "DRAW_NO_BET", "MATCH", None
            elif mtype == "BTTS":
                market_code, period, line = "BOTH_TEAMS_TO_SCORE", "MATCH", None
            elif mtype == "OVER_UNDER":
                line = safe_float(param)
                if line is None:
                    continue
                market_code = "JEUX_TOTAL" if sport == "tennis" else "TOTAL"
                period = "MATCH"
            else:
                continue

            for c in contracts_by_market.get(mid, []):
                cid = str(c.get("id") or "")
                q_obj = quotes_map.get(cid)
                if not isinstance(q_obj, dict):
                    continue
                offers = q_obj.get("offers") or []
                bids = q_obj.get("bids") or []
                if not offers or not bids:
                    continue
                # Smarkets: offers = back available to bettor, bids = lay available to bettor
                bo = _decimal(offers[0].get("price"))
                lo = _decimal(bids[0].get("price"))
                bl = _liq(offers[0].get("quantity"))
                ll = _liq(bids[0].get("quantity"))
                fair = exchange_fair_prob(bo, lo, bl, ll)
                if not fair:
                    continue
                fair_p, spread, _ = fair

                ctype = str(c.get("contract_type", {}).get("name") or c.get("slug") or c.get("name") or "").upper()
                cname = str(c.get("name") or "").strip().lower()
                oc = None
                if market_code in ("RESULTAT_1N2", "VAINQUEUR", "DRAW_NO_BET"):
                    if "DRAW" in ctype or cname in ("draw", "nul"):
                        oc = "NUL" if market_code == "RESULTAT_1N2" else None
                    elif "HOME" in ctype or cname == home.lower():
                        oc = "DOM"
                    elif "AWAY" in ctype or cname == away.lower():
                        oc = "EXT"
                elif market_code == "BOTH_TEAMS_TO_SCORE":
                    oc = "YES" if ("YES" in ctype or cname == "yes") else ("NO" if ("NO" in ctype or cname == "no") else None)
                elif market_code.endswith("TOTAL"):
                    oc = "PLUS" if ("OVER" in ctype or cname.startswith("over")) else ("MOINS" if ("UNDER" in ctype or cname.startswith("under")) else None)
                if not oc:
                    continue

                match_ids.add(eid)
                quotes_out.append(
                    SharpQuote(
                        source="smarkets",
                        sport=sport,
                        league=str(ev.get("parent_slug") or ""),
                        match_id=eid,
                        home=home,
                        away=away,
                        kickoff=kickoff,
                        market=market_code,
                        period=period,
                        line=line,
                        outcome=oc,
                        raw_odds=bo,
                        fair_prob=fair_p,
                        fair_odds=round(1.0 / fair_p, 4),
                        age_s=0,
                        freshness="LIVE_EXCHANGE",
                        liquidity=round(min(bl, ll), 2),
                        spread=spread,
                        collected_at=now,
                    )
                )
    except Exception as exc:
        errors.append(type(exc).__name__)

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name="smarkets",
        display_name="Smarkets Exchange",
        role="sharp",
        ok=len(quotes_out) > 0 or not errors,
        sharp_quotes=quotes_out,
        matches_count=len(match_ids),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes_out else None,
        age_median_s=0 if quotes_out else None,
    )
