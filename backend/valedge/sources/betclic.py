"""Collecteur Betclic.fr direct (API publique gRPC-web protobuf, sans authentification)."""
from __future__ import annotations

import http.client
import re
import ssl
import struct
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from typing import Any

from valedge.config import HORIZON_HOURS
from valedge.models import BookQuote
from valedge.sources.base import (
    FetchResult,
    build_bookmaker_links,
    is_excluded_market,
    parse_utc_dt,
    safe_odds,
)

BASE_HOST = "offering.begmedia.com"
BASE_PATH = "/web/offering.access.api/offering.access.api.MatchService"
_SSL_CTX = ssl.create_default_context()
HEADERS = {
    "Content-Type": "application/grpc-web+proto",
    "Accept": "*/*",
    "x-grpc-web": "1",
    "x-bg-ref-platform": "DESKTOP",
    "x-bg-regulation": "FR",
    "x-bg-ref-brand": "BETCLIC",
    "x-bg-ref-regulator-zone": "FR",
    "Origin": "https://www.betclic.fr",
    "Referer": "https://www.betclic.fr/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9",
    "Accept-Encoding": "identity",
}

SPORTS_BETCLIC: tuple[tuple[str, str, int, int], ...] = (
    ("football", "football", 120, 4),
    ("tennis", "tennis", 80, 3),
    ("basket", "basketball", 80, 3),
    ("hockey", "ice_hockey", 60, 2),
    ("volley", "volleyball", 45, 2),
    ("handball", "handball", 35, 2),
    ("football_americain", "american_football", 25, 1),
    ("rugby", "rugby_union", 25, 1),
)

_RE_TOTAL = re.compile(r"([0-9]+(?:[.,][0-9]+)?)")
_RE_PERIOD_PREFIX = re.compile(
    r"^\s*(1(?:ere?|re)|2(?:e|eme)|3(?:e|eme)|4(?:e|eme)?|[1-4](?:er|e|eme)?)\s+"
    r"(mi-temps(?:\s*\(seule\))?|periode|qt|set|tiers(?:\s*-?\s*temps)?)\s*-\s*(.+)$",
    re.I,
)
_RE_GAGNE = re.compile(r"^(.+?)\s+gagne de\s+(\d+)\s*(?:buts?|points?|sets?|jeux)?\s*ou\s*\+\s*$", re.I)
_RE_NE_PERD = re.compile(
    r"^(.+?)\s+ne perd pas(?:\s+ou perd de\s+(\d+)\s*(?:buts?|points?|sets?|jeux)?"
    r"\s*(?:exactement|ou\s*-)?)?\s*$",
    re.I,
)
_RE_PAREN_HCP = re.compile(r"^(.+?)\s*\(\s*([+-]?\d+(?:[.,]\d+)?)\s*\)\s*$")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()).strip()


def _enc_varint(val: int) -> bytes:
    out = bytearray()
    while val > 0x7F:
        out.append((val & 0x7F) | 0x80)
        val >>= 7
    out.append(val & 0x7F)
    return bytes(out)


def _f_varint(num: int, val: int) -> bytes:
    return _enc_varint((num << 3) | 0) + _enc_varint(val)


def _f_bytes(num: int, val: str | bytes) -> bytes:
    b = val.encode("utf-8") if isinstance(val, str) else val
    return _enc_varint((num << 3) | 2) + _enc_varint(len(b)) + b


def _grpc_frame(payload: bytes) -> bytes:
    return b"\x00" + struct.pack(">I", len(payload)) + payload


def _dec_varint(data: bytes, pos: int) -> tuple[int, int]:
    res, dec = 0, 0
    while pos < len(data):
        b = data[pos]
        res |= (b & 0x7F) << dec
        pos += 1
        if not (b & 0x80) or dec > 70:
            break
        dec += 7
    return res, pos


def _dec_pb(data: bytes) -> dict[int, list[Any]]:
    fields: dict[int, list[Any]] = {}
    pos = 0
    while pos < len(data):
        tag, pos = _dec_varint(data, pos)
        num, wire = tag >> 3, tag & 0x07
        if num == 0:
            break
        if wire == 0:
            val, pos = _dec_varint(data, pos)
        elif wire == 1:
            if pos + 8 > len(data):
                break
            val, pos = data[pos : pos + 8], pos + 8
        elif wire == 2:
            ln, pos = _dec_varint(data, pos)
            if ln < 0 or pos + ln > len(data):
                break
            val, pos = data[pos : pos + ln], pos + ln
        elif wire == 5:
            if pos + 4 > len(data):
                break
            val, pos = data[pos : pos + 4], pos + 4
        else:
            break
        fields.setdefault(num, []).append(val)
    return fields


