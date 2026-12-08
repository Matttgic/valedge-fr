"""Collecteur Pinnacle Guest API à 2 étages : Bulk Sport + Sniper Matchup temps réel."""
from __future__ import annotations

import math
import os
import statistics
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from valedge.config import HORIZON_HOURS, PINNACLE_FRESH_SNIPER_S
from valedge.math.devig import market_margin, power_devig
from valedge.models import SharpQuote
from valedge.sources.base import FetchResult, parse_utc_dt

BASE = "https://guest.api.arcadia.pinnacle.com/0.1"
URL_CONFIG = "https://www.pinnacle.com/config/app.json"
DEFAULT_GUEST_KEY = "CmX2KcMrXuFmNg6YFbmTxE0y9CIrOi0R"

SPORTS: dict[int, str] = {
    29: "football",
    33: "tennis",
    4: "basket",
    19: "hockey",
    27: "rugby",
    18: "handball",
    34: "volley",
    15: "football_americain",
    3: "baseball",
}

PERIODS: dict[str, dict[int, str]] = {
    "football": {0: "MATCH", 1: "MT1"},
    "basket": {0: "MATCH", 1: "MT1", 2: "MT2", 3: "QT1", 4: "QT2", 5: "QT3", 6: "QT4"},
    "hockey": {0: "MATCH", 6: "TEMPS_REG", 1: "P1", 2: "P2", 3: "P3"},
    "tennis": {0: "MATCH", 1: "SET1", 2: "SET2"},
    "rugby": {0: "MATCH", 1: "MT1"},
    "handball": {0: "MATCH", 1: "MT1"},
    "volley": {0: "MATCH", 1: "SET1", 2: "SET2", 3: "SET3"},
    "football_americain": {0: "MATCH", 1: "MT1"},
    "baseball": {0: "MATCH"},
}

UNITS = {"Corners": "CORNERS_", "Bookings": "CARTONS_", "Games": "JEUX_", "Points": "POINTS_"}


def american_to_decimal(price: Any) -> float | None:
    if isinstance(price, bool) or price is None:
        return None
    try:
        p = float(price)
    except (TypeError, ValueError):
        return None
    if p == 0.0 or not math.isfinite(p):
        return None
    dec = 1.0 + p / 100.0 if p > 0 else 1.0 + 100.0 / abs(p)
    return round(dec, 4) if math.isfinite(dec) and dec > 1.0 else None


def extract_cache_age_s(headers: httpx.Headers) -> int | None:
    """Mesure l'âge exact du cache Cloudflare via `Age`, `CF-Cache-Status` ou `Date - last-modified`."""
    cf_status = (headers.get("cf-cache-status") or "").strip().upper()
    if cf_status in ("MISS", "EXPIRED", "DYNAMIC"):
        return 0
    raw_age = headers.get("age")
    if raw_age is not None:
        try:
            n = int(str(raw_age).strip())
            if n >= 0:
                return n
        except ValueError:
            pass
    date_hdr = headers.get("date")
    lm_hdr = headers.get("last-modified")
    if date_hdr and lm_hdr:
        try:
            dt_d = parsedate_to_datetime(date_hdr)
            dt_lm = parsedate_to_datetime(lm_hdr)
            return max(0, int((dt_d - dt_lm).total_seconds()))
        except Exception:
            pass
    return None


def _resolve_api_key(client: httpx.Client) -> str:
    env_key = os.environ.get("PINNACLE_API_KEY", "").strip()
    if env_key:
        return env_key
    try:
        r = client.get(URL_CONFIG, timeout=5.0)
        if r.status_code == 200:
            doc = r.json()
            k = ((doc.get("api") or {}).get("haywire") or {}).get("apiKey")
            if isinstance(k, str) and k.strip():
                return k.strip()
    except Exception:
        pass
    return DEFAULT_GUEST_KEY


