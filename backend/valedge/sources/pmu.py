"""Collecteur PMU.fr (API publique Kambi pmusportsfr : group.json + betoffer/event par lots)."""
from __future__ import annotations

import re
import time
import unicodedata
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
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

TERMS_TO_SPORTS: tuple[tuple[str, str], ...] = (
    ("football", "football"),
    ("tennis", "tennis"),
    ("basketball", "basket"),
    ("ice_hockey", "hockey"),
    ("handball", "handball"),
    ("volleyball", "volley"),
    ("rugby_union", "rugby"),
    ("american_football", "football_americain"),
    ("baseball", "baseball"),
)

LEAF_TERMS = frozenset({
    "football",
    "tennis",
    "basketball",
    "ice_hockey",
    "handball",
    "volleyball",
    "rugby_union",
    "american_football",
    "baseball",
})
_PLAFOND_OFFRES = 1950
_MAX_SPLITS = 24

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

_OT_INCL_RE = re.compile(
    r"\s*[-–]?\s*(?:prolongations?(?:\s+et\s+s[eé]ance\s+de\s+tirs?\s+au\s+but)?\s+incluses?|"
    r"including\s+overtime(?:\s+and\s+penalty\s+shootout)?)",
    re.I,
)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()).strip()


def _detect_period(label_fr: str, label_en: str, sport: str, market_code: str) -> str | None:
    txt = _norm(f"{label_fr} {label_en}")
    if re.search(r"\d+\s*:\s*\d+", txt):
        return None
    if re.search(
        r"\b(?:(?:2|3|4|5)(?:e|eme|nd|rd|th)?\s+(?:mi-temps|half|periode|period|tiers|set|manche|quart|quarter|qt)|"
        r"(?:mi-temps|half|periode|period|tiers|set|manche|quart|quarter|qt)\s*(?:2|3|4|5))\b",
        txt,
    ):
        return None
    if sport == "basket" and any(
        q in txt for q in ("1er quart", "1st quarter", "quart-temps 1", "quarter 1", "1er qt", "qt 1")
    ):
        return "QT1"
    if any(q in txt for q in ("quart", "quarter", "inning", "mi-temps/fin", "half time/full time", "ht/ft")):
        return None
    if any(
        q in txt
        for q in ("mi-temps", "half time", "1st half", "halftime", "1re mi-temps", "1ere mi-temps", "half 1")
    ):
        return "MT1"
    if any(
        q in txt
        for q in (
            "1re periode",
            "1ere periode",
            "1st period",
            "premiere periode",
            "1er tiers",
            "periode 1",
            "period 1",
            "tiers 1",
        )
    ):
        return "P1"
    if any(q in txt for q in ("1er set", "1st set", "set 1", "1re manche", "1ere manche", "manche 1")):
        return "SET1"
    if sport == "hockey" and market_code == "RESULTAT_1N2":
        return "TEMPS_REG"
    if sport in ("hockey", "basket") and ("temps reglementaire" in txt or "regular time" in txt):
        return "TEMPS_REG"
    return "MATCH"


