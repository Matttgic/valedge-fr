"""Export compact JSON d'un cycle ValEdge FR pour ingestion sur Cloudflare Workers + D1."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from valedge.db import Database
from valedge.engine.scanner import ScannerEngine
from valedge.math.matching import canonical_match_key

_FREEBET_MARKETS = frozenset({
    "RESULTAT_1N2",
    "VAINQUEUR",
    "BOTH_TEAMS_TO_SCORE",
    "DRAW_NO_BET",
    "TOTAL",
    "TOTAL_DOM",
    "TOTAL_EXT",
    "JEUX_TOTAL",
    "SETS_TOTAL",
    "HANDICAP",
    "JEUX_HANDICAP",
    "SETS_HANDICAP",
})


def build_ingest_payload(scanner: ScannerEngine, db: Database) -> dict[str, Any]:
    """Assemble un snapshot JSON complet et compact pour Cloudflare D1."""
    with scanner._state_lock:
        matches_all = list(scanner.matches_index.values())
        matches_all.sort(key=lambda m: (not m["has_sharp"], -m["books_count"], m["kickoff"]))
        top_matches = matches_all[:120]
        top_keys = {m["match_key"] for m in top_matches}

        # Déduplication compacte des cotes ANJ pour calcul instantané de /api/freebets côté Edge
        fb_best: dict[tuple, dict[str, Any]] = {}
        for bq in scanner.book_quotes:
            if bq.market not in _FREEBET_MARKETS:
                continue
            mkey = canonical_match_key(bq.sport, bq.home, bq.away, bq.kickoff)
            k = (mkey, bq.bookmaker, bq.market, bq.period, bq.line, bq.outcome)
            cur = fb_best.get(k)
            if cur is None or bq.odds > cur["od"]:
                fb_best[k] = {
                    "mk_key": mkey,
                    "bk": bq.bookmaker,
                    "bl": bq.bookmaker_label,
                    "sp": bq.sport,
                    "lg": bq.league,
                    "h": bq.home,
                    "a": bq.away,
                    "ko": bq.kickoff.isoformat(),
                    "mk": bq.market,
                    "per": bq.period,
                    "ln": bq.line,
                    "oc": bq.outcome,
                    "od": round(bq.odds, 3),
                    "u": bq.url,
                    "su": bq.secondary_url,
                }

        fb_groups: dict[tuple, list[dict[str, Any]]] = {}
        for item in fb_best.values():
            gk = (item["mk_key"], item["mk"], item["per"], item["ln"])
            fb_groups.setdefault(gk, []).append(item)

        freebet_quotes: list[dict[str, Any]] = []
        for grp in fb_groups.values():
            if len({q["bk"] for q in grp}) < 2:
                continue
            freebet_quotes.extend(grp)
            if len(freebet_quotes) >= 2000:
                freebet_quotes = freebet_quotes[:2000]
                break

        opportunities = [o.model_dump(mode="json") for o in scanner.opportunities]
        surebets = [s.model_dump(mode="json") for s in scanner.surebets]
        middles = [m.model_dump(mode="json") for m in scanner.middles]
        summary = scanner.summary.model_dump(mode="json")

    since = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
    history_rows: list[dict[str, Any]] = []
    if top_keys:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT selection_key, bookmaker, odds, ts FROM quote_history WHERE ts >= ? ORDER BY ts DESC LIMIT 3500",
                (since,),
            ).fetchall()
            for r in rows:
                sk = str(r["selection_key"])
                mkey = "|".join(sk.split("|")[:4])
                if mkey in top_keys:
                    history_rows.append(dict(r))
                if len(history_rows) >= 1200:
                    break
            history_rows.reverse()

    return {
        "pushed_at": datetime.now(UTC).isoformat(),
        "summary": summary,
        "sources": db.list_source_health(),
        "opportunities": opportunities,
        "surebets": surebets,
        "middles": middles,
        "matches": top_matches,
        "freebet_quotes": freebet_quotes,
        "ledger": scanner.ledger.get_paper_ledger_summary(),
        "quote_history_recent": history_rows,
    }


def push_ingest_payload(payload: dict[str, Any], push_url: str, push_secret: str) -> tuple[int, str]:
    headers = {
        "Content-Type": "application/json",
        "X-ValEdge-Secret": push_secret,
    }
    with httpx.Client(timeout=25.0) as client:
        r = client.post(push_url, json=payload, headers=headers)
        return r.status_code, r.text[:300]
