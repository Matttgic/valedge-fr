"""Collecteur unifié Unibet.fr / Parions Sport En Ligne (flux LVS partagé).

IMPORTANT : Unibet.fr et Parions Sport En Ligne (FDJ) partagent le même backend LVS (mêmes IDs et cotes).
Ils sont traités comme UNE seule source ANJ (`unibet_psel`) afin d'éviter tout faux surebet ou double mise,
tout en fournissant les liens directs vers les deux bookmakers.
La page HTML `enligne.parionssport.fdj.fr/paris-football` sert à extraire `HsToken` + `Ept` (sans DataDome),
avec repli sur `unibet.fr/sport/football`.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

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
    ("https://www.enligne.parionssport.fdj.fr/paris-football", "https://www.enligne.parionssport.fdj.fr/lvs-api"),
    ("https://www.unibet.fr/sport/football", "https://www.unibet.fr/lvs-api"),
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

# Principaux filtres LVS par sport : défaut (None, None) + totaux / handicaps / BTTS
SPORT_FILTERS: dict[str, list[tuple[int | None, int | None]]] = {
    "football": [(None, None), (605, 100), (571, 100), (28, 100), (350, 100), (3007, 100)],
    "tennis": [(None, None), (1028, 113), (840, 113)],
    "basket": [(None, None), (3056, 1195), (3061, 1195)],
    "hockey": [(None, None), (365, 185), (361, 185)],
    "handball": [(None, None), (3050, 1131)],
    "volley": [(None, None), (3046, 142), (3080, 142)],
    "rugby": [(None, None)],
    "football_americain": [(None, None), (188, 119), (10091, 119)],
    "baseball": [(None, None)],
}

_RE_STATE = re.compile(r'<script[^>]*id=["\']serverApp-state["\'][^>]*>(.*?)</script>', re.S)
_RE_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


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


def _classify_market(desc: str, style: str, sport: str) -> tuple[str, str] | None:
    if not desc or is_excluded_market(desc):
        return None
    d = desc.casefold()
    if "mi-temps" in d or "1re" in d or "2e" in d or "quart" in d or "set" in d and "sets" not in d:
        return None
    period = "TEMPS_REG" if (sport == "hockey" and ("1n2" in d or "1 n 2" in d or "temps rég" in d)) else "MATCH"

    if "plus / moins" in d or "plus/moins" in d:
        if " - " in desc:
            return None  # total équipe
        if "set" in d:
            return "SETS_TOTAL", period
        if sport == "tennis" and "jeu" in d:
            return "JEUX_TOTAL", period
        return "TOTAL", period
    if "remboursé si nul" in d or "rembourse si nul" in d:
        return "DRAW_NO_BET", period
    if ("marqueront" in d or re.search(r"\bmarquent\b", d)) and "au moins" not in d and "et" not in d.split():
        return "BOTH_TEAMS_TO_SCORE", period
    if "handicap" in d:
        if style == "WIN_DRAW_WIN_HANDICAP":
            return None
        if sport == "tennis" and "jeu" in d:
            return "JEUX_HANDICAP", period
        return "HANDICAP", period
    if re.fullmatch(r"(1\s*n\s*2|face à face|vainqueur)(\s.*)?", d) or style in ("THREE_WAY", "TWO_WAY"):
        return ("RESULTAT_1N2" if "1" in d and "2" in d else "VAINQUEUR"), period
    return None


def collect_unibet_psel(horizon_h: float = HORIZON_HOURS, timeout_s: float = 20.0) -> FetchResult:
    t0 = time.monotonic()
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes: list[BookQuote] = []
    seen_keys: set[tuple] = set()
    seen_matches: set[str] = set()
    errors: list[str] = []

    sess = Session(impersonate="chrome")
    token: str | None = None
    nodes: dict[str, int] = {}
    api_base: str = TOKEN_SOURCES[0][1]

    for page_url, base_url in TOKEN_SOURCES:
        try:
            r = sess.get(page_url, timeout=8, headers={"Accept-Language": "fr-FR,fr;q=0.9"})
            if r.status_code == 200:
                tok, nd = _extract_token_and_nodes(r.text)
                if tok and nd:
                    token, nodes, api_base = tok, nd, base_url
                    break
        except Exception as exc:
            errors.append(type(exc).__name__)

    if not token or not nodes:
        return FetchResult(
            source_name="unibet_psel",
            display_name="Unibet / Parions Sport",
            role="bookmaker",
            ok=False,
            latency_ms=int((time.monotonic() - t0) * 1000),
            error="Jeton LVS introuvable",
        )

    for code, sport in SPORTS_CODES.items():
        node_id = nodes.get(code)
        if not node_id or (time.monotonic() - t0 > timeout_s):
            continue
        events_map: dict[str, dict[str, Any]] = {}
        markets_map: dict[str, dict[str, Any]] = {}
        outcomes_by_mkt: dict[str, list[dict[str, Any]]] = {}

        for mtype, pid in SPORT_FILTERS.get(sport, [(None, None)]):
            if time.monotonic() - t0 > timeout_s:
                break
            params = {"lineId": "1", "originId": "3", "breakdownEventsIntoDays": "true", "showPromotions": "true"}
            if mtype is not None:
                params["marketTypeId"] = str(mtype)
            if pid is not None:
                params["periodId"] = str(pid)
            try:
                r = sess.get(
                    f"{api_base}/next/50/p{node_id}",
                    params=params,
                    headers={"X-LVS-HSToken": token, "Accept": "application/json"},
                    timeout=6,
                )
                new_tok = r.headers.get("X-Lvs-Hstoken")
                if new_tok:
                    token = new_tok
                if r.status_code != 200:
                    continue
                items = (r.json() or {}).get("items") or {}
                for k, v in items.items():
                    if not isinstance(v, dict):
                        continue
                    if k.startswith("e"):
                        if v.get("live") or not v.get("a") or not v.get("b"):
                            continue
                        ko = parse_utc_dt(v.get("start"))
                        if not ko or ko <= now or ko > horizon_dt:
                            continue
                        events_map[k] = {**v, "_ko": ko, "_raw_id": k[1:]}
                    elif k.startswith("m"):
                        markets_map[k] = v
                    elif k.startswith("o"):
                        outcomes_by_mkt.setdefault(str(v.get("parent") or ""), []).append(v)
            except Exception:
                continue

        for mid, mk in markets_map.items():
            ev = events_map.get(str(mk.get("parent") or ""))
            if not ev:
                continue
            desc = str(mk.get("desc") or "")
            style = str(mk.get("style") or "")
            classified = _classify_market(desc, style, sport)
            if not classified:
                continue
            market_code, period = classified
            home, away = str(ev["a"]).strip(), str(ev["b"]).strip()
            raw_id = ev["_raw_id"]
            league = str(ev.get("pdesc") or "")
            url, sec_url = build_bookmaker_links("unibet_psel", raw_id, sport, league, home, away, _lvs_path(ev, raw_id))

            outs = outcomes_by_mkt.get(mid, [])
            if market_code == "VAINQUEUR" and len(outs) == 3:
                market_code = "RESULTAT_1N2"

            # Extract line from market title or outcome desc
            line_from_title = None
            if market_code.endswith("TOTAL"):
                clean_title = desc.replace(home, "").replace(away, "")
                m_ln = _RE_NUM.search(clean_title)
                if m_ln:
                    line_from_title = safe_float(m_ln.group(0))

            for o in outs:
                if o.get("hidden") or o.get("suspended"):
                    continue
                odds = safe_odds(o.get("price"))
                if not odds:
                    continue
                odesc = str(o.get("desc") or "").strip()
                olow = odesc.casefold()
                oc: str | None = None
                line = line_from_title

                if market_code in ("RESULTAT_1N2", "VAINQUEUR", "DRAW_NO_BET"):
                    if olow in ("n", "nul", "x", "match nul"):
                        oc = "NUL" if market_code == "RESULTAT_1N2" else None
                    elif olow == home.casefold() or olow.startswith(home.casefold() + " "):
                        oc = "DOM"
                    elif olow == away.casefold() or olow.startswith(away.casefold() + " "):
                        oc = "EXT"
                elif market_code == "BOTH_TEAMS_TO_SCORE":
                    oc = "YES" if olow in ("oui", "yes") else ("NO" if olow in ("non", "no") else None)
                elif market_code.endswith("TOTAL"):
                    if olow.startswith("plus"):
                        oc = "PLUS"
                    elif olow.startswith("moins"):
                        oc = "MOINS"
                    if line is None:
                        m_ln = _RE_NUM.search(odesc)
                        if m_ln:
                            line = safe_float(m_ln.group(0))
                elif market_code.endswith("HANDICAP"):
                    if olow.startswith(home.casefold()):
                        oc = "DOM"
                    elif olow.startswith(away.casefold()):
                        oc = "EXT"
                    m_ln = re.search(r"\(([+-]?\d+(?:[.,]\d+)?)\)", odesc) or _RE_NUM.search(odesc.replace(home, "").replace(away, ""))
                    if m_ln:
                        val = safe_float(m_ln.group(1) if m_ln.lastindex else m_ln.group(0))
                        if val is not None:
                            line = val if oc == "DOM" else -val

                if not oc:
                    continue
                if (market_code.endswith("TOTAL") or market_code.endswith("HANDICAP")) and line is None:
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