_EXCLUDED_OCCURRENCES = frozenset({
    "CORNERS", "CORNER", "CARDS", "CARD", "BOOKINGS", "BOOKING",
    "PENALTIES", "PENALTY", "SHOTS", "FOULS", "OFFSIDES", "THROW_INS", "FREE_KICKS", "ACES",
})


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
    if occ in _EXCLUDED_OCCURRENCES:
        return []

    clean_fr = _OT_INCL_RE.sub("", label_fr).strip(" -–")
    clean_en = _OT_INCL_RE.sub("", label_en).strip(" -–")
    if is_excluded_market(f"{clean_fr} {clean_en}"):
        return []

    offer_type = str((offer.get("betOfferType") or {}).get("englishName") or "")
    if offer_type.startswith("Player"):
        return []

    en_low = _norm(clean_en)
    fr_low = _norm(clean_fr)
    if (" et " in f" {fr_low} " or " and " in f" {en_low} " or " ou " in f" {fr_low} ") and "rembours" not in fr_low:
        return []

    home = str(ev.get("homeName") or "").strip()
    away = str(ev.get("awayName") or "").strip()
    if not home or not away:
        return []
    kickoff = parse_utc_dt(ev.get("start"))
    if not kickoff:
        return []

    home_n = _norm(home)
    away_n = _norm(away)
    outcomes_raw = offer.get("outcomes") or []

    market_code: str | None = None
    if offer_type == "Match" and not _NON_RESULT_RE.search(f"{clean_en} {clean_fr}"):
        market_code = "RESULTAT_1N2" if len(outcomes_raw) == 3 else "VAINQUEUR"
    elif "both teams to score" in en_low or "les deux equipes marquent" in fr_low:
        if "au moins" not in fr_low and "at least" not in en_low:
            market_code = "BOTH_TEAMS_TO_SCORE"
    elif "draw no bet" in en_low or "rembours" in fr_low:
        market_code = "DRAW_NO_BET"
    elif offer_type == "Over/Under" or en_low.startswith("total") or fr_low.startswith("total"):
        if len(outcomes_raw) != 2:
            return []
        is_home_tot = (
            (len(home_n) >= 3 and home_n in fr_low and away_n not in fr_low)
            or (len(home_n) >= 3 and home_n in en_low and away_n not in en_low)
            or "equipe a domicile" in fr_low
            or "home team" in en_low
        )
        is_away_tot = (
            (len(away_n) >= 3 and away_n in fr_low and home_n not in fr_low)
            or (len(away_n) >= 3 and away_n in en_low and home_n not in en_low)
            or "equipe a l'exterieur" in fr_low
            or "equipe visiteuse" in fr_low
            or "away team" in en_low
        )
        if is_home_tot and not is_away_tot:
            market_code = "TOTAL_DOM"
        elif is_away_tot and not is_home_tot:
            market_code = "TOTAL_EXT"
        elif "par " in fr_low or " by " in en_low or "equipe" in fr_low or "team" in en_low:
            return []
        elif sport == "tennis" and "set" in en_low and "point" not in en_low and "game" not in en_low:
            market_code = "SETS_TOTAL"
        elif sport == "tennis" and ("jeu" in fr_low or "game" in en_low):
            market_code = "JEUX_TOTAL"
        elif sport == "volley" and "set" in en_low and "point" not in en_low:
            market_code = "SETS_TOTAL"
        elif sport == "volley" and "point" in f"{fr_low} {en_low}":
            market_code = "POINTS_TOTAL"
        else:
            market_code = "TOTAL"
    elif offer_type == "Handicap" or "handicap" in en_low or "handicap" in fr_low:
        if len(outcomes_raw) != 2:
            return []
        if sport == "tennis" and ("game" in en_low or "jeu" in fr_low):
            market_code = "JEUX_HANDICAP"
        elif "set" in en_low and "point" not in en_low:
            market_code = "SETS_HANDICAP"
        elif sport == "volley" and "point" in f"{fr_low} {en_low}":
            market_code = "POINTS_HANDICAP"
        else:
            market_code = "HANDICAP"

    if not market_code:
        return []

    period = _detect_period(clean_fr, clean_en, sport, market_code)
    if not period:
        return []

    eid = str(ev.get("id"))
    league = str(ev.get("group") or "")
    url, sec_url = build_bookmaker_links("pmu", eid, sport, league, home, away)

    out: list[BookQuote] = []
    for o in outcomes_raw:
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
        if market_code.endswith("TOTAL") or market_code in ("TOTAL_DOM", "TOTAL_EXT"):
            if line is None:
                continue
        if market_code.endswith("HANDICAP") and oc == "EXT" and line is not None:
            # Chez Kambi, line est sur le participant lui-même -> normalisé sur le handicap domicile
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


