"""Collecteur Matchbook Exchange (API publique Edge, temps réel cf=DYNAMIC, sans compte ni clé)."""
from __future__ import annotations

import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from valedge.config import HORIZON_HOURS
from valedge.math.devig import exchange_fair_prob
from valedge.models import SharpQuote
from valedge.sources.base import FetchResult, parse_utc_dt, safe_float

BASE = "https://api.matchbook.com/edge/rest"

SPORTS: dict[int, str] = {
    15: "football",
    9: "tennis",
    4: "basket",
    6: "hockey",
    18: "rugby",
    1: "football_americain",
    3: "baseball",
    1326054153540017: "handball",
    1939998342510016: "volley",
}

MARKET_MAP: dict[str, tuple[str, str]] = {
    "Match Odds": ("RESULTAT_1N2", "MATCH"),
    "Half-time Result": ("RESULTAT_1N2", "MT1"),
    "Draw No Bet": ("DRAW_NO_BET", "MATCH"),
    "Double Chance": ("DOUBLE_CHANCE", "MATCH"),
    "Both Teams To Score": ("BOTH_TEAMS_TO_SCORE", "MATCH"),
    "Total": ("TOTAL", "MATCH"),
    "1st Half Total": ("TOTAL", "MT1"),
    "Home Team Total Goals": ("TOTAL_DOM", "MATCH"),
    "Away Team Total Goals": ("TOTAL_EXT", "MATCH"),
    "Handicap": ("HANDICAP", "MATCH"),
    "Moneyline": ("VAINQUEUR", "MATCH"),
}

_RE_QUART = re.compile(r"\(([+-]?)(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)\)\s*$")


def _extract_back_lay(runner: dict[str, Any]) -> tuple[float, float, float, float] | None:
    def _dec(p: dict[str, Any]) -> float:
        d = safe_float(p.get("decimal-odds"))
        if d and d > 1.0:
            return d
        o = safe_float(p.get("odds"))
        return o if (o and o > 1.0) else 0.0

    backs = [p for p in (runner.get("prices") or []) if p.get("side") in ("back", "win") and _dec(p) > 1.0]
    lays = [p for p in (runner.get("prices") or []) if p.get("side") in ("lay", "lose") and _dec(p) > 1.0]
    if not backs or not lays:
        return None
    b = max(backs, key=_dec)
    lay_best = min(lays, key=_dec)
    bo, lo = _dec(b), _dec(lay_best)
    bl = safe_float(b.get("available-amount")) or 0.0
    ll = safe_float(lay_best.get("available-amount")) or 0.0
    return bo, lo, bl, ll


def _handicap_val(runner: dict[str, Any]) -> float | None:
    h = safe_float(runner.get("handicap"))
    if h is not None:
        return h
    m = _RE_QUART.search(str(runner.get("name") or ""))
    if not m:
        return None
    sign = -1.0 if m.group(1) == "-" else 1.0
    return sign * (float(m.group(2)) + float(m.group(3))) / 2.0


def _map_outcome(market: str, runner_name: str, home: str, away: str) -> str | None:
    n = runner_name.strip()
    low = n.lower()
    if market in ("RESULTAT_1N2", "VAINQUEUR", "DRAW_NO_BET"):
        if low == "draw":
            return "NUL" if market == "RESULTAT_1N2" else None
        if low == home.lower():
            return "DOM"
        if low == away.lower():
            return "EXT"
        return None
    if market == "BOTH_TEAMS_TO_SCORE":
        return {"yes": "YES", "no": "NO"}.get(low)
    if market.endswith("TOTAL") or market.startswith("TOTAL"):
        return "PLUS" if low.startswith("over") else ("MOINS" if low.startswith("under") else None)
    if market.endswith("HANDICAP"):
        if low.startswith(home.lower()):
            return "DOM"
        if low.startswith(away.lower()):
            return "EXT"
        return None
    return None


