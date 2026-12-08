"""Collecteur NetBet.fr (parsing lecture seule de l'état SSR window.__NUXT__ via curl_cffi Chrome)."""
from __future__ import annotations

import re
import time
import unicodedata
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
)

BASE = "https://www.netbet.fr"

PAGES: dict[str, str] = {
    "football": "/football",
    "tennis": "/tennis",
    "basket": "/basketball",
    "hockey": "/hockey-glace",
    "rugby": "/rugby",
    "handball": "/handball",
    "volley": "/volleyball",
    "football_americain": "/foot-us",
    "baseball": "/baseball",
}

_RE_HANDICAP = re.compile(r"^\(([+-]?\d+(?:[.,]\d+)?)\)\s*(.+)$")
_RE_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()).strip()


class _JSLiteralParser:
    """Évaluateur lecture seule de littéraux JavaScript produits par Nuxt SSR."""

    def __init__(self, text: str):
        self.s = text
        self.n = len(text)
        self.i = 0

    def _ws(self) -> None:
        s, n, i = self.s, self.n, self.i
        while i < n and s[i] in " \t\r\n":
            i += 1
        self.i = i

    def _kw(self, word: str) -> bool:
        self._ws()
        end = self.i + len(word)
        if self.s.startswith(word, self.i) and not (end < self.n and (self.s[end].isalnum() or self.s[end] in "_$")):
            self.i = end
            return True
        return False

    def ident(self) -> str:
        self._ws()
        j = self.i
        if j >= self.n or not (self.s[j].isalpha() or self.s[j] in "_$"):
            raise ValueError("ident")
        j += 1
        while j < self.n and (self.s[j].isalnum() or self.s[j] in "_$"):
            j += 1
        res = self.s[self.i : j]
        self.i = j
        return res

    def string(self) -> str:
        quote = self.s[self.i]
        i = self.i + 1
        s, n = self.s, self.n
        out: list[str] = []
        while i < n:
            c = s[i]
            if c == "\\":
                e = s[i + 1]
                i += 2
                if e == "u":
                    out.append(chr(int(s[i : i + 4], 16)))
                    i += 4
                elif e == "n":
                    out.append("\n")
                elif e == "r":
                    out.append("\r")
                elif e == "t":
                    out.append("\t")
                else:
                    out.append(e)
                continue
            if c == quote:
                self.i = i + 1
                return "".join(out)
            out.append(c)
            i += 1
        raise ValueError("string")

    def number(self) -> int | float:
        self._ws()
        j = self.i
        if j < self.n and self.s[j] == "-":
            j += 1
        start = j
        while j < self.n and self.s[j].isdigit():
            j += 1
        if j < self.n and self.s[j] == ".":
            j += 1
            while j < self.n and self.s[j].isdigit():
                j += 1
        if j == start or (j == start + 1 and self.s[start] == "."):
            raise ValueError("number")
        txt = self.s[self.i : j]
        self.i = j
        return float(txt) if "." in txt else int(txt)

    def value(self, env: dict | None) -> Any:
        self._ws()
        if self.i >= self.n:
            raise ValueError("eof")
        c = self.s[self.i]
        if c in ('"', "'"):
            return self.string()
        if c == "{":
            return self.obj(env)
        if c == "[":
            return self.arr(env)
        if c == "-" or c == "." or c.isdigit():
            return self.number()
        if self._kw("null") or self._kw("undefined"):
            return None
        if self._kw("true"):
            return True
        if self._kw("false"):
            return False
        if self._kw("void"):
            self.number()
            return None
        name = self.ident()
        self._ws()
        if self.i < self.n and self.s[self.i] == "(":
            return self.call(name, env)
        if env is None:
            return None
        if name not in env:
            raise ValueError("sym")
        return env[name]

    def call(self, name: str, env: dict | None) -> Any:
        self.i += 1
        args: list[Any] = []
        while True:
            self._ws()
            if self.i < self.n and self.s[self.i] == ")":
                self.i += 1
                break
            args.append(self.value(env))
            self._ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
                continue
            if self.i < self.n and self.s[self.i] == ")":
                self.i += 1
                break
            raise ValueError("call")
        if name == "Array":
            return [] if (len(args) == 1 and isinstance(args[0], int)) else args
        if env is None:
            return None
        raise ValueError("sym")

    def obj(self, env: dict | None) -> dict[str, Any]:
        self.i += 1
        out: dict[str, Any] = {}
        while True:
            self._ws()
            if self.i < self.n and self.s[self.i] == "}":
                self.i += 1
                return out
            key = self.string() if self.s[self.i] in ('"', "'") else self.ident()
            self._ws()
            if self.i >= self.n or self.s[self.i] != ":":
                raise ValueError("obj")
            self.i += 1
            out[key] = self.value(env)
            self._ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
                continue
            if self.i < self.n and self.s[self.i] == "}":
                self.i += 1
                return out
            raise ValueError("obj")

    def arr(self, env: dict | None) -> list[Any]:
        self.i += 1
        out: list[Any] = []
        while True:
            self._ws()
            if self.i < self.n and self.s[self.i] == "]":
                self.i += 1
                return out
            out.append(self.value(env))
            self._ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
                continue
            if self.i < self.n and self.s[self.i] == "]":
                self.i += 1
                return out
            raise ValueError("arr")

    def skip_to_return(self) -> None:
        s, n, i = self.s, self.n, self.i
        while i < n:
            c = s[i]
            if c in "\"'":
                i += 1
                while i < n:
                    if s[i] == "\\":
                        i += 2
                        continue
                    if s[i] == c:
                        i += 1
                        break
                    i += 1
                continue
            if s.startswith("return", i) and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] in "_$")):
                end = i + 6
                if end >= n or not (s[end].isalnum() or s[end] in "_$"):
                    self.i = end
                    return
            i += 1
        raise ValueError("return")