def _txt(v: Any) -> str | None:
    if not isinstance(v, (bytes, bytearray)):
        return None
    try:
        return v.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _double(v: Any) -> float | None:
    if not isinstance(v, (bytes, bytearray)) or len(v) != 8:
        return None
    val = struct.unpack("<d", v)[0]
    return safe_odds(val)


def _first_frame_payload(raw: bytes) -> bytes:
    if len(raw) < 5 or raw[0] == 0x80:
        return b""
    length = struct.unpack(">I", raw[1:5])[0]
    if length > 3_000_000 or len(raw) < 5 + length:
        return b""
    return raw[5 : 5 + length]


def _post_grpc(method: str, payload: bytes, timeout: float = 4.0) -> bytes:
    conn = http.client.HTTPSConnection(BASE_HOST, timeout=timeout, context=_SSL_CTX)
    try:
        conn.request(
            "POST",
            f"{BASE_PATH}/{method}",
            body=_grpc_frame(payload),
            headers=HEADERS,
        )
        r = conn.getresponse()
        if r.status != 200:
            return b""
        buf = bytearray()
        while True:
            chunk = r.read1(65536)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) >= 5:
                ln = struct.unpack(">I", buf[1:5])[0]
                if ln > 3_000_000:
                    return b""
                if len(buf) >= 5 + ln:
                    return _first_frame_payload(bytes(buf[: 5 + ln]))
    except Exception:
        return b""
    finally:
        conn.close()
    return b""


def _parse_matches_list(frame: bytes, sport: str) -> list[dict[str, Any]]:
    root = _dec_pb(frame)
    out: list[dict[str, Any]] = []
    for env in root.get(1, []):
        if not isinstance(env, (bytes, bytearray)):
            continue
        for raw_m in _dec_pb(env).get(3, []):
            if not isinstance(raw_m, (bytes, bytearray)):
                continue
            c = _dec_pb(raw_m)
            mid = c.get(1, [None])[0]
            if not isinstance(mid, int):
                continue
            name = next((_txt(v) for v in c.get(2, []) if _txt(v) and " - " in (_txt(v) or "")), None)
            debut_raw = next((_txt(v) for v in c.get(3, []) if _txt(v) and ("T" in (_txt(v) or "") or "-" in (_txt(v) or ""))), None)
            comp = ""
            if 8 in c and isinstance(c[8][0], (bytes, bytearray)):
                comp = _txt(_dec_pb(c[8][0]).get(2, [None])[0]) or ""
            teams = []
            for eq in c.get(12, []):
                if isinstance(eq, (bytes, bytearray)):
                    nm = _txt(_dec_pb(eq).get(3, [b""])[0])
                    if nm:
                        teams.append(nm.strip())
            home, away = (teams + [None, None])[:2]
            if (not home or not away) and name and " - " in name:
                l_part, r_part = name.split(" - ", 1)
                home = home or l_part.strip()
                away = away or r_part.strip()
            dt = parse_utc_dt(debut_raw)
            if home and away and dt:
                out.append({"id": mid, "sport": sport, "home": home, "away": away, "kickoff": dt, "league": comp})
    return out


