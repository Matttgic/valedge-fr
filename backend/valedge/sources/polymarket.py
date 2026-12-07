"""Collecteur Polymarket Sports (Gamma API publique, rôle strict de corroboration multi-sources)."""
from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from valedge.config import HORIZON_HOURS
from valedge.models import SharpQuote
from valedge.sources.base import FetchResult, parse_utc_dt, safe_float

BASE = "https://gamma-api.polymarket.com"
TAG_GAMES = 100639

ETIQUETTES: dict[str, str] = {
    "soccer": "football",
    "hockey": "hockey",
    "basketball": "basket",
    "tennis": "tennis",
    "nfl": "football_americain",
    "baseball": "baseball",
    "rugby": "rugby",
    "handball": "handball",
    "volleyball": "volley",
}

TYPES: dict[str, tuple[str, str]] = {
    "moneyline": ("VAINQUEUR", "MATCH"),
    "spreads": ("HANDICAP", "MATCH"),
    "totals": ("TOTAL", "MATCH"),
    "both_teams_to_score": ("BOTH_TEAMS_TO_SCORE", "MATCH"),
    "tennis_match_totals": ("JEUX_TOTAL", "MATCH"),
    "tennis_set_totals": ("SETS_TOTAL", "MATCH"),
}


def _to_list(val: Any) -> list[Any]:
    if isinstance(val, str):
        try:
            val = json.loads(val)
        except ValueError:
            return []
    return val if isinstance(val, list) else []


def _sport_from_event(mk_types: set[str], tags: list[str], series: str) -> str | None:
    for t in tags:
        if t.lower() in ETIQUETTES:
            return ETIQUETTES[t.lower()]
    if any(m.startswith("soccer_") for m in mk_types):
        return "football"
    if any(m.startswith("tennis") for m in mk_types) or series in ("atp", "wta"):
        return "tennis"
    return None


