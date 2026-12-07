"""Calcul des Surebets, Milieux +EV et Convertisseur de Freebets strictement sur bookmakers ANJ."""
from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime

from valedge.math.matching import canonical_match_key
from valedge.models import BookQuote, FreebetConv, FreebetHedgeLeg, MiddleOpp, Surebet, SurebetLeg

_MARKET_OUTCOMES: dict[str, tuple[str, ...]] = {
    "RESULTAT_1N2": ("DOM", "NUL", "EXT"),
    "VAINQUEUR": ("DOM", "EXT"),
    "BOTH_TEAMS_TO_SCORE": ("YES", "NO"),
    "DRAW_NO_BET": ("DOM", "EXT"),
    "TOTAL": ("PLUS", "MOINS"),
    "TOTAL_DOM": ("PLUS", "MOINS"),
    "TOTAL_EXT": ("PLUS", "MOINS"),
    "JEUX_TOTAL": ("PLUS", "MOINS"),
    "SETS_TOTAL": ("PLUS", "MOINS"),
    "HANDICAP": ("DOM", "EXT"),
    "JEUX_HANDICAP": ("DOM", "EXT"),
    "SETS_HANDICAP": ("DOM", "EXT"),
}


def _short_id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:14]


def _group_book_quotes(quotes: list[BookQuote]) -> dict[tuple[str, str, str, float | None], dict[str, list[BookQuote]]]:
    """Regroupe les cotes par (match_key, market, period, line) -> {outcome: [quotes]}."""
    grouped: dict[tuple[str, str, str, float | None], dict[str, list[BookQuote]]] = {}
    for q in quotes:
        if q.market not in _MARKET_OUTCOMES:
            continue
        mkey = canonical_match_key(q.sport, q.home, q.away, q.kickoff)
        k = (mkey, q.market, q.period, q.line)
        grouped.setdefault(k, {}).setdefault(q.outcome, []).append(q)
    return grouped


def find_anj_surebets(quotes: list[BookQuote], min_roi_pct: float = 0.25, max_roi_pct: float = 18.0) -> list[Surebet]:
    """Détecte les surebets entre >= 2 bookmakers ANJ distincts (unibet_psel compté comme une source unique)."""
    now = datetime.now(UTC)
    grouped = _group_book_quotes(quotes)
    out: list[Surebet] = []

    for (mkey, market, period, line), outcomes_map in grouped.items():
        req_outcomes = _MARKET_OUTCOMES[market]
        if any(oc not in outcomes_map for oc in req_outcomes):
            continue
        best_legs: list[BookQuote] = []
        for oc in req_outcomes:
            best_q = max(outcomes_map[oc], key=lambda q: q.odds)
            best_legs.append(best_q)

        # Doit impliquer >= 2 bookmakers ANJ distincts (protège contre Unibet vs PSEL)
        distinct_books = {leg.bookmaker for leg in best_legs}
        if len(distinct_books) < 2:
            continue

        # Vérifie que les heures de coup d'envoi sont cohérentes (< 45 min d'écart)
        times = [leg.kickoff for leg in best_legs]
        if (max(times) - min(times)).total_seconds() > 45 * 60:
            continue

        inv_sum = sum(1.0 / leg.odds for leg in best_legs)
        if not (0.0 < inv_sum < 1.0):
            continue
        roi_pct = (1.0 / inv_sum - 1.0) * 100.0
        if roi_pct < min_roi_pct or roi_pct > max_roi_pct:
            continue

        legs_model = [
            SurebetLeg(
                outcome=leg.outcome,
                bookmaker=leg.bookmaker,
                bookmaker_label=leg.bookmaker_label,
                odds=round(leg.odds, 3),
                stake_pct=round(((1.0 / leg.odds) / inv_sum) * 100.0, 2),
                url=leg.url,
                secondary_url=leg.secondary_url,
            )
            for leg in best_legs
        ]
        ref = best_legs[0]
        out.append(
            Surebet(
                id=_short_id("arb", mkey, market, period, str(line)),
                match_key=mkey,
                sport=ref.sport,
                league=ref.league,
                home=ref.home,
                away=ref.away,
                kickoff=ref.kickoff,
                market=market,
                period=period,
                line=line,
                inv_sum=round(inv_sum, 5),
                roi_pct=round(roi_pct, 2),
                legs=legs_model,
                detected_at=now,
            )
        )

    out.sort(key=lambda s: -s.roi_pct)
    return out