def _parse_detail_offers(frame: bytes) -> list[dict[str, Any]]:
    root = _dec_pb(frame)
    out: list[dict[str, Any]] = []
    for env in root.get(1, []):
        if not isinstance(env, (bytes, bytearray)):
            continue
        for mpb in _dec_pb(env).get(1, []):
            if not isinstance(mpb, (bytes, bytearray)):
                continue
            for mkt_env in _dec_pb(mpb).get(11, []):
                if not isinstance(mkt_env, (bytes, bytearray)):
                    continue
                ce = _dec_pb(mkt_env)
                for raw in ce.get(3, []) + ce.get(1, []):
                    if not isinstance(raw, (bytes, bytearray)):
                        continue
                    cm = _dec_pb(raw)
                    if 9 in cm and cm[9][0] == 3:
                        continue
                    title = _txt(cm.get(2, [None])[0]) or _txt(cm.get(3, [None])[0])
                    if not title or len(title) <= 2:
                        continue
                    sels: list[dict[str, Any]] = []
                    for sb in cm.get(16, []):
                        if not isinstance(sb, (bytes, bytearray)):
                            continue
                        cs = _dec_pb(sb)
                        if 14 in cs and cs[14][0] != 1:
                            continue
                        snom = next((_txt(cs[k][0]) for k in (10, 11, 2, 3) if k in cs and _txt(cs[k][0])), None)
                        cote = _double(cs.get(12, [None])[0])
                        if snom and cote:
                            sels.append({"name": snom.strip(), "odds": cote})
                    if not sels:
                        for grp in cm.get(10, []):
                            if not isinstance(grp, (bytes, bytearray)):
                                continue
                            for item in _dec_pb(grp).get(1, []):
                                if not isinstance(item, (bytes, bytearray)):
                                    continue
                                for cand in (_dec_pb(item).get(1, []) or [item]):
                                    if not isinstance(cand, (bytes, bytearray)):
                                        continue
                                    cs = _dec_pb(cand)
                                    if 14 in cs and cs[14][0] != 1:
                                        continue
                                    snom = next((_txt(cs[k][0]) for k in (10, 11, 2, 3) if k in cs and _txt(cs[k][0])), None)
                                    cote = _double(cs.get(12, [None])[0])
                                    if snom and cote:
                                        sels.append({"name": snom.strip(), "odds": cote})
                    if sels:
                        out.append({"title": title.strip(), "selections": sels})
    return out


def _who(name: str, home_n: str, away_n: str) -> str | None:
    n = _norm(name)
    if n in ("nul", "match nul", "draw", "x", "n"):
        return "NUL"
    if n == home_n or (len(home_n) >= 4 and home_n in n and away_n not in n):
        return "DOM"
    if n == away_n or (len(away_n) >= 4 and away_n in n and home_n not in n):
        return "EXT"
    return None


def _extract_period_and_body(tn: str, sport: str = "") -> tuple[str | None, str]:
    if "extra gains" in tn or "mi-temps / fin" in tn or "mi temps / fin" in tn:
        return None, tn
    if re.search(r"\b(?:periode|period|tiers|set|manche|mi-temps|qt)\s*(?:2|3|4|5)\b", tn):
        return None, tn
    m = _RE_PERIOD_PREFIX.match(tn)
    if m:
        ord_tok, unit_tok, body = m.group(1).lower(), m.group(2).lower(), m.group(3).strip()
        if "qt" in unit_tok:
            return ("QT1", body) if (sport == "basket" and ord_tok.startswith("1")) else (None, body)
        if not ord_tok.startswith("1"):
            return None, body
        if "mi-temps" in unit_tok:
            return "MT1", body
        if "set" in unit_tok:
            return "SET1", body
        if "periode" in unit_tok or "tiers" in unit_tok:
            return "P1", body
        return None, body
    if sport == "basket" and tn.startswith(("1er qt ", "1er quart-temps ")):
        prefix_kw = "qt" if tn.startswith("1er qt ") else "quart-temps"
        return "QT1", tn.split(prefix_kw, 1)[1].strip(" -")
    if any(b in tn for b in ("2eme mi-temps", "2e mi-temps", "2eme set", "2e set", "3eme set", "2eme periode", "3eme periode", "1er qt", "2eme qt", "3eme qt", "4eme qt")):
        return None, tn
    if tn.startswith(("1ere mi-temps ", "1re mi-temps ")):
        return "MT1", tn.split("mi-temps", 1)[1].strip(" -")
    return "MATCH", tn


def _handicap_market_code(body: str, sport: str) -> str | None:
    if not re.match(
        r"(?:ecart (?:de (?:buts|points|sets|jeux)(?: entre les equipes)?|entre les equipes)|vainqueur avec handicap)\b",
        body,
    ):
        return None
    if sport in ("football", "hockey", "handball"):
        return "HANDICAP" if "point" not in body and "set" not in body and "jeu" not in body else None
    if sport in ("basket", "football_americain", "rugby"):
        return "HANDICAP" if "point" in body or "equipes" in body else None
    if sport == "tennis":
        if "set" in body:
            return "SETS_HANDICAP"
        if "jeu" in body:
            return "JEUX_HANDICAP"
        return None
    if sport == "volley":
        if "set" in body and "point" not in body:
            return "SETS_HANDICAP"
        if "point" in body:
            return "POINTS_HANDICAP"
        return None
    return None