def _parse_nuxt_state(html: str) -> dict | None:
    if not html or "window.__NUXT__=" not in html:
        return None
    start = html.find("window.__NUXT__=") + len("window.__NUXT__=")
    end = html.find("</script>", start)
    if end < 0:
        return None
    script = html[start:end].strip()
    if not script.startswith("(function("):
        return None
    try:
        p = _JSLiteralParser(script)
        p.i = len("(function(")
        params: list[str] = []
        while True:
            p._ws()
            if p.i < p.n and p.s[p.i] == ")":
                p.i += 1
                break
            params.append(p.ident())
            p._ws()
            if p.i < p.n and p.s[p.i] == ",":
                p.i += 1
        p._ws()
        if p.s[p.i] != "{":
            return None
        p.i += 1
        p.skip_to_return()
        p._ws()
        ret_start = p.i
        p.value(None)
        p._ws()
        if p.s.startswith("})(", p.i):
            p.i += 3
        elif p.s.startswith("}(", p.i):
            p.i += 2
        else:
            return None
        args: list[Any] = []
        while True:
            p._ws()
            if p.i < p.n and p.s[p.i] == ")":
                break
            args.append(p.value({}))
            p._ws()
            if p.i < p.n and p.s[p.i] == ",":
                p.i += 1
        env = {name: args[i] if i < len(args) else None for i, name in enumerate(params)}
        res = _JSLiteralParser(script[ret_start:]).value(env)
        return res if isinstance(res, dict) else None
    except Exception:
        return None


def _extract_events(state: dict, sport: str) -> list[dict[str, Any]]:
    comps = ((state.get("state") or {}).get("UFWSClient") or {}).get("components") or {}
    if not isinstance(comps, dict):
        return []
    blocks: list[list] = []
    for k in ("sport_page_all", "prematch_event_list", "sport_page_featured", "top_bets", "last_minutes"):
        node = comps.get(k)
        if not isinstance(node, dict):
            continue
        data = node.get("data") or {}
        if not isinstance(data, dict):
            continue
        if isinstance(data.get("events"), list):
            blocks.append(data["events"])
        for sub in ("last_minutes", "top_bets"):
            blk = data.get(sub) or {}
            if isinstance(blk, dict) and isinstance(blk.get("events"), list):
                blocks.append(blk["events"])

    events_out: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    for blk in blocks:
        for ev in blk:
            if not isinstance(ev, dict) or ev.get("state") == "live" or ev.get("type") == "live":
                continue
            eid = ev.get("id")
            if not eid or eid in seen_ids:
                continue
            seen_ids.add(eid)
            ev["_sport"] = sport
            events_out.append(ev)
    return events_out