def _poisson_cdf(k: int, lam: float) -> float:
    if lam <= 0.0:
        return 1.0 if k >= 0 else 0.0
    total = 0.0
    term = math.exp(-lam)
    for i in range(k + 1):
        if i > 0:
            term *= lam / i
        total += term
    return min(1.0, max(0.0, total))


def _fit_poisson_lambda(line: float, p_over: float) -> float | None:
    """Estime lambda de Poisson tel que P(X > line) = p_over pour totaux foot/hockey."""
    k = math.floor(line)
    if not (0.03 < p_over < 0.97) or k < 0:
        return None
    lo, hi = 0.05, 14.0
    target_cdf = 1.0 - p_over
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        if _poisson_cdf(k, mid) > target_cdf:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def find_anj_middles(
    quotes: list[BookQuote],
    sharp_probs_by_match: dict[str, dict[tuple[str, str, float | None, str], float]],
    min_ev_pct: float = 0.5,
) -> list[MiddleOpp]:
    """Repère les milieux +EV sur les totaux (Over L1 + Under L2 avec L1 < L2)."""
    now = datetime.now(UTC)
    by_match_totals: dict[tuple[str, str, str], list[BookQuote]] = {}
    for q in quotes:
        if q.market in ("TOTAL", "TOTAL_DOM", "TOTAL_EXT", "JEUX_TOTAL") and q.line is not None:
            mkey = canonical_match_key(q.sport, q.home, q.away, q.kickoff)
            by_match_totals.setdefault((mkey, q.market, q.period), []).append(q)

    out: list[MiddleOpp] = []
    for (mkey, market, period), qs in by_match_totals.items():
        overs = [q for q in qs if q.outcome == "PLUS" and q.line is not None]
        unders = [q for q in qs if q.outcome == "MOINS" and q.line is not None]
        if not overs or not unders:
            continue

        sharp_map = sharp_probs_by_match.get(mkey, {})
        # Meilleure cote par (ligne, issue)
        best_over_by_line: dict[float, BookQuote] = {}
        for q in overs:
            assert q.line is not None
            if q.line not in best_over_by_line or q.odds > best_over_by_line[q.line].odds:
                best_over_by_line[q.line] = q
        best_under_by_line: dict[float, BookQuote] = {}
        for q in unders:
            assert q.line is not None
            if q.line not in best_under_by_line or q.odds > best_under_by_line[q.line].odds:
                best_under_by_line[q.line] = q

        for l1, q_over in best_over_by_line.items():
            for l2, q_under in best_under_by_line.items():
                if l1 >= l2 or (l2 - l1) > 3.5 or q_over.bookmaker == q_under.bookmaker:
                    continue
                if abs((q_over.kickoff - q_under.kickoff).total_seconds()) > 45 * 60:
                    continue

                p1 = sharp_map.get((market, period, l1, "PLUS"))
                p2 = sharp_map.get((market, period, l2, "MOINS"))
                model = "Référence exacte"

                # Interpolation Poisson pour foot/hockey si une ligne manque
                if (p1 is None or p2 is None) and q_over.sport in ("football", "hockey") and market == "TOTAL":
                    known_lambdas: list[float] = []
                    for (mk, per, ln, oc), pr in sharp_map.items():
                        if mk == market and per == period and ln is not None and oc == "PLUS":
                            lam = _fit_poisson_lambda(ln, pr)
                            if lam is not None:
                                known_lambdas.append(lam)
                    if known_lambdas:
                        lam_est = sum(known_lambdas) / len(known_lambdas)
                        if p1 is None:
                            p1 = 1.0 - _poisson_cdf(math.floor(l1), lam_est)
                        if p2 is None:
                            # P(X < l2) ; si l2 est demi-entier 2.5 -> X <= 2 ; si entier 3.0 -> X <= 2 (simplifié < l2)
                            k2 = math.floor(l2) if (l2 % 1.0) != 0.0 else int(l2) - 1
                            p2 = _poisson_cdf(k2, lam_est)
                        model = "Poisson ajusté"

                if p1 is None or p2 is None:
                    continue
                p_middle = p1 + p2 - 1.0
                if p_middle <= 0.01:
                    continue

                # Mise répartie pour égaliser le risque hors milieu : s1 * o1 = s2 * o2 = S_ret, s1 + s2 = 1
                inv_sum = 1.0 / q_over.odds + 1.0 / q_under.odds
                if inv_sum <= 0:
                    continue
                s1 = (1.0 / q_over.odds) / inv_sum
                s2 = (1.0 / q_under.odds) / inv_sum
                ev = s1 * (p1 * q_over.odds - 1.0) + s2 * (p2 * q_under.odds - 1.0)
                ev_pct = ev * 100.0
                if ev_pct < min_ev_pct:
                    continue

                worst_loss_pct = (1.0 / inv_sum - 1.0) * 100.0
                middle_win_pct = (s1 * q_over.odds + s2 * q_under.odds - 1.0) * 100.0
                out.append(
                    MiddleOpp(
                        id=_short_id("mid", mkey, market, period, str(l1), str(l2)),
                        match_key=mkey,
                        sport=q_over.sport,
                        league=q_over.league,
                        home=q_over.home,
                        away=q_over.away,
                        kickoff=q_over.kickoff,
                        market=market,
                        period=period,
                        over_bookmaker=q_over.bookmaker,
                        over_bookmaker_label=q_over.bookmaker_label,
                        over_line=l1,
                        over_odds=round(q_over.odds, 3),
                        over_url=q_over.url,
                        under_bookmaker=q_under.bookmaker,
                        under_bookmaker_label=q_under.bookmaker_label,
                        under_line=l2,
                        under_odds=round(q_under.odds, 3),
                        under_url=q_under.url,
                        middle_prob=round(p_middle, 4),
                        ev_pct=round(ev_pct, 2),
                        worst_loss_pct=round(worst_loss_pct, 2),
                        middle_win_pct=round(middle_win_pct, 2),
                        estimated_model=model,
                        detected_at=now,
                    )
                )

    out.sort(key=lambda m: -m.ev_pct)
    return out[:60]