def collect_polymarket(horizon_h: float = HORIZON_HOURS, timeout_s: float = 12.0) -> FetchResult:
    t0 = time.monotonic()
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes: list[SharpQuote] = []
    match_ids: set[str] = set()
    errors: list[str] = []

    try:
        events: list[dict[str, Any]] = []
        with httpx.Client(timeout=6.0) as client:
            for offset in (0, 100, 200):
                if time.monotonic() - t0 > timeout_s - 2.0:
                    break
                r = client.get(
                    f"{BASE}/events",
                    params={
                        "tag_id": TAG_GAMES,
                        "active": "true",
                        "closed": "false",
                        "limit": 100,
                        "offset": offset,
                        "end_date_min": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "end_date_max": horizon_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    },
                )
                if r.status_code != 200:
                    errors.append(f"HTTP {r.status_code}")
                    break
                page = r.json()
                if not isinstance(page, list) or not page:
                    break
                events.extend(e for e in page if isinstance(e, dict))
                if len(page) < 100:
                    break

        for ev in events:
            if ev.get("parentEventId"):
                continue
            teams = ev.get("teams")
            eq_map = (
                {t.get("ordering"): t.get("name") for t in teams if isinstance(t, dict)}
                if isinstance(teams, list)
                else {}
            )
            home, away = eq_map.get("home"), eq_map.get("away")
            if not home or not away:
                title = str(ev.get("title") or "")
                m = re.match(r"^(?:.*?: )?(.+?) vs\.? (.+?)(?: \(BO\d\))?(?: - .*)?$", title)
                if not m:
                    continue
                home, away = m.group(1).strip(), m.group(2).strip()

            markets = [m for m in (ev.get("markets") or []) if isinstance(m, dict)]
            mk_types = {str(m.get("sportsMarketType") or "") for m in markets}
            tag_labels = [str(t.get("label") or "") for t in _to_list(ev.get("tags")) if isinstance(t, dict)]
            sport = _sport_from_event(mk_types, tag_labels, str(ev.get("seriesSlug") or "").lower())
            if not sport:
                continue

            kickoff = parse_utc_dt((markets[0].get("gameStartTime") if markets else None) or ev.get("startTime") or ev.get("endDate"))
            if not kickoff or kickoff <= now or kickoff > horizon_dt:
                continue

            eid = str(ev.get("id"))
            league = str(ev.get("seriesSlug") or "")

            # Pour 1N2 football, Polymarket utilise 3 marchés Yes/No
            raw_1n2: list[SharpQuote] = []

            for mk in markets:
                st_type = str(mk.get("sportsMarketType") or "")
                mapped = TYPES.get(st_type)
                if not mapped or not mk.get("acceptingOrders") or mk.get("closed"):
                    continue
                bid = safe_float(mk.get("bestBid"))
                ask = safe_float(mk.get("bestAsk"))
                if bid is None or ask is None or not (0.0 < bid <= ask < 1.0):
                    continue
                spread = ask - bid
                if spread > 0.06:
                    continue
                liq = safe_float(mk.get("liquidityNum")) or 0.0
                if liq < 25.0:
                    continue
                outcomes = _to_list(mk.get("outcomes"))
                if len(outcomes) != 2:
                    continue
                mid_p = 0.5 * (bid + ask)
                market_code, period = mapped

                if outcomes == ["Yes", "No"]:
                    grp = str(mk.get("groupItemTitle") or "")
                    if st_type == "moneyline":
                        oc = "NUL" if grp.lower().startswith("draw") else ("DOM" if grp.lower() == home.lower() else ("EXT" if grp.lower() == away.lower() else None))
                        if not oc:
                            continue
                        m_code = "RESULTAT_1N2" if sport == "football" else "VAINQUEUR"
                        sq = SharpQuote(
                            source="polymarket",
                            sport=sport,
                            league=league,
                            match_id=eid,
                            home=home,
                            away=away,
                            kickoff=kickoff,
                            market=m_code,
                            period="TEMPS_REG" if sport == "hockey" and m_code == "RESULTAT_1N2" else "MATCH",
                            line=None,
                            outcome=oc,
                            fair_prob=round(mid_p, 5),
                            fair_odds=round(1.0 / mid_p, 4),
                            age_s=0,
                            freshness="POLYMARKET_ONLY",
                            liquidity=round(liq, 2),
                            spread=round(spread, 4),
                            collected_at=now,
                            corroboration_only=True,
                        )
                        if m_code == "RESULTAT_1N2":
                            raw_1n2.append(sq)
                        else:
                            quotes.append(sq)
                            match_ids.add(eid)
                elif [str(x).split(" ")[0] for x in outcomes] == ["Over", "Under"]:
                    ln = safe_float(mk.get("line"))
                    if ln is None:
                        continue
                    for idx, oc_code in ((0, "PLUS"), (1, "MOINS")):
                        p = mid_p if idx == 0 else (1.0 - mid_p)
                        quotes.append(
                            SharpQuote(
                                source="polymarket",
                                sport=sport,
                                league=league,
                                match_id=eid,
                                home=home,
                                away=away,
                                kickoff=kickoff,
                                market=market_code,
                                period=period,
                                line=ln,
                                outcome=oc_code,
                                fair_prob=round(p, 5),
                                fair_odds=round(1.0 / p, 4),
                                age_s=0,
                                freshness="POLYMARKET_ONLY",
                                liquidity=round(liq, 2),
                                spread=round(spread, 4),
                                collected_at=now,
                                corroboration_only=True,
                            )
                        )
                    match_ids.add(eid)
                else:
                    # 2-way teams (moneyline or spread)
                    o0, o1 = str(outcomes[0]).lower(), str(outcomes[1]).lower()
                    i0 = "DOM" if o0 == home.lower() else ("EXT" if o0 == away.lower() else None)
                    i1 = "DOM" if o1 == home.lower() else ("EXT" if o1 == away.lower() else None)
                    if not i0 or not i1 or i0 == i1:
                        continue
                    ln = None
                    if market_code == "HANDICAP":
                        raw_l = safe_float(mk.get("line"))
                        if raw_l is None:
                            continue
                        ln = raw_l if i0 == "DOM" else -raw_l
                    for idx, oc_code in ((0, i0), (1, i1)):
                        p = mid_p if idx == 0 else (1.0 - mid_p)
                        quotes.append(
                            SharpQuote(
                                source="polymarket",
                                sport=sport,
                                league=league,
                                match_id=eid,
                                home=home,
                                away=away,
                                kickoff=kickoff,
                                market=market_code,
                                period=period,
                                line=ln,
                                outcome=oc_code,
                                fair_prob=round(p, 5),
                                fair_odds=round(1.0 / p, 4),
                                age_s=0,
                                freshness="POLYMARKET_ONLY",
                                liquidity=round(liq, 2),
                                spread=round(spread, 4),
                                collected_at=now,
                                corroboration_only=True,
                            )
                        )
                    match_ids.add(eid)

            if len(raw_1n2) == 3 and {q.outcome for q in raw_1n2} == {"DOM", "NUL", "EXT"}:
                s_p = sum(q.fair_prob for q in raw_1n2)
                if 0.90 <= s_p <= 1.10:
                    for sq in raw_1n2:
                        np = round(sq.fair_prob / s_p, 5)
                        quotes.append(sq.model_copy(update={"fair_prob": np, "fair_odds": round(1.0 / np, 4)}))
                    match_ids.add(eid)

    except Exception as exc:
        errors.append(type(exc).__name__)

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name="polymarket",
        display_name="Polymarket (Corroboration)",
        role="sharp",
        ok=len(quotes) > 0 or not errors,
        sharp_quotes=quotes,
        matches_count=len(match_ids),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes else None,
        age_median_s=0 if quotes else None,
    )