def _offers_to_quotes(match: dict[str, Any], offers: list[dict[str, Any]], now: datetime) -> list[BookQuote]:
    sport = match["sport"]
    home, away = match["home"], match["away"]
    home_n, away_n = _norm(home), _norm(away)
    mid = match["id"]
    league = match.get("league", "")
    kickoff = match["kickoff"]
    url, sec_url = build_bookmaker_links("betclic", mid, sport, league, home, away)

    quotes: list[BookQuote] = []
    seen: set[tuple] = set()

    def add(market: str, outcome: str, odds: float, line: float | None = None, period: str = "MATCH", ep: bool = False) -> None:
        k = (market, period, line, outcome)
        if k in seen:
            return
        seen.add(k)
        quotes.append(
            BookQuote(
                bookmaker="betclic",
                bookmaker_label="Betclic",
                sport=sport,
                league=league,
                match_id=f"betclic|{mid}",
                home=home,
                away=away,
                kickoff=kickoff,
                market=market,
                period=period,
                line=line,
                outcome=outcome,
                odds=odds,
                collected_at=now,
                url=url,
                secondary_url=sec_url,
                ep_included=ep,
            )
        )

    for off in offers:
        title = str(off["title"])
        if is_excluded_market(title):
            continue
        tn = _norm(title)
        sels = off["selections"]

        period, body = _extract_period_and_body(tn, sport)
        if not period:
            continue

        # Betclic EarlyWin (+2 buts d'avance)
        if period == "MATCH" and "possede 2 buts d avance ou gagne" in body and sport == "football":
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "EXT"):
                    add("RESULTAT_1N2", q, s["odds"], period="MATCH", ep=True)
            continue

        if body.startswith("resultat du match") and "rembours" not in body and " & " not in body and " et " not in f" {body} ":
            per = "TEMPS_REG" if (sport == "hockey" and period == "MATCH") else period
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "NUL", "EXT"):
                    add("RESULTAT_1N2", q, s["odds"], period=per)
            continue

        if body.startswith("vainqueur du match") or body in ("vainqueur", "vainqueur du set"):
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "EXT"):
                    add("VAINQUEUR", q, s["odds"], period=period)
            continue

        if "rembourse si nul" in body:
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "EXT"):
                    add("DRAW_NO_BET", q, s["odds"], period=period)
            continue

        if body.startswith("les 2 equipes marquent") and "ou" not in body and "et" not in body and "&" not in body:
            for s in sels:
                sn = _norm(s["name"])
                if sn == "oui":
                    add("BOTH_TEAMS_TO_SCORE", "YES", s["odds"], period=period)
                elif sn == "non":
                    add("BOTH_TEAMS_TO_SCORE", "NO", s["odds"], period=period)
            continue

        # Handicaps 2 issues Betclic (« X gagne de N ou + » / « Y ne perd pas ou perd de M ou - »)
        hcp_mk = _handicap_market_code(body, sport)
        if hcp_mk:
            pairs: dict[float, dict[str, float]] = {}
            for s in sels:
                sname = _norm(s["name"])
                mg = _RE_GAGNE.match(sname)
                mp = _RE_NE_PERD.match(sname) if not mg else None
                mh = _RE_PAREN_HCP.match(sname) if (not mg and not mp) else None
                if mg:
                    team, val = mg.group(1), -(int(mg.group(2)) - 0.5)
                elif mp:
                    team, val = mp.group(1), (int(mp.group(2)) if mp.group(2) else 0) + 0.5
                elif mh:
                    team = mh.group(1)
                    val = float(mh.group(2).replace(",", "."))
                else:
                    continue
                oc = _who(team, home_n, away_n)
                if oc not in ("DOM", "EXT"):
                    continue
                home_line = round(val if oc == "DOM" else -val, 3)
                pairs.setdefault(home_line, {})[oc] = s["odds"]
            hcp_per = "TEMPS_REG" if (sport == "hockey" and period == "MATCH") else period
            for hline, pair in pairs.items():
                if "DOM" in pair and "EXT" in pair:
                    add(hcp_mk, "DOM", pair["DOM"], line=hline, period=hcp_per)
                    add(hcp_mk, "EXT", pair["EXT"], line=hline, period=hcp_per)
            continue

        # Totaux match / équipe / sets / jeux / points
        is_total_title = (
            body.startswith(("nombre total de ", "total de ", "nombre de "))
            or ("plus / moins" in body or "plus/moins" in body)
        )
        if is_total_title:
            is_team_h = len(home_n) >= 3 and home_n in body and away_n not in body
            is_team_a = len(away_n) >= 3 and away_n in body and home_n not in body
            if is_team_h:
                mk_tot = "TOTAL_DOM"
            elif is_team_a:
                mk_tot = "TOTAL_EXT"
            elif "equipe" in body:
                continue
            elif sport == "tennis" and ("jeu" in body or "jeux" in body):
                mk_tot = "JEUX_TOTAL"
            elif sport in ("tennis", "volley") and "set" in body and "point" not in body:
                mk_tot = "SETS_TOTAL"
            elif sport == "volley" and "point" in body:
                mk_tot = "POINTS_TOTAL"
            else:
                mk_tot = "TOTAL"

            for s in sels:
                sn = s["name"].strip().lower()
                ml = _RE_TOTAL.search(sn)
                if not ml:
                    continue
                ln = float(ml.group(1).replace(",", "."))
                if sn.startswith(("+", "plus")):
                    add(mk_tot, "PLUS", s["odds"], line=ln, period=period)
                elif sn.startswith(("-", "moins")):
                    add(mk_tot, "MOINS", s["odds"], line=ln, period=period)

    return quotes