def _top_competition_links(state: dict, limit: int = 3) -> list[str]:
    comps = ((state.get("state") or {}).get("UFWSClient") or {}).get("components") or {}
    data = ((comps.get("sport_page_all") or {}).get("data") or {}) if isinstance(comps, dict) else {}
    links = ((data.get("topCompetitions") or {}).get("links") or []) if isinstance(data, dict) else []
    urls: list[str] = []
    for item in links:
        if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith("/"):
            urls.append(item["url"])
        if len(urls) >= limit:
            break
    return urls


def _parse_event_quotes(ev: dict[str, Any], now: datetime, horizon_dt: datetime) -> list[BookQuote]:
    actors = [a for a in (ev.get("actors") or []) if isinstance(a, dict)]
    home = next((a.get("label") for a in actors if a.get("type") == "home"), None)
    away = next((a.get("label") for a in actors if a.get("type") == "away"), None)
    if (not home or not away) and len(actors) >= 2:
        home, away = actors[0].get("label"), actors[1].get("label")
    if not home or not away:
        return []
    home, away = str(home).strip(), str(away).strip()
    ko = parse_utc_dt(ev.get("start"))
    if not ko or ko <= now or ko > horizon_dt:
        return []

    sport = ev["_sport"]
    eid = str(ev["id"])
    league = str(ev.get("competitionLabel") or "")
    url, sec_url = build_bookmaker_links("netbet", eid, sport, league, home, away)

    quotes: list[BookQuote] = []
    for mk in ev.get("markets") or []:
        if not isinstance(mk, dict):
            continue
        bets = mk.get("bets") or []
        if not bets or not isinstance(bets[0], dict):
            continue
        label = str(bets[0].get("label") or "")
        if not label or is_excluded_market(label):
            continue
        style = str(mk.get("selection_order_type") or "")
        l_low = label.casefold()
        lnorm = _norm(label)
        home_n = _norm(home)
        away_n = _norm(away)
        if any(
            p in lnorm
            for p in ("mi-temps", "periode", "period", "tiers", "quart", "manche", "1er set", "2e set", "set 1", "set 2")
        ) or re.search(r"\bqt\b", lnorm):
            continue
        sels = bets[0].get("selections") or []

        market_code: str | None = None
        if style == "1x2":
            market_code = "RESULTAT_1N2"
        elif style in ("12", "winner", "head_to_head") or ("vainqueur" in l_low and "set" not in l_low):
            market_code = "VAINQUEUR"
        elif style == "over_under":
            if len(sels) != 2:
                continue
            if (
                "equipe" in lnorm
                or (len(home_n) >= 3 and home_n in lnorm)
                or (len(away_n) >= 3 and away_n in lnorm)
            ):
                continue
            if sport == "tennis":
                if "set" in lnorm:
                    market_code = "SETS_TOTAL"
                elif "jeu" in lnorm:
                    market_code = "JEUX_TOTAL"
                else:
                    continue
            elif sport == "volley":
                if "set" in lnorm and "point" not in lnorm:
                    market_code = "SETS_TOTAL"
                elif "point" in lnorm:
                    market_code = "POINTS_TOTAL"
                else:
                    continue
            else:
                market_code = "TOTAL"
        elif style == "yes_no" and "marquent" in l_low and "au moins" not in l_low:
            market_code = "BOTH_TEAMS_TO_SCORE"

        if not market_code:
            continue
        period = "TEMPS_REG" if (sport == "hockey" and market_code == "RESULTAT_1N2") else "MATCH"

        for sel in sels:
            if not isinstance(sel, dict):
                continue
            odds = safe_odds(sel.get("odds") if sel.get("odds") is not None else sel.get("odd"))
            if not odds:
                continue
            slbl = str(sel.get("label") or "").strip()
            slow = slbl.casefold()
            oc: str | None = None
            ln: float | None = None

            if market_code in ("RESULTAT_1N2", "VAINQUEUR"):
                if slow in ("n", "nul", "x", "match nul"):
                    oc = "NUL" if market_code == "RESULTAT_1N2" else None
                elif slow == home.casefold():
                    oc = "DOM"
                elif slow == away.casefold():
                    oc = "EXT"
            elif market_code == "BOTH_TEAMS_TO_SCORE":
                oc = "YES" if slow == "oui" else ("NO" if slow == "non" else None)
            elif market_code in ("TOTAL", "JEUX_TOTAL", "SETS_TOTAL", "POINTS_TOTAL"):
                if "plus" in slow:
                    oc = "PLUS"
                elif "moins" in slow:
                    oc = "MOINS"
                m_ln = _RE_NUM.search(slbl) or _RE_NUM.search(label)
                if m_ln:
                    ln = safe_float(m_ln.group(0))
                if ln is None:
                    continue

            if not oc:
                continue
            quotes.append(
                BookQuote(
                    bookmaker="netbet",
                    bookmaker_label="NetBet",
                    sport=sport,
                    league=league,
                    match_id=f"netbet|{eid}",
                    home=home,
                    away=away,
                    kickoff=ko,
                    market=market_code,
                    period=period,
                    line=ln,
                    outcome=oc,
                    odds=odds,
                    collected_at=now,
                    url=url,
                    secondary_url=sec_url,
                )
            )
    return quotes