def find_freebet_conversions(
    quotes: list[BookQuote],
    target_bookmaker: str,
    freebet_amount: float = 50.0,
    mode: str = "snr",
    min_odds: float = 2.0,
    max_odds: float = 12.0,
    limit: int = 50,
) -> list[FreebetConv]:
    """Calcule les meilleures conversions de freebet ANJ (SNR, remboursé freebet, remboursé cash)."""
    grouped = _group_book_quotes(quotes)
    results: list[FreebetConv] = []

    retention_factor = 1.0 if mode == "refund_cash" else 0.72  # 72 % valeur estimée d'un freebet remboursé

    for (mkey, market, period, line), outcomes_map in grouped.items():
        req_outcomes = _MARKET_OUTCOMES[market]
        if any(oc not in outcomes_map for oc in req_outcomes):
            continue

        for target_oc in req_outcomes:
            target_candidates = [
                q
                for q in outcomes_map[target_oc]
                if q.bookmaker == target_bookmaker and min_odds <= q.odds <= max_odds
            ]
            if not target_candidates:
                continue
            target_q = max(target_candidates, key=lambda q: q.odds)

            # Trouver la meilleure couverture sur les autres issues chez un autre bookmaker ANJ
            other_outcomes = [oc for oc in req_outcomes if oc != target_oc]
            hedge_quotes: list[BookQuote] = []
            valid_hedge = True
            for hoc in other_outcomes:
                others = [
                    q
                    for q in outcomes_map[hoc]
                    if q.bookmaker != target_bookmaker
                    and abs((q.kickoff - target_q.kickoff).total_seconds()) <= 45 * 60
                ]
                if not others:
                    valid_hedge = False
                    break
                hedge_quotes.append(max(others, key=lambda q: q.odds))
            if not valid_hedge:
                continue

            sum_hedge_inv = sum(1.0 / hq.odds for hq in hedge_quotes)
            if sum_hedge_inv <= 0.0:
                continue

            o1 = target_q.odds
            if mode == "snr":
                # Freebet SNR : mise non rendue si gagnant (payout net = F * (o1 - 1)), 0 si perdant.
                # On choisit les mises de couverture h_j = TargetPayout / o_j = F*(o1-1) / ((1+?)? Non, égalisons les issues :
                # Si target gagne : F*(o1-1) - sum(h_j)
                # Si issue j gagne : h_j*o_j - sum(h_k) -> donc h_j*o_j = C => h_j = C / o_j et sum(h) = C * sum_hedge_inv.
                # En égalisant C = F*(o1-1) => Profit garanti = F*(o1-1) - F*(o1-1)*sum_hedge_inv = F*(o1-1)*(1 - sum_hedge_inv) !
                # Et taux de conversion = profit / F = (o1 - 1) * (1 - sum_hedge_inv).
                if sum_hedge_inv >= 1.0:
                    continue
                target_return = freebet_amount * (o1 - 1.0)
                total_hedge = target_return * sum_hedge_inv
                guaranteed_profit = target_return - total_hedge
                conv_rate = (guaranteed_profit / freebet_amount) * 100.0
                hedge_stakes = [target_return / hq.odds for hq in hedge_quotes]
            else:
                # Pari cash remboursé à hauteur R*F si perdant :
                # Si target gagne : F*(o1 - 1) - sum(h)
                # Si issue j gagne : R*F - F + h_j*o_j - sum(h) -> h_j*o_j = F*(o1 - R) => C = F*(o1 - R)
                # Profit = F*(o1 - 1) - F*(o1 - R)*sum_hedge_inv
                c_val = freebet_amount * max(0.0, o1 - retention_factor)
                total_hedge = c_val * sum_hedge_inv
                guaranteed_profit = freebet_amount * (o1 - 1.0) - total_hedge
                if guaranteed_profit <= 0.0:
                    continue
                conv_rate = (guaranteed_profit / freebet_amount) * 100.0
                hedge_stakes = [c_val / hq.odds for hq in hedge_quotes]

            if conv_rate < 20.0 or conv_rate > 125.0:
                continue

            legs = [
                FreebetHedgeLeg(
                    outcome=hq.outcome,
                    bookmaker=hq.bookmaker,
                    bookmaker_label=hq.bookmaker_label,
                    odds=round(hq.odds, 3),
                    stake_eur=round(st, 2),
                    url=hq.url,
                    secondary_url=hq.secondary_url,
                )
                for hq, st in zip(hedge_quotes, hedge_stakes)
            ]
            results.append(
                FreebetConv(
                    id=_short_id("fb", mode, mkey, market, period, str(line), target_bookmaker, target_oc),
                    match_key=mkey,
                    sport=target_q.sport,
                    league=target_q.league,
                    home=target_q.home,
                    away=target_q.away,
                    kickoff=target_q.kickoff,
                    market=market,
                    period=period,
                    line=line,
                    mode=mode,
                    target_bookmaker=target_q.bookmaker,
                    target_bookmaker_label=target_q.bookmaker_label,
                    target_outcome=target_oc,
                    target_odds=round(o1, 3),
                    target_url=target_q.url,
                    target_secondary_url=target_q.secondary_url,
                    freebet_amount=round(freebet_amount, 2),
                    conversion_rate_pct=round(conv_rate, 2),
                    guaranteed_profit_eur=round(guaranteed_profit, 2),
                    total_hedge_eur=round(total_hedge, 2),
                    hedge_legs=legs,
                )
            )

    results.sort(key=lambda r: -r.conversion_rate_pct)
    return results[:limit]