def _parse_markets_for_matchups(
    matchups: list[dict[str, Any]],
    markets: list[dict[str, Any]],
    sport: str,
    age_s: int | None,
    now: datetime,
    horizon_h: float,
    is_sniper: bool = False,
) -> list[SharpQuote]:
    horizon_dt = now + timedelta(hours=horizon_h)
    by_id: dict[int, dict[str, Any]] = {
        m["id"]: m for m in matchups if isinstance(m, dict) and isinstance(m.get("id"), int)
    }
    period_map = PERIODS.get(sport, {0: "MATCH"})
    freshness = (
        "PINNACLE_SNIPER"
        if (age_s is not None and age_s <= PINNACLE_FRESH_SNIPER_S)
        else ("PINNACLE_CACHE" if (age_s is not None and age_s <= 300) else "STALE")
    )

    quotes: list[SharpQuote] = []
    for mk in markets:
        if not isinstance(mk, dict):
            continue
        status = mk.get("status")
        if status is not None and status != "open":
            continue
        mid = mk.get("matchupId")
        mu = by_id.get(mid)
        if not mu or mu.get("isLive") or mu.get("type") != "matchup":
            continue

        parent = by_id.get(mu.get("parentId")) if mu.get("parentId") else mu
        if not parent or parent.get("isLive"):
            continue
        if mu.get("parentId") and mu.get("units") not in UNITS:
            continue
        unit_prefix = UNITS.get(mu.get("units"), "") if mu.get("parentId") else ""
        if unit_prefix in ("CORNERS_", "CARTONS_"):
            continue  # hors périmètre ANJ

        period = period_map.get(mk.get("period", 0))
        if not period:
            continue
        kickoff = parse_utc_dt(parent.get("startTime"))
        if not kickoff or kickoff <= now or kickoff > horizon_dt:
            continue

        parts = {p.get("alignment"): p.get("name") for p in (parent.get("participants") or []) if isinstance(p, dict)}
        home, away = parts.get("home"), parts.get("away")
        if not home or not away or home == away:
            continue

        prices = mk.get("prices")
        if not isinstance(prices, list) or len(prices) < 2:
            continue

        typ = mk.get("type")
        if sport == "tennis" and not unit_prefix and typ in ("spread", "total"):
            unit_prefix = "SETS_"

        parsed_rows: list[tuple[str, str, float | None, float]] = []
        valid = True
        for p in prices:
            dec = american_to_decimal(p.get("price"))
            if dec is None:
                valid = False
                break
            desig = p.get("designation")
            if typ == "moneyline":
                if len(prices) not in (2, 3):
                    valid = False
                    break
                mname = "RESULTAT_1N2" if len(prices) == 3 else "VAINQUEUR"
                oc = {"home": "DOM", "away": "EXT", "draw": "NUL"}.get(desig)
                ln = None
            elif typ == "spread":
                mname = f"{unit_prefix}HANDICAP"
                oc = {"home": "DOM", "away": "EXT"}.get(desig)
                pts = p.get("points")
                if pts is None:
                    valid = False
                    break
                ln = float(pts) if desig == "home" else -float(pts)
            elif typ == "total":
                mname = f"{unit_prefix}TOTAL"
                oc = {"over": "PLUS", "under": "MOINS"}.get(desig)
                pts = p.get("points")
                if pts is None:
                    valid = False
                    break
                ln = float(pts)
            elif typ == "team_total":
                side = mk.get("side")
                if side not in ("home", "away"):
                    valid = False
                    break
                mname = "TOTAL_DOM" if side == "home" else "TOTAL_EXT"
                oc = {"over": "PLUS", "under": "MOINS"}.get(desig)
                pts = p.get("points")
                if pts is None:
                    valid = False
                    break
                ln = float(pts)
            else:
                valid = False
                break
            if not oc:
                valid = False
                break
            parsed_rows.append((mname, oc, ln, dec))

        if not valid or len(parsed_rows) < 2:
            continue
        odds_list = [r[3] for r in parsed_rows]
        probs = power_devig(odds_list, complete=True)
        marg = market_margin(odds_list)
        if not probs:
            continue

        league = str((parent.get("league") or {}).get("name") or "")
        for (mname, oc, ln, dec), prob in zip(parsed_rows, probs):
            quotes.append(
                SharpQuote(
                    source="pinnacle",
                    sport=sport,
                    league=league,
                    match_id=str(parent["id"]),
                    home=str(home),
                    away=str(away),
                    kickoff=kickoff,
                    market=mname,
                    period=period,
                    line=ln,
                    outcome=oc,
                    raw_odds=dec,
                    fair_prob=round(prob, 6),
                    fair_odds=round(1.0 / prob, 4),
                    margin=round(marg, 4) if marg is not None else None,
                    age_s=age_s,
                    freshness=freshness,
                    collected_at=now,
                    is_sniper=is_sniper,
                    raw_matchup_id=str(parent["id"]),
                )
            )
    return quotes


