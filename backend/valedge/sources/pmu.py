"""Collecteur PMU.fr (API publique Kambi pmusportsfr)."""
from __future__ import annotations

import re
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from valedge.config import HORIZON_HOURS
from valedge.models import BookQuote
from valedge.sources.base import (
    FetchResult,
    build_bookmaker_links,
    is_excluded_market,
    parse_utc_dt,
    safe_odds,
)

BASE = "https://eu1.offering-api.kambicdn.com/offering/v2018/pmusportsfr"
PARAMS = {"lang": "fr_FR", "market": "FR", "client_id": "2", "channel_id": "1"}

ENDPOINTS_BY_SPORT: dict[str, list[str]] = {
    "football": [
        "listView/football/england/premier_league.json",
        "listView/football/france/ligue_1.json",
        "listView/football/france/ligue_2.json",
        "listView/football/spain/la_liga.json",
        "listView/football/germany/bundesliga.json",
        "listView/football/italy/serie_a.json",
        "listView/football/champions_league.json",
        "listView/football/europa_league.json",
        "listView/football.json",
    ],
    "tennis": ["listView/tennis.json"],
    "basket": ["listView/basketball/nba.json", "listView/basketball.json"],
    "hockey": ["listView/ice_hockey/nhl.json", "listView/ice_hockey.json"],
    "rugby": ["listView/rugby_union.json"],
    "handball": ["listView/handball.json"],
    "volley": ["listView/volleyball.json"],
    "football_americain": ["listView/american_football/nfl.json", "listView/american_football.json"],
    "baseball": ["listView/baseball.json"],
}

_ISSUES = {
    "OT_ONE": "DOM",
    "OT_CROSS": "NUL",
    "OT_TWO": "EXT",
    "OT_OVER": "PLUS",
    "OT_UNDER": "MOINS",
    "OT_YES": "YES",
    "OT_NO": "NO",
}

_NON_RESULT_RE = re.compile(
    r"first goal|premier but|first team|premi[eè]re [eé]quipe|\bto score\b|[àa] marquer|"
    r"last team|derni[eè]re [eé]quipe|first to|premier [àa]|race to|touchdown|marge|"
    r"winning margin|prochain but|next goal|premier essai|first try",
    re.I,
)


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().strip()


def _detect_period(label_fr: str, label_en: str, sport: str, market_code: str) -> str:
    txt = _norm(f"{label_fr} {label_en}")
    if "mi-temps" in txt or "half time" in txt or "1st half" in txt or "halftime" in txt:
        if "2e" in txt or "2nd" in txt or "second" in txt:
            return "MT2"
        return "MT1"
    if "1re periode" in txt or "1st period" in txt or "premiere periode" in txt:
        return "P1"
    if "2e periode" in txt or "2nd period" in txt:
        return "P2"
    if "3e periode" in txt or "3rd period" in txt:
        return "P3"
    if "1er set" in txt or "1st set" in txt:
        return "SET1"
    if "2e set" in txt or "2nd set" in txt:
        return "SET2"
    if sport == "hockey" and market_code == "RESULTAT_1N2":
        return "TEMPS_REG"
    if sport in ("hockey", "basket") and ("temps reglementaire" in txt or "regular time" in txt):
        return "TEMPS_REG"
    return "MATCH"


