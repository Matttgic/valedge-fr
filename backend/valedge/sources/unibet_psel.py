"""Collecteur unifié Unibet.fr / Parions Sport En Ligne (flux LVS partagé).

IMPORTANT : Unibet.fr et Parions Sport En Ligne (FDJ) partagent le même backend LVS (mêmes IDs et cotes).
Ils sont traités comme UNE seule source ANJ (`unibet_psel`) afin d'éviter tout faux surebet ou double mise,
tout en fournissant les liens directs vers les deux bookmakers.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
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
    slugify,
)

TOKEN_SOURCES = (
    ("https://www.unibet.fr/sport/football", "https://www.unibet.fr/lvs-api", "https://www.unibet.fr/"),
    (
        "https://www.enligne.parionssport.fdj.fr/paris-football",
        "https://www.enligne.parionssport.fdj.fr/lvs-api",
        "https://www.enligne.parionssport.fdj.fr/",
    ),
)

SPORTS_CODES: dict[str, str] = {
    "FOOT": "football",
    "TENN": "tennis",
    "BASK": "basket",
    "ICEH": "hockey",
    "HAND": "handball",
    "VOLL": "volley",
    "RUGU": "rugby",
    "AMFB": "football_americain",
    "BASE": "baseball",
}

SPORT_FILTERS: dict[str, list[tuple[int | None, int | None]]] = {
    "football": [
        (1, 100),
        (1, 102),
        (605, 100),
        (605, 102),
        (571, 100),
        (571, 102),
        (350, 100),
        (350, 102),
        (3007, 100),
        (3007, 102),
        (3021, 100),
        (3001, 100),
        (28, 100),
    ],
    "tennis": [(None, None), (68, 113), (68, 114), (1028, 113), (1028, 114), (121066, 113), (840, 113)],
    "basket": [(None, None), (3056, 1195), (3056, 211), (3061, 1195), (3057, 1195), (3060, 209), (3056, 213)],
    "hockey": [(None, None), (361, 185), (361, 186), (365, 185), (370, 185), (376, 185)],
    "handball": [(231, 1131), (3050, 1131), (994031010, 1131)],
    "volley": [(241, 142), (3046, 142), (994056013, 142), (3080, 142)],
    "rugby": [(None, None), (112, 218)],
    "football_americain": [(11, 119), (188, 119), (10091, 119)],
    "baseball": [(19, 205)],
}

_RE_STATE = re.compile(r'<script[^>]*id=["\']serverApp-state["\'][^>]*>(.*?)</script>', re.S)
_RE_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()).strip()


def _extract_token_and_nodes(raw_html: str) -> tuple[str | None, dict[str, int]]:
    m = _RE_STATE.search(raw_html or "")
    if not m:
        return None, {}
    raw_json = html_lib.unescape(m.group(1)).replace("&q;", '"')
    try:
        doc = json.loads(raw_json)
    except ValueError:
        return None, {}
    token = (doc.get("HsToken") or {}).get("hsToken")
    if not isinstance(token, str) or not token:
        token = None
    nodes: dict[str, int] = {}
    for item in ((doc.get("Ept") or {}).get("ept") or []):
        if isinstance(item, dict) and item.get("code") in SPORTS_CODES and isinstance(item.get("id"), int):
            nodes[item["code"]] = item["id"]
    return token, nodes


def _lvs_path(ev: dict[str, Any], raw_id: str) -> str | None:
    path = ev.get("path") if isinstance(ev.get("path"), dict) else {}
    parts = [slugify(path.get("Sport")), slugify(path.get("Category")), slugify(path.get("League"))]
    if not all(parts) or not raw_id.isdigit():
        return None
    return f"/paris-{parts[0]}/{parts[1]}/{parts[2]}/{raw_id}/{slugify(ev.get('desc'))}"


def _next_event_id(doc: dict[str, Any]) -> str | None:
    val = doc.get("nextEventId") if isinstance(doc, dict) else None
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return str(val)
    txt = str(val).strip()
    if txt[:1] in ("e", "E") and txt[1:].isdigit():
        return txt[1:]
    return txt if txt.isdigit() else None


def _detect_period(dn: str, sport: str, is_1n2: bool) -> str | None:
    if any(b in dn for b in ("2e ", "2eme ", "3e ", "3eme ", "4e ", "4eme ", "mi-temps/fin", "mi temps/fin")):
        return None
    if re.search(r"\b(?:quart(?:-temps)?|qt)\s*(?:2|3|4)\b", dn):
        return None
    if sport == "basket" and ("1er quart" in dn or "1er qt" in dn or "quart-temps 1" in dn):
        return "QT1"
    if "quart" in dn or re.search(r"\bqt\b", dn):
        return None
    if "1re mi-temps" in dn or "1ere mi-temps" in dn or "mi-temps" in dn or "mi temps" in dn:
        return "MT1"
    if "1er set" in dn or "1er set" in dn:
        return "SET1"
    if "1er tiers" in dn or "1re periode" in dn or "1ere periode" in dn:
        return "P1"
    if sport == "hockey" and (is_1n2 or "temps reg" in dn):
        return "TEMPS_REG"
    return "MATCH"


_RE_PERIOD_PREFIX = re.compile(
    r"^\s*(?:1(?:[èe]re?)?|1er)\s+(?:mi-temps(?:\s*\(seule\))?|p[ée]riode|tiers|set|quart(?:-temps)?|qt)\s*-\s*",
    re.I,
)


def _classify_market(desc: str, style: str, sport: str, home: str, away: str) -> tuple[str, str] | None:
    if not desc or is_excluded_market(desc):
        return None
    dn = _norm(desc)
    home_n = _norm(home)
    away_n = _norm(away)

    if (" et " in f" {dn} " or " ou " in f" {dn} ") and "rembours" not in dn and "plus / moins" not in dn and "plus/moins" not in dn:
        return None

    is_1n2_hint = "1n2" in dn or "1 n 2" in dn or style == "THREE_WAY"
    period = _detect_period(dn, sport, is_1n2_hint)
    if not period:
        return None

    desc_body = _RE_PERIOD_PREFIX.sub("", desc).strip()
    dn_body = _norm(desc_body)

    if "plus / moins" in dn_body or "plus/moins" in dn_body or dn_body.startswith("total"):
        if " - " in desc_body or "equipe" in dn_body:
            is_h = len(home_n) >= 3 and home_n in dn_body and away_n not in dn_body
            is_a = len(away_n) >= 3 and away_n in dn_body and home_n not in dn_body
            if is_h and not is_a:
                return "TOTAL_DOM", period
            if is_a and not is_h:
                return "TOTAL_EXT", period
            return None
        if "set" in dn and "point" not in dn:
            return "SETS_TOTAL", period
        if sport == "tennis" and "jeu" in dn:
            return "JEUX_TOTAL", period
        if sport == "volley" and "point" in dn:
            return "POINTS_TOTAL", period
        return "TOTAL", period

    if "rembourse si nul" in dn:
        return "DRAW_NO_BET", period
    if ("marqueront" in dn or re.search(r"\bmarquent\b", dn)) and "au moins" not in dn:
        return "BOTH_TEAMS_TO_SCORE", period
    if "handicap" in dn:
        if style == "WIN_DRAW_WIN_HANDICAP":
            return None
        if sport == "tennis" and "jeu" in dn:
            return "JEUX_HANDICAP", period
        if sport in ("tennis", "volley") and "set" in dn and "point" not in dn:
            return "SETS_HANDICAP", period
        if sport == "volley" and "point" in dn:
            return "POINTS_HANDICAP", period
        return "HANDICAP", period
    if re.fullmatch(r"(1\s*n\s*2|face a face|vainqueur|resultat(?:\s+du\s+match)?)(\s.*)?", dn) or style in ("THREE_WAY", "TWO_WAY"):
        return ("RESULTAT_1N2" if ("1" in dn and "2" in dn) or style == "THREE_WAY" else "VAINQUEUR"), period
    return None


def collect_unibet_psel(horizon_h: float = HORIZON_HOURS, timeout_s: float = 50.0) -> FetchResult:
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes: list[BookQuote] = []
    seen_keys: set[tuple] = set()
    seen_matches: set[str] = set()
    errors: list[str] = []

    token: str | None = None
    nodes: dict[str, int] = {}
    api_base: str = TOKEN_SOURCES[0][1]
    referer_url: str = TOKEN_SOURCES[0][2]

    for page_url, base_url, ref_url in TOKEN_SOURCES:
        if token and nodes:
            break
        for imp in ("safari", "firefox", "chrome"):
            if time.monotonic() >= deadline - 5.0:
                break
            try:
                sess_init = Session(impersonate=imp)
                r = sess_init.get(page_url, timeout=8, headers={"Accept": "text/html", "Accept-Language": "fr-FR,fr;q=0.9"})
                if r.status_code == 200:
                    tok, nd = _extract_token_and_nodes(r.text)
                    if tok and nd:
                        token, nodes, api_base, referer_url = tok, nd, base_url, ref_url
                        break
                else:
                    errors.append(f"HTML {r.status_code} ({imp})")
            except Exception as exc:
                errors.append(f"{imp}:{type(exc).__name__}")

    if not token or not nodes:
        return FetchResult(
            source_name="unibet_psel",
            display_name="Unibet / Parions Sport",
            role="bookmaker",
            ok=False,
            latency_ms=int((time.monotonic() - t0) * 1000),
            error="Jeton LVS introuvable",
        )

    # Ordonner les tâches : filtres principaux de tous les sports d'abord, puis filtres secondaires en tourniquet
    tasks: list[tuple[int, str, int | None, int | None, int]] = []
    sec_buckets: list[list[tuple[int, str, int | None, int | None, int]]] = []
    for code, sport in SPORTS_CODES.items():
        node_id = nodes.get(code)
        if not node_id:
            continue
        flts = SPORT_FILTERS.get(sport, [(None, None)])
        tasks.append((node_id, sport, flts[0][0], flts[0][1], 5))
        if len(flts) > 1:
            sec_buckets.append([(node_id, sport, mt, pid, 3) for mt, pid in flts[1:]])

    max_sec = max((len(b) for b in sec_buckets), default=0)
    for i in range(max_sec):
        for b in sec_buckets:
            if i < len(b):
                tasks.append(b[i])

    events_by_sport: dict[str, dict[str, dict[str, Any]]] = {}
    markets_by_sport: dict[str, dict[str, dict[str, Any]]] = {}
    outcomes_by_sport: dict[str, dict[str, list[dict[str, Any]]]] = {}

    lvs_headers = {
        "Accept": "application/json",
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Referer": referer_url,
        "User-Agent": "Mozilla/5.0",
    }

    with httpx.Client(follow_redirects=True, timeout=5.5, headers=lvs_headers) as client:
        for node_id, sport, mtype, pid, max_pages in tasks:
            if time.monotonic() >= deadline - 2.0:
                break
            seen_ev_pages: set[str] = set()
            next_ev: str | None = None

            for page in range(max_pages):
                if time.monotonic() >= deadline - 2.0:
                    break
                params = {"lineId": "1", "originId": "3", "breakdownEventsIntoDays": "true", "showPromotions": "true"}
                if mtype is not None:
                    params["marketTypeId"] = str(mtype)
                if pid is not None:
                    params["periodId"] = str(pid)
                if next_ev:
                    params["nextEventId"] = next_ev

                try:
                    r = client.get(
                        f"{api_base}/next/50/p{node_id}",
                        params=params,
                        headers={"X-LVS-HSToken": token or ""},
                    )
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    break

                new_tok = r.headers.get("X-Lvs-Hstoken") or r.headers.get("x-lvs-hstoken")
                if new_tok:
                    token = new_tok
                if r.status_code != 200:
                    if not quotes:
                        errors.append(f"HTTP {r.status_code}")
                    break
                try:
                    doc = r.json() or {}
                except ValueError:
                    break
                items = doc.get("items") or {}
                if not isinstance(items, dict) or not items:
                    break

                page_ev_keys: set[str] = set()
                page_kos: list[datetime] = []
                ev_map = events_by_sport.setdefault(sport, {})
                mk_map = markets_by_sport.setdefault(sport, {})
                oc_map = outcomes_by_sport.setdefault(sport, {})

                for k, v in items.items():
                    if not isinstance(v, dict):
                        continue
                    if k.startswith("e"):
                        etype = v.get("eType")
                        if etype is not None and etype != "G":
                            continue
                        path_dict = v.get("path") if isinstance(v.get("path"), dict) else {}
                        ev_txt = _norm(
                            f"{v.get('pdesc') or ''} {v.get('desc') or ''} "
                            f"{path_dict.get('League') or ''} {path_dict.get('Category') or ''}"
                        )
                        if "boost" in ev_txt:
                            continue
                        page_ev_keys.add(k)
                        ko = parse_utc_dt(v.get("start"))
                        if ko:
                            page_kos.append(ko)
                        if not v.get("live") and v.get("a") and v.get("b") and ko and now < ko <= horizon_dt:
                            ev_map[k] = {**v, "_ko": ko, "_raw_id": k[1:]}
                    elif k.startswith("m"):
                        mk_map[k] = v
                    elif k.startswith("o"):
                        oc_map.setdefault(str(v.get("parent") or ""), []).append(v)

                if not page_ev_keys or page_ev_keys.issubset(seen_ev_pages):
                    break
                seen_ev_pages.update(page_ev_keys)
                if page_kos and min(page_kos) > horizon_dt:
                    break
                total = doc.get("numberOfEvents")
                if isinstance(total, int) and not isinstance(total, bool) and (page + 1) * 50 >= total:
                    break
                nxt = _next_event_id(doc)
                if not nxt or nxt == next_ev:
                    break
                next_ev = nxt

    for sport, markets_map in markets_by_sport.items():
        events_map = events_by_sport.get(sport, {})
        outcomes_by_mkt = outcomes_by_sport.get(sport, {})

        for mid, mk in markets_map.items():
            ev = events_map.get(str(mk.get("parent") or ""))
            if not ev:
                continue
            desc = str(mk.get("desc") or "")
            style = str(mk.get("style") or "")
            home, away = str(ev["a"]).strip(), str(ev["b"]).strip()
            classified = _classify_market(desc, style, sport, home, away)
            if not classified:
                continue
            market_code, period = classified
            outs = outcomes_by_mkt.get(mid, [])
            if market_code == "VAINQUEUR" and len(outs) == 3:
                market_code = "RESULTAT_1N2"
            if market_code.endswith("HANDICAP") and len(outs) != 2:
                continue

            raw_id = ev["_raw_id"]
            league = str(ev.get("pdesc") or "")
            url, sec_url = build_bookmaker_links("unibet_psel", raw_id, sport, league, home, away, _lvs_path(ev, raw_id))

            line_from_title = None
            if market_code.endswith("TOTAL") or market_code in ("TOTAL_DOM", "TOTAL_EXT"):
                clean_title = desc.replace(home, "").replace(away, "")
                m_ln = _RE_NUM.search(clean_title)
                if m_ln:
                    line_from_title = safe_float(m_ln.group(0))

            home_n = _norm(home)
            away_n = _norm(away)

            for o in outs:
                if o.get("hidden") or o.get("suspended"):
                    continue
                odds = safe_odds(o.get("price"))
                if not odds:
                    continue
                odesc = str(o.get("desc") or "").strip()
                olow = _norm(odesc)
                oc: str | None = None
                line = line_from_title

                if market_code in ("RESULTAT_1N2", "VAINQUEUR", "DRAW_NO_BET"):
                    if olow in ("n", "nul", "x", "match nul"):
                        oc = "NUL" if market_code == "RESULTAT_1N2" else None
                    elif olow == home_n or olow.startswith(home_n + " "):
                        oc = "DOM"
                    elif olow == away_n or olow.startswith(away_n + " "):
                        oc = "EXT"
                elif market_code == "BOTH_TEAMS_TO_SCORE":
                    oc = "YES" if olow in ("oui", "yes") else ("NO" if olow in ("non", "no") else None)
                elif market_code.endswith("TOTAL") or market_code in ("TOTAL_DOM", "TOTAL_EXT"):
                    if olow.startswith("plus"):
                        oc = "PLUS"
                    elif olow.startswith("moins"):
                        oc = "MOINS"
                    if line is None:
                        m_ln = _RE_NUM.search(odesc)
                        if m_ln:
                            line = safe_float(m_ln.group(0))
                elif market_code.endswith("HANDICAP"):
                    if olow == home_n or olow.startswith(home_n + " ") or olow.startswith(home_n + "("):
                        oc = "DOM"
                    elif olow == away_n or olow.startswith(away_n + " ") or olow.startswith(away_n + "("):
                        oc = "EXT"
                    m_ln = re.search(r"\(([+-]?\d+(?:[.,]\d+)?)\)", odesc) or _RE_NUM.search(odesc.replace(home, "").replace(away, ""))
                    if m_ln:
                        val = safe_float(m_ln.group(1) if m_ln.lastindex else m_ln.group(0))
                        if val is not None:
                            line = val if oc == "DOM" else -val

                if not oc:
                    continue
                if (market_code.endswith("TOTAL") or market_code in ("TOTAL_DOM", "TOTAL_EXT") or market_code.endswith("HANDICAP")) and line is None:
                    continue

                key = (raw_id, market_code, period, line, oc)
                if key not in seen_keys:
                    seen_keys.add(key)
                    seen_matches.add(raw_id)
                    quotes.append(
                        BookQuote(
                            bookmaker="unibet_psel",
                            bookmaker_label="Unibet / Parions Sport",
                            sport=sport,
                            league=league,
                            match_id=f"unibet|{raw_id}",
                            home=home,
                            away=away,
                            kickoff=ev["_ko"],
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

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name="unibet_psel",
        display_name="Unibet / Parions Sport",
        role="bookmaker",
        ok=len(quotes) > 0,
        book_quotes=quotes,
        matches_count=len(seen_matches),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes else None,
    )