def _extract_group_leaves(doc: dict[str, Any], allowed_terms: set[str]) -> list[tuple[str, str]]:
    root = doc.get("group") if isinstance(doc.get("group"), dict) else doc
    leaves: list[tuple[str, str]] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, list):
            for child in node:
                walk(child, path)
            return
        if not isinstance(node, dict):
            return
        tk = node.get("termKey")
        nxt = f"{path}/{tk}" if tk else path
        children = [g for g in (node.get("groups") or []) if isinstance(g, dict)]
        clean = nxt.strip("/")
        term = clean.split("/", 1)[0] if clean else ""
        if node.get("sport") and tk and node.get("eventCount") and not children and term in allowed_terms and "/" in clean:
            parts = [p for p in clean.split("/") if p]
            while len(parts) < 4:
                parts.append("all")
            leaves.append((term, f"listView/{'/'.join(parts)}/matches.json"))
        for child in children:
            walk(child, nxt)

    walk(root, "")
    return leaves


def _fetch_batches_with_split(
    client: httpx.Client,
    ordered_events: list[tuple[str, tuple[str, dict[str, Any], datetime]]],
    deadline: float,
    now: datetime,
    quotes: list[BookQuote],
    seen_keys: set[tuple],
    seen_matches: set[str],
    max_splits: int = _MAX_SPLITS,
    plafond_offres: int = _PLAFOND_OFFRES,
) -> bool:
    """Interroge Kambi par lots de 10 et découpe en deux tout lot atteignant ~2 000 offres."""
    queue: deque[list[tuple[str, tuple[str, dict[str, Any], datetime]]]] = deque(
        ordered_events[i : i + 10] for i in range(0, len(ordered_events), 10)
    )
    splits_done = 0
    rate_limited = False

    def _fetch_batch(
        batch: list[tuple[str, tuple[str, dict[str, Any], datetime]]],
    ) -> tuple[list[tuple[str, tuple[str, dict[str, Any], datetime]]], dict[str, Any] | None, int]:
        if time.monotonic() >= deadline - 1.8:
            return batch, None, 0
        ids = ",".join(eid for eid, _ in batch)
        r = client.get(f"{BASE}/betoffer/event/{ids}.json", params=PARAMS)
        if r.status_code == 429:
            return batch, None, 429
        return batch, (r.json() if r.status_code == 200 else None), r.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        while queue and not rate_limited and time.monotonic() < deadline - 2.0:
            wave = [queue.popleft() for _ in range(min(4, len(queue)))]
            futs = [pool.submit(_fetch_batch, b) for b in wave]
            for fut in as_completed(futs):
                try:
                    batch, doc, st = fut.result()
                except Exception:
                    continue
                if st == 429:
                    rate_limited = True
                    continue
                if not isinstance(doc, dict):
                    continue
                batch_meta = {eid: (sport, ev) for eid, (sport, ev, _ko) in batch}
                fresh_evs = {
                    str(e.get("id")): e
                    for e in (doc.get("events") or [])
                    if isinstance(e, dict) and e.get("id")
                }
                offers_raw = doc.get("betOffers") or []
                for off in offers_raw:
                    if not isinstance(off, dict):
                        continue
                    ev_id = str(off.get("eventId") or "")
                    meta = batch_meta.get(ev_id)
                    if not meta:
                        continue
                    sport, fallback_ev = meta
                    ev = fresh_evs.get(ev_id) or fallback_ev
                    for q in _parse_offer(off, ev, sport, now):
                        key = (q.match_id, q.market, q.period, q.line, q.outcome)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            seen_matches.add(q.match_id)
                            quotes.append(q)
                if (
                    len(offers_raw) >= plafond_offres
                    and len(batch) > 1
                    and splits_done < max_splits
                    and not rate_limited
                    and time.monotonic() < deadline - 2.5
                ):
                    splits_done += 1
                    mid = len(batch) // 2
                    queue.append(batch[:mid])
                    queue.append(batch[mid:])

    return rate_limited


