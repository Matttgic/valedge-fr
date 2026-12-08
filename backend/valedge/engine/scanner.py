"""Orchestrateur principal ValEdge FR : collecte parallèle, Sniper Pinnacle 2 phases, Anti-Steam & SSE."""
from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from typing import Any

from valedge.config import DEFAULT_BANKROLL, DEFAULT_KELLY_FRACTION, HORIZON_HOURS
from valedge.db import Database
from valedge.engine.alerts import AlertDispatcher
from valedge.engine.ledger import LedgerEngine
from valedge.math.arbitrage import find_anj_middles, find_anj_surebets, find_freebet_conversions
from valedge.math.kelly import (
    cap_match_stakes,
    check_anti_steam,
    classify_verdict_and_confidence,
    effective_edge,
    kelly_stake_pct,
    min_playable_odds,
    sharp_multiplier,
    stake_eur_ceil,
)
from valedge.math.matching import canonical_match_key, match_pair_score
from valedge.models import (
    BookQuote,
    FreebetConv,
    MiddleOpp,
    Opportunity,
    ScanSummary,
    SharpDetail,
    SharpQuote,
    Surebet,
)
from valedge.sources.base import FetchResult
from valedge.sources.betclic import collect_betclic
from valedge.sources.betconstruct import collect_betconstruct
from valedge.sources.matchbook import collect_matchbook
from valedge.sources.netbet import collect_netbet
from valedge.sources.pinnacle import collect_pinnacle, fetch_single_matchup_fresh
from valedge.sources.pmu import collect_pmu
from valedge.sources.polymarket import collect_polymarket
from valedge.sources.smarkets import collect_smarkets
from valedge.sources.unibet_psel import collect_unibet_psel
from valedge.sources.winamax import collect_winamax

_SOURCE_PRIORITY = {"matchbook": 0, "smarkets": 1, "pinnacle": 2, "polymarket": 3}


def _flip_outcome(market: str, outcome: str, line: float | None) -> tuple[str, str, float | None]:
    """Si les équipes d'un match sont inversées entre sharp et bookmaker, inverse le marché équipe, l'issue et le handicap."""
    if market == "TOTAL_DOM":
        new_mk = "TOTAL_EXT"
    elif market == "TOTAL_EXT":
        new_mk = "TOTAL_DOM"
    else:
        new_mk = market
    if outcome == "DOM":
        new_oc = "EXT"
    elif outcome == "EXT":
        new_oc = "DOM"
    else:
        new_oc = outcome
    new_line = (-line if (line is not None and market.endswith("HANDICAP")) else line)
    return new_mk, new_oc, new_line


class EventBus:
    """Bus pub/sub simple pour diffuser les événements SSE aux clients connectés."""

    def __init__(self) -> None:
        self._subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subs.discard(q)

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        msg = {"type": event_type, "data": payload, "ts": datetime.now(UTC).isoformat()}
        for q in list(self._subs):
            if self._loop and self._loop.is_running():
                def _put(queue=q, item=msg):
                    if queue.full():
                        try:
                            queue.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    try:
                        queue.put_nowait(item)
                    except asyncio.QueueFull:
                        pass
                self._loop.call_soon_threadsafe(_put)
            else:
                if not q.full():
                    q.put_nowait(msg)