def _parse_offer(
    offer: dict[str, Any],
    ev: dict[str, Any],
    sport: str,
    now: datetime,
) -> list[BookQuote]:
    crit = offer.get("criterion") or {}
    label_fr = str(crit.get("label") or "")
    label_en = str(crit.get("englishLabel") or label_fr)
    occ = str(crit.get("occurrenceType") or "").upper()
    if occ in ("CORNERS", "CORNER", "CARDS", "CARD", "BOOKINGS", "BOOKING"):
        return []
    if is_excluded_market(f"{label_fr} {label_en}"):
        return []

    offer_type = str((offer.get("betOfferType") or {}).get("englishName") or "")
    if offer_type.startswith("Player"):
        return []

    en_low = label_en.lower()
    fr_low = label_fr.lower()
    if "et" in fr_low.split() or "and" in en_low.split() or "ou" in fr_low.split():
        if "rembours" not in fr_low:
            return []

    home = str(ev.get("homeName") or "").strip()
    away = str(ev.get("awayName") or "").strip()
    if not home or not away:
        return []
    kickoff = parse_utc_dt(ev.get("start"))
    if not kickoff:
        return []

    market_code: str | None = None
    if offer_type == "Match" and not _NON_RESULT_RE.search(f"{label_en} {label_fr}"):
        n_outcomes = len(offer.get("outcomes") or [])
        market_code = "RESULTAT_1N2" if n_outcomes == 3 else "VAINQUEUR"
    elif "both teams to score" in en_low or "les deux equipes marquent" in _norm(label_fr):
        if "au moins" not in _norm(label_fr) and "at least" not in en_low:
            market_code = "BOTH_TEAMS_TO_SCORE"
    elif "draw no bet" in en_low or "rembours" in _norm(label_fr):
        market_code = "DRAW_NO_BET"
    elif offer_type == "Over/Under" or en_low.startswith("total"):
        if "par " in fr_low or " by " in en_low or "equipe" in _norm(label_fr):
            return []
        if "set" in en_low and "point" not in en_low and "game" not in en_low:
            market_code = "SETS_TOTAL"
        elif sport == "tennis" and ("jeu" in fr_low or "game" in en_low):
            market_code = "JEUX_TOTAL"
        else:
            market_code = "TOTAL"
    elif offer_type == "Handicap" or en_low == "handicap":
        if "game" in en_low or "jeu" in fr_low:
            market_code = "JEUX_HANDICAP"
        elif "set" in en_low:
            market_code = "SETS_HANDICAP"
        else:
            market_code = "HANDICAP"

    if not market_code:
        return []

    period = _detect_period(label_fr, label_en, sport, market_code)
    eid = str(ev.get("id"))
    league = str(ev.get("group") or "")
    url, sec_url = build_bookmaker_links("pmu", eid, sport, league, home, away)

    out: list[BookQuote] = []
    for o in offer.get("outcomes") or []:
        if not isinstance(o, dict) or o.get("status") not in (None, "OPEN"):
            continue
        raw_odds = o.get("odds")
        if raw_odds is None:
            continue
        odds = safe_odds(float(raw_odds) / 1000.0)
        if odds is None:
            continue
        oc = _ISSUES.get(str(o.get("type") or ""))
        if not oc:
            continue
        line = None
        if o.get("line") is not None:
            try:
                line = round(float(o["line"]) / 1000.0, 3)
            except (TypeError, ValueError):
                continue
        if market_code.endswith("HANDICAP") and line is None:
            continue
        if market_code.endswith("TOTAL") and line is None:
            continue
        if market_code == "HANDICAP" and oc == "EXT" and line is not None:
            # Chez Kambi, line est sur le participant lui-même -> on normalise sur le handicap domicile
            line = -line

        out.append(
            BookQuote(
                bookmaker="pmu",
                bookmaker_label="PMU",
                sport=sport,
                league=league,
                match_id=f"pmu|{eid}",
                home=home,
                away=away,
                kickoff=kickoff,
                market=market_code,
                period=period,
                line=line,
                outcome=oc,
                odds=odds,
                collected_at=now,
                url=url,
                secondary_url=sec_url,
            )
        )
    return out


def collect_pmu(horizon_h: float = HORIZON_HOURS, timeout_s: float = 18.0) -> FetchResult:
    t0 = time.monotonic()
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes: list[BookQuote] = []
    seen_keys: set[tuple] = set()
    seen_matches: set[str] = set()
    errors: list[str] = []

    with httpx.Client(headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}, timeout=7.0) as client:
        for sport, paths in ENDPOINTS_BY_SPORT.items():
            for path in paths:
                if time.monotonic() - t0 > timeout_s:
                    break
                try:
                    r = client.get(f"{BASE}/{path}", params=PARAMS)
                    if r.status_code == 429:
                        errors.append("HTTP 429")
                        break
                    if r.status_code != 200:
                        continue
                    doc = r.json()
                    for wrap in doc.get("events") or []:
                        if not isinstance(wrap, dict):
                            continue
                        ev = wrap.get("event") or {}
                        if ev.get("state") != "NOT_STARTED":
                            continue
                        ko = parse_utc_dt(ev.get("start"))
                        if not ko or ko <= now or ko > horizon_dt:
                            continue
                        offers = wrap.get("betOffers") or []
                        for off in offers:
                            for q in _parse_offer(off, ev, sport, now):
                                key = (q.match_id, q.market, q.period, q.line, q.outcome)
                                if key not in seen_keys:
                                    seen_keys.add(key)
                                    seen_matches.add(q.match_id)
                                    quotes.append(q)
                except Exception as exc:
                    errors.append(f"{sport}: {type(exc).__name__}")

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name="pmu",
        display_name="PMU",
        role="bookmaker",
        ok=len(quotes) > 0,
        book_quotes=quotes,
        matches_count=len(seen_matches),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes else None,
    )