def collect_netbet(horizon_h: float = HORIZON_HOURS, timeout_s: float = 35.0) -> FetchResult:
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=horizon_h)
    quotes: list[BookQuote] = []
    seen_keys: set[tuple] = set()
    seen_matches: set[str] = set()
    errors: list[str] = []

    comp_limits = {"football": 8, "tennis": 5, "basket": 4, "hockey": 3}
    headers = {"Accept": "text/html", "Accept-Language": "fr-FR,fr;q=0.9", "Referer": BASE + "/"}
    extra_targets: list[tuple[str, str]] = []
    seen_urls: set[str] = set()

    def _ingest_events(events: list[dict[str, Any]]) -> None:
        for ev in events:
            for q in _parse_event_quotes(ev, now, horizon_dt):
                key = (q.match_id, q.market, q.period, q.line, q.outcome)
                if key not in seen_keys:
                    seen_keys.add(key)
                    seen_matches.add(q.match_id)
                    quotes.append(q)

    def _fetch_sport(item: tuple[str, str]) -> tuple[str, list[dict[str, Any]], list[str], str | None]:
        sport, path = item
        if time.monotonic() >= t0 + timeout_s * 0.45:
            return sport, [], [], None
        s = Session(impersonate="chrome")
        try:
            r = s.get(f"{BASE}{path}", timeout=7, headers=headers)
            if r.status_code != 200:
                return sport, [], [], f"{sport}: HTTP {r.status_code}"
            state = _parse_nuxt_state(r.text)
            if not state:
                return sport, [], [], None
            links = _top_competition_links(state, limit=comp_limits[sport]) if sport in comp_limits else []
            return sport, _extract_events(state, sport), links, None
        except Exception as exc:
            return sport, [], [], f"{sport}: {type(exc).__name__}"

    from concurrent.futures import ThreadPoolExecutor, as_completed

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_fetch_sport, item) for item in PAGES.items()]
        for fut in as_completed(futs):
            sport, evs, links, err = fut.result()
            if err:
                errors.append(err)
            _ingest_events(evs)
            for lnk in links:
                if lnk not in seen_urls:
                    seen_urls.add(lnk)
                    extra_targets.append((sport, lnk))

    def _fetch_comp(item: tuple[str, str]) -> list[dict[str, Any]]:
        sport, path = item
        if time.monotonic() >= deadline - 1.5:
            return []
        s = Session(impersonate="chrome")
        try:
            r = s.get(f"{BASE}{path}", timeout=6.5, headers={**headers, "Referer": f"{BASE}{PAGES.get(sport, '/football')}"})
            if r.status_code != 200:
                return []
            state = _parse_nuxt_state(r.text)
            return _extract_events(state, sport) if state else []
        except Exception:
            return []

    if extra_targets and time.monotonic() < deadline - 2.0:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_fetch_comp, item) for item in extra_targets]
            for fut in as_completed(futs):
                try:
                    _ingest_events(fut.result())
                except Exception:
                    continue

    latency = int((time.monotonic() - t0) * 1000)
    return FetchResult(
        source_name="netbet",
        display_name="NetBet",
        role="bookmaker",
        ok=len(quotes) > 0,
        book_quotes=quotes,
        matches_count=len(seen_matches),
        latency_ms=latency,
        error="; ".join(errors[:2]) if errors and not quotes else None,
    )