def collect_matchbook(horizon_h: float = HORIZON_HOURS, timeout_s: float = 16.0) -> FetchResult:
    t0 = time.monotonic()
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    after_ts = int(now.timestamp())
    before_ts = int(horizon_dt.timestamp())
    quotes: list[SharpQuote] = []
    match_ids: set[str] = set()
    errors: list[str] = []

    headers = {"Accept": "application/json", "User-Agent": "ValEdgeFR/1.0"}
    with httpx.Client(headers=headers, timeout=8.0) as client:
        for sid, sport in SPORTS.items():
            if time.monotonic() - t0 > timeout_s:
                break
            try:
                r = client.get(
                    f"{BASE}/events",
                    params={
                        "sport-ids": sid,
                        "per-page": 200,
                        "states": "open",
                        "price-depth": 1,
                        "odds-type": "DECIMAL",
                        "exchange-type": "back-lay",
                        "currency": "EUR",
                        "after": after_ts,
                        "before": before_ts,
                    },
                )
                if r.status_code in (401, 403, 429):
                    errors.append(f"HTTP {r.status_code}")
                    break
                if r.status_code != 200:
                    errors.append(f"{sport}: HTTP {r.status_code}")
                    continue
                events = (r.json() or {}).get("events") or []
                for ev in events:
                    if not isinstance(ev, dict) or ev.get("in-running-flag"):
                        continue
                    name = str(ev.get("name") or "")
                    if " vs " not in name:
                        continue
                    home, away = [x.strip() for x in name.split(" vs ", 1)]
                    if not home or not away:
                        continue
                    kickoff = parse_utc_dt(ev.get("start"))
                    if not kickoff or kickoff <= now or kickoff > horizon_dt:
                        continue
                    league = ""
                    for tag in ev.get("meta-tags") or []:
                        if isinstance(tag, dict) and tag.get("type") == "COMPETITION":
                            league = str(tag.get("name") or "")
                            break
                    ev_id = str(ev.get("id"))
                    for mk in ev.get("markets") or []:
                        if not isinstance(mk, dict) or mk.get("status") != "open":
                            continue
                        mk_name = str(mk.get("name") or "")
                        mapped = MARKET_MAP.get(mk_name)
                        if not mapped:
                            continue
                        market_code, period = mapped
                        if sport == "tennis":
                            if market_code == "TOTAL":
                                market_code = "JEUX_TOTAL"
                            elif market_code == "HANDICAP":
                                market_code = "JEUX_HANDICAP"
                        if sport == "hockey" and market_code == "RESULTAT_1N2" and period == "MATCH":
                            period = "TEMPS_REG"

                        for runner in mk.get("runners") or []:
                            if not isinstance(runner, dict) or runner.get("status") != "open":
                                continue
                            oc = _map_outcome(market_code, str(runner.get("name") or ""), home, away)
                            if not oc:
                                continue
                            bl_data = _extract_back_lay(runner)
                            if not bl_data:
                                continue
                            bo, lo, bl, ll = bl_data
                            fair = exchange_fair_prob(bo, lo, bl, ll)
                            if not fair:
                                continue
                            fair_p, spread, _prudent = fair
                            ln: float | None = None
                            if market_code.endswith("TOTAL") or market_code.startswith("TOTAL"):
                                m_ln = re.search(r"([0-9]+(?:\.[0-9]+)?)", str(runner.get("name") or ""))
                                if not m_ln:
                                    continue
                                ln = float(m_ln.group(1))
                            elif market_code.endswith("HANDICAP"):
                                raw_h = _handicap_val(runner)
                                if raw_h is None:
                                    continue
                                ln = raw_h if oc == "DOM" else -raw_h

                            match_ids.add(ev_id)
                            quotes.append(
                                SharpQuote(
                                    source="matchbook",
                                    sport=sport,
                                    league=league,
                                    match_id=ev_id,
                                    home=home,
                                    away=away,
                                    kickoff=kickoff,
                                    market=market_code,
                                    period=period,
                                    line=ln,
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
                errors.append(f"{sport}: {type(exc).__name__}")

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name="matchbook",
        display_name="Matchbook Exchange",
        role="sharp",
        ok=len(quotes) > 0,
        sharp_quotes=quotes,
        matches_count=len(match_ids),
        latency_ms=latency,
        error="; ".join(errors[:3]) if errors and not quotes else None,
        age_median_s=0 if quotes else None,
    )