def collect_pinnacle(horizon_h: float = HORIZON_HOURS, timeout_s: float = 20.0) -> FetchResult:
    """Stage 1 Bulk : collecte tous les sports actifs sur Pinnacle Guest API."""
    t0 = time.monotonic()
    now = datetime.now(UTC)
    all_quotes: list[SharpQuote] = []
    ages: list[int] = []
    match_ids: set[str] = set()
    matchups_cache: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Referer": "https://www.pinnacle.com/",
    }

    with httpx.Client(headers=headers, timeout=8.0, follow_redirects=True) as client:
        api_key = _resolve_api_key(client)
        headers["X-API-Key"] = api_key
        client.headers.update({"X-API-Key": api_key})

        for sid, sport in SPORTS.items():
            if time.monotonic() - t0 > timeout_s:
                errors.append(f"budget dépassé ({sport})")
                break
            try:
                r_mu = client.get(f"{BASE}/sports/{sid}/matchups?brandId=0")
                if r_mu.status_code != 200:
                    errors.append(f"{sport} matchups HTTP {r_mu.status_code}")
                    continue
                r_mk = client.get(f"{BASE}/sports/{sid}/markets/straight")
                if r_mk.status_code != 200:
                    errors.append(f"{sport} markets HTTP {r_mk.status_code}")
                    continue
                mu_list = r_mu.json()
                mk_list = r_mk.json()
                if not isinstance(mu_list, list) or not isinstance(mk_list, list):
                    continue
                age_s = extract_cache_age_s(r_mk.headers)
                if age_s is not None:
                    ages.append(age_s)

                for m in mu_list:
                    if isinstance(m, dict) and isinstance(m.get("id"), int):
                        matchups_cache[str(m["id"])] = m

                qs = _parse_markets_for_matchups(mu_list, mk_list, sport, age_s, now, horizon_h, is_sniper=False)
                for q in qs:
                    match_ids.add(q.match_id)
                all_quotes.extend(qs)
            except Exception as exc:
                errors.append(f"{sport}: {type(exc).__name__}")

    latency = int((time.monotonic() - t0) * 1000)
    age_med = int(statistics.median(ages)) if ages else None
    return FetchResult(
        source_name="pinnacle",
        display_name="Pinnacle",
        role="sharp",
        ok=len(all_quotes) > 0,
        sharp_quotes=all_quotes,
        matches_count=len(match_ids),
        latency_ms=latency,
        error="; ".join(errors[:3]) if errors and not all_quotes else None,
        age_median_s=age_med,
        meta={"api_key": api_key, "matchups_cache": matchups_cache},
    )


def fetch_single_matchup_fresh(
    matchup_ids: list[tuple[str, str]],
    matchups_cache: dict[str, dict[str, Any]],
    api_key: str,
    horizon_h: float = HORIZON_HOURS,
) -> dict[str, list[SharpQuote]]:
    """Stage 2 Sniper : re-interroge /matchups/{id}/markets/straight en parallèle (0–30s)."""
    if not matchup_ids:
        return {}
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.now(UTC)
    refreshed: dict[str, list[SharpQuote]] = {}
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Referer": "https://www.pinnacle.com/",
        "X-API-Key": api_key,
    }

    def _fetch_one(item: tuple[str, str]) -> tuple[str, list[SharpQuote]]:
        mid, sport = item
        parent = matchups_cache.get(mid)
        if not parent:
            return mid, []
        with httpx.Client(headers=headers, timeout=5.0) as client:
            r = client.get(f"{BASE}/matchups/{mid}/markets/straight")
            if r.status_code != 200:
                return mid, []
            mk_list = r.json()
            if not isinstance(mk_list, list):
                return mid, []
            age_s = extract_cache_age_s(r.headers)
            rel_mu = [m for m in matchups_cache.values() if str(m.get("id")) == mid or str(m.get("parentId")) == mid]
            return mid, _parse_markets_for_matchups(rel_mu, mk_list, sport, age_s, now, horizon_h, is_sniper=True)

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_fetch_one, item) for item in matchup_ids[:60]]
        for fut in as_completed(futs):
            try:
                mid, qs = fut.result()
                if qs:
                    refreshed[mid] = qs
            except Exception:
                continue
    return refreshed