def collect_pmu(horizon_h: float = HORIZON_HOURS, timeout_s: float = 50.0) -> FetchResult:
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes: list[BookQuote] = []
    seen_keys: set[tuple] = set()
    seen_matches: set[str] = set()
    errors: list[str] = []
    rate_limited = False

    events_by_id: dict[str, tuple[str, dict[str, Any], datetime]] = {}
    term_to_sport = dict(TERMS_TO_SPORTS)
    headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}

    def _ingest_list_doc(doc: dict[str, Any], sport: str) -> None:
        for wrap in doc.get("events") or []:
            if not isinstance(wrap, dict):
                continue
            ev = wrap.get("event") or {}
            eid = str(ev.get("id") or "")
            if not eid or ev.get("state") != "NOT_STARTED":
                continue
            ko = parse_utc_dt(ev.get("start"))
            if not ko or ko <= now or ko > horizon_dt:
                continue
            events_by_id.setdefault(eid, (sport, ev, ko))
            for off in wrap.get("betOffers") or []:
                for q in _parse_offer(off, ev, sport, now):
                    key = (q.match_id, q.market, q.period, q.line, q.outcome)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        seen_matches.add(q.match_id)
                        quotes.append(q)

    # Phase A : listView globale + toutes feuilles group.json (9 sports ANJ)
    leaf_paths: list[tuple[str, str]] = []
    with httpx.Client(
        headers=headers,
        timeout=6.5,
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=8),
    ) as client:
        for term, sport in TERMS_TO_SPORTS:
            if time.monotonic() >= t0 + timeout_s * 0.22 or rate_limited:
                break
            try:
                r = client.get(f"{BASE}/listView/{term}/all/all/all/matches.json", params=PARAMS)
                if r.status_code == 429:
                    rate_limited = True
                    errors.append("HTTP 429")
                    break
                if r.status_code == 200:
                    _ingest_list_doc(r.json(), sport)
            except Exception as exc:
                errors.append(f"{sport}: {type(exc).__name__}")

        if not rate_limited and time.monotonic() < t0 + timeout_s * 0.28:
            try:
                rg = client.get(f"{BASE}/group.json", params=PARAMS)
                if rg.status_code == 200:
                    all_leaves = _extract_group_leaves(rg.json(), set(LEAF_TERMS))
                    buckets: dict[str, list[tuple[str, str]]] = {}
                    for term, path in all_leaves:
                        buckets.setdefault(term, []).append((term, path))
                    max_len = max((len(v) for v in buckets.values()), default=0)
                    for i in range(max_len):
                        for term, _sp in TERMS_TO_SPORTS:
                            lst = buckets.get(term) or []
                            if i < len(lst):
                                leaf_paths.append(lst[i])
                    leaf_paths = leaf_paths[:120]
            except Exception:
                pass

        if leaf_paths and not rate_limited and time.monotonic() < t0 + timeout_s * 0.35:
            def _fetch_leaf(item: tuple[str, str]) -> tuple[str, dict[str, Any] | None, int]:
                term, path = item
                if time.monotonic() >= t0 + timeout_s * 0.40:
                    return term, None, 0
                r = client.get(f"{BASE}/{path}", params=PARAMS)
                if r.status_code == 429:
                    return term, None, 429
                return term, (r.json() if r.status_code == 200 else None), r.status_code

            with ThreadPoolExecutor(max_workers=4) as pool:
                futs = [pool.submit(_fetch_leaf, item) for item in leaf_paths]
                for fut in as_completed(futs):
                    try:
                        term, doc, st = fut.result()
                        if st == 429:
                            rate_limited = True
                            break
                        if doc:
                            _ingest_list_doc(doc, term_to_sport[term])
                    except Exception:
                        continue

        # Phase B : détail complet par lots de 10 + découpe automatique si plafond Kambi 2 000 atteint
        ordered_events = sorted(events_by_id.items(), key=lambda kv: kv[1][2])[:450]
        if ordered_events and not rate_limited and time.monotonic() < deadline - 2.0:
            if _fetch_batches_with_split(client, ordered_events, deadline, now, quotes, seen_keys, seen_matches):
                rate_limited = True
                if "HTTP 429" not in errors:
                    errors.append("HTTP 429")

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