def collect_betclic(horizon_h: float = HORIZON_HOURS, timeout_s: float = 45.0) -> FetchResult:
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    targets_by_id: dict[int, dict[str, Any]] = {}
    errors: list[str] = []

    def _fetch_sport_list(item: tuple[str, str, int, int]) -> tuple[str, list[dict[str, Any]], str | None]:
        sport, slug, max_m, pages = item
        found: list[dict[str, Any]] = []
        for p_idx in range(pages):
            if time.monotonic() >= t0 + timeout_s * 0.35:
                break
            offset = p_idx * 40
            payload = _f_bytes(1, slug) + _f_bytes(2, "fr") + _f_varint(4, offset) + _f_varint(5, 40)
            frame = _post_grpc("GetMatchesBySportWithNotifications", payload, timeout=4.5)
            if not frame:
                if p_idx == 0:
                    return sport, [], f"{sport}: vide"
                break
            ms = _parse_matches_list(frame, sport)
            valid = [m for m in ms if now < m["kickoff"] <= horizon_dt]
            found.extend(valid)
            if len(ms) < 35:
                break
        found.sort(key=lambda m: m["kickoff"])
        return sport, found[:max_m], None

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_fetch_sport_list, item) for item in SPORTS_BETCLIC]
        for fut in as_completed(futs):
            try:
                _sp, ms, err = fut.result()
                if err:
                    errors.append(err)
                for m in ms:
                    targets_by_id.setdefault(int(m["id"]), m)
            except Exception:
                continue

    targets = sorted(targets_by_id.values(), key=lambda m: m["kickoff"])

    def _fetch_one(m: dict[str, Any]) -> list[BookQuote]:
        if time.monotonic() >= deadline - 1.5:
            return []
        ch = _f_varint(1, int(m["id"])) + _f_bytes(2, "fr")
        fr = _post_grpc("GetMatchWithNotification", ch, timeout=4.0)
        if not fr:
            return []
        offers = _parse_detail_offers(fr)
        return _offers_to_quotes(m, offers, now)

    quotes: list[BookQuote] = []
    seen_matches: set[str] = set()
    if targets:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_fetch_one, m) for m in targets]
            for fut in as_completed(futs):
                try:
                    qs = fut.result()
                    for q in qs:
                        seen_matches.add(q.match_id)
                    quotes.extend(qs)
                except Exception:
                    continue

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name="betclic",
        display_name="Betclic",
        role="bookmaker",
        ok=len(quotes) > 0,
        book_quotes=quotes,
        matches_count=len(seen_matches),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes else None,
    )