class ScannerEngine:
    """Exécute les cycles de collecte, matching, sniper Pinnacle, arbitrage et persistance."""

    def __init__(self, db: Database):
        self.db = db
        self.ledger = LedgerEngine(db)
        self.alerts = AlertDispatcher(db)
        self.bus = EventBus()

        self._scan_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._running = False
        self._last_settle_at: datetime | None = None

        self.summary = ScanSummary()
        self.opportunities: list[Opportunity] = []
        self.surebets: list[Surebet] = []
        self.middles: list[MiddleOpp] = []
        self.book_quotes: list[BookQuote] = []
        self.matches_index: dict[str, dict[str, Any]] = {}

    def run_cycle(self, horizon_h: float = HORIZON_HOURS) -> ScanSummary:
        if not self._scan_lock.acquire(blocking=False):
            return self.summary
        self._running = True
        started = datetime.now(UTC)
        t0 = time.monotonic()
        self.bus.publish("scan_started", {"started_at": started.isoformat()})

        try:
            with self.db.connect() as conn:
                cur = conn.execute("INSERT INTO cycles(started_at, status) VALUES (?, 'running')", (started.isoformat(),))
                cycle_id = cur.lastrowid

            # 1. Exécution parallèle des 4 sources sharp + 7 sources ANJ
            jobs = {
                "pinnacle": lambda: collect_pinnacle(horizon_h=horizon_h, timeout_s=35.0),
                "matchbook": lambda: collect_matchbook(horizon_h=horizon_h, timeout_s=25.0),
                "smarkets": lambda: collect_smarkets(horizon_h=horizon_h, timeout_s=22.0),
                "polymarket": lambda: collect_polymarket(horizon_h=horizon_h, timeout_s=18.0),
                "pmu": lambda: collect_pmu(horizon_h=horizon_h, timeout_s=50.0),
                "betclic": lambda: collect_betclic(horizon_h=horizon_h, timeout_s=45.0),
                "unibet_psel": lambda: collect_unibet_psel(horizon_h=horizon_h, timeout_s=50.0),
                "winamax": lambda: collect_winamax(horizon_h=horizon_h, timeout_s=55.0),
                "netbet": lambda: collect_netbet(horizon_h=horizon_h, timeout_s=35.0),
                "vbet": lambda: collect_betconstruct("vbet", horizon_h=horizon_h, timeout_s=35.0),
                "olybet": lambda: collect_betconstruct("olybet", horizon_h=horizon_h, timeout_s=35.0),
            }

            results: dict[str, FetchResult] = {}
            with ThreadPoolExecutor(max_workers=11) as pool:
                futs = {pool.submit(fn): name for name, fn in jobs.items()}
                for fut in as_completed(futs):
                    name = futs[fut]
                    try:
                        res = fut.result()
                    except Exception as exc:
                        res = FetchResult(
                            source_name=name,
                            display_name=name,
                            role="sharp" if name in ("pinnacle", "matchbook", "smarkets", "polymarket") else "bookmaker",
                            ok=False,
                            error=type(exc).__name__,
                        )
                    results[name] = res
                    self.db.upsert_source_health(
                        {
                            "source_name": res.source_name,
                            "display_name": res.display_name,
                            "role": res.role,
                            "ok": res.ok,
                            "quotes_count": len(res.sharp_quotes) + len(res.book_quotes),
                            "matches_count": res.matches_count,
                            "latency_ms": res.latency_ms,
                            "last_ok_at": started.isoformat() if res.ok else None,
                            "last_error": res.error,
                            "age_median_s": res.age_median_s,
                            "updated_at": datetime.now(UTC).isoformat(),
                        }
                    )
                    self.bus.publish(
                        "source_done",
                        {
                            "source": res.source_name,
                            "ok": res.ok,
                            "quotes": len(res.sharp_quotes) + len(res.book_quotes),
                            "latency_ms": res.latency_ms,
                        },
                    )

            sharp_quotes: list[SharpQuote] = []
            book_quotes: list[BookQuote] = []
            for res in results.values():
                sharp_quotes.extend(res.sharp_quotes)
                book_quotes.extend(res.book_quotes)

            now = datetime.now(UTC)

            # 2. Construire la table des matchs ANJ (+ disambiguïsation horaire si collision) et index quote -> mkey
            book_matches: dict[str, dict[str, Any]] = {}
            quote_mkey: dict[int, str] = {}
            for bq in book_quotes:
                mkey = canonical_match_key(bq.sport, bq.home, bq.away, bq.kickoff, bq.league)
                existing = book_matches.get(mkey)
                if existing and abs((existing["kickoff"] - bq.kickoff).total_seconds()) > 90 * 60:
                    mkey = f"{mkey}@{bq.kickoff.strftime('%H%M')}"
                quote_mkey[id(bq)] = mkey
                m_entry = book_matches.get(mkey)
                if not m_entry:
                    book_matches[mkey] = {
                        "match_key": mkey,
                        "sport": bq.sport,
                        "league": bq.league,
                        "home": bq.home,
                        "away": bq.away,
                        "kickoff": bq.kickoff,
                        "quotes": [bq],
                    }
                else:
                    m_entry["quotes"].append(bq)
                    if not m_entry["league"] and bq.league:
                        m_entry["league"] = bq.league

            # Enregistrer l'historique glissant des cotes ANJ pour Anti-Steam & graphiques
            hist_rows: list[tuple[str, str, float, str]] = []
            now_iso = now.isoformat()
            for bq in book_quotes:
                mkey = quote_mkey[id(bq)]
                sel_k = f"{mkey}|{bq.market}|{bq.period}|{bq.line}|{bq.outcome}"
                hist_rows.append((sel_k, bq.bookmaker, bq.odds, now_iso))
            self.db.record_quotes_history(hist_rows)

            # Grouper sharp quotes par (source, match_id) pour matcher 1 fois par rencontre
            sharp_by_event: dict[tuple[str, str], list[SharpQuote]] = {}
            for sq in sharp_quotes:
                sharp_by_event.setdefault((sq.source, sq.match_id), []).append(sq)

            # Indexation rapide des matchs ANJ par sport
            bm_by_sport: dict[str, list[dict[str, Any]]] = {}
            for m_entry in book_matches.values():
                bm_by_sport.setdefault(m_entry["sport"], []).append(m_entry)

            # 3. Matcher chaque rencontre sharp à TOUTES les entrées ANJ correspondantes
            sharp_by_selection: dict[tuple[str, str, str, float | None, str], list[SharpQuote]] = {}
            matched_match_keys: set[str] = set()
            matched_pinnacle_ids: dict[str, tuple[str, str]] = {}  # mkey -> (raw_matchup_id, sport)

            for (src, _smid), ev_quotes in sharp_by_event.items():
                ref_sq = ev_quotes[0]
                cands = bm_by_sport.get(ref_sq.sport, [])
                if not cands:
                    continue
                min_side = 0.78 if src == "polymarket" else 0.72
                min_avg = 0.84 if src == "polymarket" else 0.80

                matched_cands: list[tuple[dict[str, Any], bool]] = []
                for bm in cands:
                    res_m = match_pair_score(
                        bm["home"],
                        bm["away"],
                        bm["kickoff"],
                        ref_sq.home,
                        ref_sq.away,
                        ref_sq.kickoff,
                        sport=ref_sq.sport,
                        min_side=min_side,
                        min_avg=min_avg,
                        league_a=bm["league"],
                        league_b=ref_sq.league,
                    )
                    if res_m:
                        matched_cands.append((bm, res_m[1]))

                for bm, is_inv in matched_cands:
                    mkey = bm["match_key"]
                    matched_match_keys.add(mkey)
                    if src == "pinnacle" and ref_sq.raw_matchup_id:
                        matched_pinnacle_ids[mkey] = (ref_sq.raw_matchup_id, ref_sq.sport)

                    for sq in ev_quotes:
                        if is_inv:
                            mk_s, oc, ln = _flip_outcome(sq.market, sq.outcome, sq.line)
                            upd_sq = sq.model_copy(update={"market": mk_s, "outcome": oc, "line": ln})
                        else:
                            mk_s, oc, ln = sq.market, sq.outcome, sq.line
                            upd_sq = sq
                        sel_k = (mkey, mk_s, sq.period, ln, oc)
                        sharp_by_selection.setdefault(sel_k, []).append(upd_sq)

            # 4. Stage-2 Sniper Pinnacle sur les matchs avec écart brut candidat >= 2.0 %
            pinnacle_res = results.get("pinnacle")
            sniper_targets: dict[str, str] = {}  # mid -> sport
            if pinnacle_res and pinnacle_res.meta.get("matchups_cache"):
                for bq in book_quotes:
                    mkey = quote_mkey[id(bq)]
                    if mkey not in matched_pinnacle_ids:
                        continue
                    sel_k = (mkey, bq.market, bq.period, bq.line, bq.outcome)
                    pin_sq = next((s for s in sharp_by_selection.get(sel_k, []) if s.source == "pinnacle"), None)
                    if pin_sq and (bq.odds * pin_sq.fair_prob - 1.0) >= 0.020:
                        raw_mid, sp = matched_pinnacle_ids[mkey]
                        sniper_targets[raw_mid] = sp

            sniper_refreshed_count = 0
            if sniper_targets and pinnacle_res:
                refreshed_map = fetch_single_matchup_fresh(
                    list(sniper_targets.items()),
                    pinnacle_res.meta["matchups_cache"],
                    pinnacle_res.meta["api_key"],
                    horizon_h=horizon_h,
                )
                sniper_refreshed_count = len(refreshed_map)
                if refreshed_map:
                    # Réinjecter les cotes Sniper Pinnacle fraîches à la place des bulk périmées
                    for mkey, (raw_mid, _sp) in matched_pinnacle_ids.items():
                        fresh_qs = refreshed_map.get(raw_mid)
                        if not fresh_qs:
                            continue
                        bm = book_matches[mkey]
                        ref_f = fresh_qs[0]
                        m_res = match_pair_score(
                            bm["home"],
                            bm["away"],
                            bm["kickoff"],
                            ref_f.home,
                            ref_f.away,
                            ref_f.kickoff,
                            sport=ref_f.sport,
                            league_a=bm["league"],
                            league_b=ref_f.league,
                        )
                        inv = m_res[1] if m_res else False
                        for sq in fresh_qs:
                            if inv:
                                mk_s, oc, ln = _flip_outcome(sq.market, sq.outcome, sq.line)
                                upd_sq = sq.model_copy(update={"market": mk_s, "outcome": oc, "line": ln})
                            else:
                                mk_s, oc, ln = sq.market, sq.outcome, sq.line
                                upd_sq = sq
                            sel_k = (mkey, mk_s, sq.period, ln, oc)
                            existing = [s for s in sharp_by_selection.get(sel_k, []) if s.source != "pinnacle"]
                            existing.append(upd_sq)
                            sharp_by_selection[sel_k] = existing

            # 5. Précharger les séries récentes (15 min) pour l'Anti-Steam
            since_15m = (now - timedelta(minutes=16)).isoformat()
            all_sel_strings = list(
                {
                    f"{quote_mkey[id(bq)]}|{bq.market}|{bq.period}|{bq.line}|{bq.outcome}"
                    for bq in book_quotes
                }
            )
            recent_series = self.db.get_recent_quote_series(all_sel_strings, since_15m)

            # 6. Évaluer chaque cote ANJ comparée aux sharps
            settings = self.db.get_settings()
            bankroll = float(settings.get("bankroll") or DEFAULT_BANKROLL)
            kelly_frac = float(settings.get("kelly_fraction") or DEFAULT_KELLY_FRACTION)

            raw_opps: list[Opportunity] = []
            sharp_probs_for_middles: dict[str, dict[tuple[str, str, float | None, str], float]] = {}

            for sel_k, sharps in sharp_by_selection.items():
                mkey, mk, per, ln, oc = sel_k
                non_poly = [s for s in sharps if not s.corroboration_only]
                if non_poly:
                    # Pondération par fraîcheur (Exchange/Sniper poids 2.0, Cache poids 1.0, Stale poids 0.4)
                    w_sum, p_sum = 0.0, 0.0
                    for s in non_poly:
                        w = 2.0 if s.freshness in ("LIVE_EXCHANGE", "PINNACLE_SNIPER") else (1.0 if s.freshness == "PINNACLE_CACHE" else 0.4)
                        w_sum += w
                        p_sum += w * s.fair_prob
                    sharp_probs_for_middles.setdefault(mkey, {})[(mk, per, ln, oc)] = p_sum / w_sum

            for bq in book_quotes:
                mkey = quote_mkey[id(bq)]
                sel_k = (mkey, bq.market, bq.period, bq.line, bq.outcome)
                sharps = sharp_by_selection.get(sel_k)
                if not sharps:
                    continue

                non_poly = [s for s in sharps if not s.corroboration_only]
                poly_only = [s for s in sharps if s.corroboration_only]

                if non_poly:
                    # Choisir la référence prioritaire (Exchange live -> Pinnacle Sniper -> Pinnacle Cache -> Stale)
                    def _rank(s: SharpQuote) -> tuple[int, int]:
                        f_rank = 0 if s.freshness == "LIVE_EXCHANGE" else (1 if s.freshness == "PINNACLE_SNIPER" else (2 if s.freshness == "PINNACLE_CACHE" else 3))
                        return (f_rank, _SOURCE_PRIORITY.get(s.source, 9))

                    ordered_sharps = sorted(non_poly, key=_rank)
                    primary = ordered_sharps[0]
                    # Fair prob consensus pondéré sur les non-poly frais (ou primary si un seul frais)
                    fresh_sharps = [s for s in ordered_sharps if s.freshness in ("LIVE_EXCHANGE", "PINNACLE_SNIPER")]
                    pool_s = fresh_sharps if fresh_sharps else ordered_sharps
                    fair_prob = sum(s.fair_prob for s in pool_s) / len(pool_s)
                    freshness_tier = primary.freshness
                    sharp_age_s = primary.age_s
                    primary_src = primary.source
                elif poly_only:
                    primary = poly_only[0]
                    fair_prob = primary.fair_prob
                    freshness_tier = "POLYMARKET_ONLY"
                    sharp_age_s = primary.age_s
                    primary_src = "polymarket"
                else:
                    continue

                raw_edge = bq.odds * fair_prob - 1.0
                if raw_edge < 0.020:
                    continue

                # Compter sources sharp concordantes (edge >= 2.0 % chacune)
                concordant_non_poly = [s for s in non_poly if (bq.odds * s.fair_prob - 1.0) >= 0.020]
                concordant_all = [s for s in sharps if (bq.odds * s.fair_prob - 1.0) >= 0.020]
                if not concordant_all:
                    concordant_all = [primary]

                # Garde Anti-Steam
                sel_str = f"{mkey}|{bq.market}|{bq.period}|{bq.line}|{bq.outcome}"
                self_series = recent_series.get((sel_str, bq.bookmaker), [])
                other_series = {
                    bk: ser
                    for (sk, bk), ser in recent_series.items()
                    if sk == sel_str and bk != bq.bookmaker
                }
                steam_warn, steam_reason = check_anti_steam(bq.odds, self_series, other_series, now)

                eff = effective_edge(raw_edge)
                mult = sharp_multiplier(len(concordant_non_poly), len(concordant_all))
                stake_pct = kelly_stake_pct(bq.odds, eff, fraction=kelly_frac, multiplier=mult)
                m_odds = min_playable_odds(fair_prob)
                hours_ko = (bq.kickoff - now).total_seconds() / 3600.0

                verdict, conf, reasons = classify_verdict_and_confidence(
                    bookmaker=bq.bookmaker,
                    book_odds=bq.odds,
                    raw_edge=raw_edge,
                    eff_edge=eff,
                    stake_pct=stake_pct,
                    freshness=freshness_tier,
                    sharp_age_s=sharp_age_s,
                    non_poly_count=len(concordant_non_poly),
                    total_sources=len(concordant_all),
                    steam_warning=steam_warn,
                    hours_to_kickoff=hours_ko,
                    max_horizon_h=horizon_h,
                )

                opp_id = hashlib.sha1(f"{bq.bookmaker}|{sel_str}".encode()).hexdigest()[:14]
                details = [
                    SharpDetail(
                        source=s.source,
                        fair_prob=s.fair_prob,
                        fair_odds=s.fair_odds,
                        age_s=s.age_s,
                        freshness=s.freshness,
                        liquidity=s.liquidity,
                        is_sniper=s.is_sniper,
                    )
                    for s in sharps
                ]

                raw_opps.append(
                    Opportunity(
                        id=opp_id,
                        match_key=mkey,
                        sport=bq.sport,
                        league=bq.league,
                        home=bq.home,
                        away=bq.away,
                        kickoff=bq.kickoff,
                        market=bq.market,
                        period=bq.period,
                        line=bq.line,
                        outcome=bq.outcome,
                        bookmaker=bq.bookmaker,
                        bookmaker_label=bq.bookmaker_label,
                        book_odds=round(bq.odds, 3),
                        fair_prob=round(fair_prob, 5),
                        fair_odds=round(1.0 / fair_prob, 4),
                        raw_edge=round(raw_edge, 4),
                        eff_edge=round(eff, 4),
                        min_odds=m_odds,
                        verdict=verdict,
                        confidence=conf,
                        kelly_stake_pct=stake_pct,
                        kelly_stake_eur=stake_eur_ceil(stake_pct, bankroll),
                        sharp_sources=[s.source for s in concordant_all],
                        sharp_details=details,
                        primary_sharp=primary_src,
                        sharp_age_s=sharp_age_s,
                        freshness_tier=freshness_tier,
                        steam_warning=steam_warn,
                        steam_reason=steam_reason,
                        reasons=reasons,
                        url=bq.url,
                        secondary_url=bq.secondary_url,
                        ep_included=bq.ep_included,
                        detected_at=now,
                    )
                )

            capped_opps = cap_match_stakes(raw_opps, bankroll=bankroll)

            # 7. Surebets & Milieux +EV 100 % ANJ
            surebets = find_anj_surebets(book_quotes)
            middles = find_anj_middles(book_quotes, sharp_probs_for_middles)

            # 8. Index comparateur de marché pour la vue Comparateur
            matches_idx: dict[str, dict[str, Any]] = {}
            for mkey, bm in book_matches.items():
                books_present = sorted({q.bookmaker for q in bm["quotes"]})
                # Garder les matchs présents chez au moins 2 books ou ayant au moins 1 sharp
                if len(books_present) < 2 and mkey not in matched_match_keys:
                    continue
                markets_matrix: dict[str, dict[str, Any]] = {}
                for q in bm["quotes"]:
                    mk_key = f"{q.market}|{q.period}|{q.line if q.line is not None else ''}"
                    m_slot = markets_matrix.setdefault(
                        mk_key,
                        {
                            "market": q.market,
                            "period": q.period,
                            "line": q.line,
                            "outcomes": {},
                            "fair": {},
                        },
                    )
                    m_slot["outcomes"].setdefault(q.outcome, {})[q.bookmaker] = {
                        "odds": round(q.odds, 3),
                        "url": q.url,
                    }
                    sel_k = (mkey, q.market, q.period, q.line, q.outcome)
                    if sel_k in sharp_by_selection and q.outcome not in m_slot["fair"]:
                        s_list = [s for s in sharp_by_selection[sel_k] if not s.corroboration_only] or sharp_by_selection[sel_k]
                        fp = sum(s.fair_prob for s in s_list) / len(s_list)
                        m_slot["fair"][q.outcome] = {
                            "fair_prob": round(fp, 5),
                            "fair_odds": round(1.0 / fp, 3),
                            "sources": [s.source for s in s_list],
                        }
                matches_idx[mkey] = {
                    "match_key": mkey,
                    "sport": bm["sport"],
                    "league": bm["league"],
                    "home": bm["home"],
                    "away": bm["away"],
                    "kickoff": bm["kickoff"].isoformat(),
                    "books_count": len(books_present),
                    "books": books_present,
                    "has_sharp": mkey in matched_match_keys,
                    "markets": list(markets_matrix.values()),
                }

            # 9. Mettre à jour le Paper Ledger + Auto-règlement périodique (toutes les 15 min)
            self.ledger.record_cycle_opportunities(capped_opps, book_quotes, sharp_by_selection, now)
            if self._last_settle_at is None or (now - self._last_settle_at).total_seconds() >= 900:
                try:
                    self.ledger.auto_settle_pending()
                except Exception:
                    pass
                self._last_settle_at = now

            # 10. Dispatch alertes Sniper
            try:
                self.alerts.dispatch_opportunities(capped_opps)
            except Exception:
                pass

            # 11. Sauvegarder snapshot SQLite & état en mémoire
            dur = round(time.monotonic() - t0, 2)
            finished = datetime.now(UTC)
            jouer_n = sum(1 for o in capped_opps if o.verdict == "JOUER")
            surv_n = sum(1 for o in capped_opps if o.verdict == "SURVEILLER")
            piege_n = sum(1 for o in capped_opps if o.verdict == "PIEGE")

            with self.db.connect() as conn:
                conn.execute("DELETE FROM current_opportunities")
                conn.executemany(
                    "INSERT INTO current_opportunities(id, payload_json, updated_at) VALUES (?, ?, ?)",
                    [(o.id, o.model_dump_json(), finished.isoformat()) for o in capped_opps],
                )
                conn.execute(
                    """
                    UPDATE cycles
                    SET finished_at = ?, duration_s = ?, sharp_quotes = ?, book_quotes = ?,
                        matched_matches = ?, opportunities_count = ?, sniper_refreshed = ?, status = 'ok'
                    WHERE id = ?
                    """,
                    (
                        finished.isoformat(),
                        dur,
                        len(sharp_quotes),
                        len(book_quotes),
                        len(matched_match_keys),
                        len(capped_opps),
                        sniper_refreshed_count,
                        cycle_id,
                    ),
                )

            with self._state_lock:
                self.opportunities = capped_opps
                self.surebets = surebets
                self.middles = middles
                self.book_quotes = book_quotes
                self.matches_index = matches_idx
                self.summary = ScanSummary(
                    cycle_id=cycle_id,
                    running=False,
                    started_at=started,
                    finished_at=finished,
                    duration_s=dur,
                    sharp_quotes=len(sharp_quotes),
                    book_quotes=len(book_quotes),
                    matched_matches=len(matched_match_keys),
                    opportunities_jouer=jouer_n,
                    opportunities_surveiller=surv_n,
                    opportunities_piege=piege_n,
                    surebets_count=len(surebets),
                    middles_count=len(middles),
                    sniper_refreshed=sniper_refreshed_count,
                )

            self.bus.publish("scan_completed", self.summary.model_dump(mode="json"))
            for o in capped_opps:
                if o.verdict == "JOUER":
                    self.bus.publish("new_sniper", o.model_dump(mode="json"))

            return self.summary
        finally:
            self._running = False
            self._scan_lock.release()

    def get_freebets(
        self,
        bookmaker: str,
        amount: float = 50.0,
        mode: str = "snr",
        min_odds: float = 2.0,
        max_odds: float = 12.0,
    ) -> list[FreebetConv]:
        with self._state_lock:
            quotes = list(self.book_quotes)
        return find_freebet_conversions(
            quotes=quotes,
            target_bookmaker=bookmaker,
            freebet_amount=amount,
            mode=mode,
            min_odds=min_odds,
            max_odds=max_odds,
        )

    def get_match_history(self, match_key: str) -> dict[str, Any]:
        with self._state_lock:
            match_data = self.matches_index.get(match_key)
        since = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        series_out: list[dict[str, Any]] = []
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT selection_key, bookmaker, odds, ts FROM quote_history "
                "WHERE selection_key LIKE ? AND ts >= ? ORDER BY ts ASC LIMIT 1000",
                (f"{match_key}|%", since),
            ).fetchall()
            for r in rows:
                series_out.append(dict(r))
        return {"match": match_data, "history": series_out}
