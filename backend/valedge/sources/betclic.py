"""Collecteur Betclic.fr direct (API publique gRPC-web protobuf, sans authentification)."""
from __future__ import annotations

import re
import struct
import time
import unicodedata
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

BASE = "https://offering.begmedia.com/web/offering.access.api/offering.access.api.MatchService"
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

SPORTS_BETCLIC: tuple[tuple[str, str, int], ...] = (
    ("football", "football", 25),
    ("tennis", "tennis", 12),
    ("basket", "basketball", 12),
    ("hockey", "ice_hockey", 10),
    ("rugby", "rugby_union", 8),
    ("handball", "handball", 6),
    ("volley", "volleyball", 6),
)

_RE_TOTAL = re.compile(r"([0-9]+(?:[.,][0-9]+)?)")
_RE_HANDICAP = re.compile(r"([+-]?[0-9]+(?:[.,][0-9]+)?)")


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


def _post_grpc(client: httpx.Client, method: str, payload: bytes, timeout: float = 5.0) -> bytes:
    try:
        with client.stream("POST", f"{BASE}/{method}", content=_grpc_frame(payload), headers=HEADERS, timeout=timeout) as r:
            if r.status_code != 200:
                return b""
            buf = bytearray()
            for chunk in r.iter_raw():
                buf.extend(chunk)
                if len(buf) >= 5:
                    ln = struct.unpack(">I", buf[1:5])[0]
                    if ln > 3_000_000:
                        return b""
                    if len(buf) >= 5 + ln:
                        return _first_frame_payload(bytes(buf[: 5 + ln]))
    except Exception:
        return b""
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
                                for cand in (_decode := _dec_pb(item).get(1, []) or [item]):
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

        if any(p in tn for p in ("1ere mi temps", "2eme mi temps", "qt", "periode", "1er set", "2eme set", "extra gains")):
            continue

        # Betclic EarlyWin (+2 buts d'avance) = gagnant dès que l'équipe gagne -> comparable à 1N2
        if "possede 2 buts d avance ou gagne" in tn and sport == "football":
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "EXT"):
                    add("RESULTAT_1N2", q, s["odds"], period="MATCH", ep=True)
            continue

        if tn.startswith("resultat du match") and "rembours" not in tn and "et" not in tn.split():
            per = "TEMPS_REG" if sport == "hockey" else "MATCH"
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "NUL", "EXT"):
                    add("RESULTAT_1N2", q, s["odds"], period=per)
        elif tn.startswith("vainqueur du match") or tn == "vainqueur":
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "EXT"):
                    add("VAINQUEUR", q, s["odds"])
        elif "rembourse si nul" in tn:
            for s in sels:
                q = _who(s["name"], home_n, away_n)
                if q in ("DOM", "EXT"):
                    add("DRAW_NO_BET", q, s["odds"])
        elif tn.startswith("les 2 equipes marquent") and "ou" not in tn and "et" not in tn:
            for s in sels:
                sn = _norm(s["name"])
                if sn == "oui":
                    add("BOTH_TEAMS_TO_SCORE", "YES", s["odds"])
                elif sn == "non":
                    add("BOTH_TEAMS_TO_SCORE", "NO", s["odds"])
        elif tn.startswith(("nombre total de buts", "total de points", "nombre total de points")) and "equipe" not in tn:
            for s in sels:
                sn = s["name"].strip().lower()
                ml = _RE_TOTAL.search(sn)
                if not ml:
                    continue
                ln = float(ml.group(1).replace(",", "."))
                if sn.startswith(("+", "plus")):
                    add("TOTAL", "PLUS", s["odds"], line=ln)
                elif sn.startswith(("-", "moins")):
                    add("TOTAL", "MOINS", s["odds"], line=ln)

    return quotes


def collect_betclic(horizon_h: float = HORIZON_HOURS, timeout_s: float = 18.0) -> FetchResult:
    t0 = time.monotonic()
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    targets: list[dict[str, Any]] = []
    errors: list[str] = []

    with httpx.Client() as client:
        for sport, slug, max_m in SPORTS_BETCLIC:
            if time.monotonic() - t0 > timeout_s * 0.45:
                break
            payload = _f_bytes(1, slug) + _f_bytes(2, "fr") + _f_varint(4, 0) + _f_varint(5, 40)
            frame = _post_grpc(client, "GetMatchesBySportWithNotifications", payload, timeout=4.5)
            if not frame:
                errors.append(f"{sport}: vide")
                continue
            ms = [m for m in _parse_matches_list(frame, sport) if now < m["kickoff"] <= horizon_dt]
            ms.sort(key=lambda m: m["kickoff"])
            targets.extend(ms[:max_m])

    def _fetch_one(m: dict[str, Any]) -> list[BookQuote]:
        if time.monotonic() - t0 > timeout_s - 0.5:
            return []
        with httpx.Client() as c_local:
            ch = _f_varint(1, int(m["id"])) + _f_bytes(2, "fr")
            fr = _post_grpc(c_local, "GetMatchWithNotification", ch, timeout=4.0)
            if not fr:
                return []
            offers = _parse_detail_offers(fr)
            return _offers_to_quotes(m, offers, now)

    quotes: list[BookQuote] = []
    seen_matches: set[str] = set()
    if targets:
        with ThreadPoolExecutor(max_workers=6) as pool:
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
