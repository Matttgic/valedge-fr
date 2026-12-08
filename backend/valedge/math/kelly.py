"""Calcul de l'avantage corrigé, Kelly fractionnel, plafonnement par match, Anti-Steam et verdicts."""
from __future__ import annotations

import math
from datetime import UTC, datetime

from valedge.config import (
    DEFAULT_BANKROLL,
    DEFAULT_KELLY_FRACTION,
    HORIZON_HOURS,
    MAX_ODDS_JOUER,
    MAX_ODDS_SURVEILLER,
    MAX_STAKE_PCT_MATCH,
    MAX_STAKE_PCT_TICKET,
    MIN_ODDS_JOUER,
    MIN_RAW_EDGE_BETCLIC_SOLO,
    MIN_RAW_EDGE_JOUER,
    MIN_RAW_EDGE_SURVEILLER,
    MIN_STAKE_PCT_JOUER,
    PINNACLE_FRESH_SNIPER_S,
    SHARP_MAX_AGE_SURVEILLER_S,
    STEAM_CROSS_BOOKS_MIN,
    STEAM_SELF_RISE_PCT,
)
from valedge.models import FreshnessTier, Opportunity, Verdict


def effective_edge(raw_edge: float) -> float:
    """Haircut empirique anti-bruit de sélection : 0.72 * raw_edge - 0.012."""
    if raw_edge <= 0.0:
        return 0.0
    return max(0.0, 0.72 * raw_edge - 0.012)


def sharp_multiplier(non_poly_count: int, total_sources: int) -> float:
    """Multiplicateur de confiance selon le nombre de références sharp concordantes."""
    if non_poly_count >= 3 or (non_poly_count >= 2 and total_sources >= 3):
        return 2.0
    if non_poly_count >= 2 or (non_poly_count == 1 and total_sources >= 2):
        return 1.5
    return 1.0


def kelly_stake_pct(
    book_odds: float,
    eff_edge: float,
    fraction: float = DEFAULT_KELLY_FRACTION,
    multiplier: float = 1.0,
    max_pct: float = MAX_STAKE_PCT_TICKET,
) -> float:
    """Calcule la mise Kelly en pourcentage de la bankroll (0.0 .. max_pct)."""
    if book_odds <= 1.0 or eff_edge <= 0.0 or fraction <= 0.0:
        return 0.0
    full_kelly = eff_edge / (book_odds - 1.0)
    stake = fraction * full_kelly * multiplier
    return round(min(max_pct, max(0.0, stake)), 5)


def stake_eur_ceil(stake_pct: float, bankroll: float) -> float:
    """Arrondit la mise conseillée à l'euro supérieur (ex. 11,82 € -> 12 €)."""
    raw = stake_pct * bankroll
    if raw <= 0.0:
        return 0.0
    return float(math.ceil(round(raw, 6)))


def min_playable_odds(fair_prob: float, edge_floor: float = 0.035) -> float:
    """Cote minimale conservant l'avantage de jeu, bornée à 1.25."""
    if fair_prob <= 0.0:
        return 999.0
    return max(MIN_ODDS_JOUER, math.ceil(((1.0 + edge_floor) / fair_prob) * 100.0) / 100.0)


def check_anti_steam(
    current_odds: float,
    book_series: list[tuple[str, float]],
    other_books_series: dict[str, list[tuple[str, float]]],
    now: datetime,
) -> tuple[bool, str | None]:
    """Détecte si la cote française vient de monter (marché partant contre la sélection).

    1. Hausse >= +1.5 % chez le même bookmaker sur les 10 dernières minutes.
    2. Hausse >= +1.0 % chez >= 2 autres bookmakers ANJ sur les 15 dernières minutes.
    """
    if book_series:
        # Compare au plus bas point dans la fenêtre récente (hors lecture actuelle)
        recent_vals: list[float] = []
        for ts_str, old_odds in book_series:
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=UTC)
            except ValueError:
                continue
            age = (now - ts).total_seconds()
            if 20 <= age <= 600:
                recent_vals.append(old_odds)
        if recent_vals:
            min_recent = min(recent_vals)
            if min_recent > 1.0 and (current_odds / min_recent - 1.0) >= STEAM_SELF_RISE_PCT:
                rise_pct = round((current_odds / min_recent - 1.0) * 100, 1)
                return True, f"Cote en hausse +{rise_pct}% (< 10 min) chez ce bookmaker"

    rising_others = 0
    for _bk, series in other_books_series.items():
        if len(series) < 2:
            continue
        vals_15m: list[float] = []
        for ts_str, o in series:
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=UTC)
            except ValueError:
                continue
            if 0 <= (now - ts).total_seconds() <= 900:
                vals_15m.append(o)
        if len(vals_15m) >= 2 and vals_15m[-1] > vals_15m[0] * 1.01:
            rising_others += 1

    if rising_others >= STEAM_CROSS_BOOKS_MIN:
        return True, f"Contre-steam : {rising_others} autres books ANJ montent (< 15 min)"

    return False, None


def classify_verdict_and_confidence(
    bookmaker: str,
    book_odds: float,
    raw_edge: float,
    eff_edge: float,
    stake_pct: float,
    freshness: FreshnessTier,
    sharp_age_s: int | None,
    non_poly_count: int,
    total_sources: int,
    steam_warning: bool,
    hours_to_kickoff: float,
    max_horizon_h: float = HORIZON_HOURS,
) -> tuple[Verdict, int, list[str]]:
    """Attribue le verdict (`JOUER`, `SURVEILLER`, `PIEGE`), un score 0–100 et les motifs explicables."""
    reasons: list[str] = []

    if steam_warning:
        reasons.append("Anti-Steam déclenché (cote en hausse)")
    if freshness == "POLYMARKET_ONLY":
        reasons.append("Polymarket seul (corroboration requise)")
    elif freshness == "STALE" or (sharp_age_s is not None and sharp_age_s > SHARP_MAX_AGE_SURVEILLER_S):
        reasons.append(f"Cache sharp ancien ({sharp_age_s or '?'}s)")
    elif freshness == "LIVE_EXCHANGE":
        reasons.append("Bourse temps réel (0s cache)")
    elif freshness == "PINNACLE_SNIPER":
        reasons.append(f"Pinnacle Sniper frais ({sharp_age_s}s)")
    else:
        reasons.append(f"Cache Pinnacle ({sharp_age_s or '?'}s)")

    if non_poly_count >= 2:
        reasons.append(f"Multi-sharps ({total_sources} sources)")

    # Détermination du verdict
    is_fresh_for_play = (
        freshness == "LIVE_EXCHANGE"
        or (freshness == "PINNACLE_SNIPER" and (sharp_age_s is None or sharp_age_s <= PINNACLE_FRESH_SNIPER_S))
        or (non_poly_count >= 2 and (sharp_age_s is None or sharp_age_s <= 180))
    )
    edge_req = MIN_RAW_EDGE_BETCLIC_SOLO if (bookmaker == "betclic" and non_poly_count <= 1) else MIN_RAW_EDGE_JOUER

    if steam_warning or (freshness == "STALE" and non_poly_count <= 1):
        verdict: Verdict = "PIEGE"
    elif (
        non_poly_count >= 1
        and is_fresh_for_play
        and raw_edge >= edge_req
        and MIN_ODDS_JOUER <= book_odds <= MAX_ODDS_JOUER
        and stake_pct >= MIN_STAKE_PCT_JOUER
        and 0.0 < hours_to_kickoff <= max_horizon_h
    ):
        verdict = "JOUER"
    elif (
        raw_edge >= MIN_RAW_EDGE_SURVEILLER
        and book_odds <= MAX_ODDS_SURVEILLER
        and non_poly_count >= 1
        and 0.0 < hours_to_kickoff <= max_horizon_h
    ):
        verdict = "SURVEILLER"
    else:
        verdict = "PIEGE"

    # Score de confiance quantitatif (0–100)
    score = 35.0
    if freshness == "LIVE_EXCHANGE":
        score += 24.0
    elif freshness == "PINNACLE_SNIPER" and sharp_age_s is not None:
        score += max(8.0, 25.0 - sharp_age_s * 0.18)
    elif freshness == "PINNACLE_CACHE":
        score += 6.0
    else:
        score -= 18.0

    score += min(22.0, raw_edge * 220.0)
    score += (non_poly_count - 1) * 10.0
    if total_sources > non_poly_count:
        score += 4.0  # bonus corroboration Polymarket
    if steam_warning:
        score -= 35.0
    if bookmaker == "betclic" and non_poly_count <= 1 and raw_edge < MIN_RAW_EDGE_BETCLIC_SOLO:
        score -= 10.0
    if hours_to_kickoff <= 6.0:
        score += 4.0

    confidence = int(max(5, min(99, round(score))))
    return verdict, confidence, reasons


def cap_match_stakes(
    opportunities: list[Opportunity],
    bankroll: float = DEFAULT_BANKROLL,
    max_match_pct: float = MAX_STAKE_PCT_MATCH,
) -> list[Opportunity]:
    """Plafonne la somme des mises Kelly à `max_match_pct` (5 %) par match pour les tickets JOUER."""
    ordered = sorted(
        opportunities,
        key=lambda o: (0 if o.verdict == "JOUER" else (1 if o.verdict == "SURVEILLER" else 2), -o.confidence, -o.raw_edge),
    )
    used_by_match: dict[str, float] = {}
    out: list[Opportunity] = []
    for opp in ordered:
        if opp.verdict != "JOUER":
            out.append(opp)
            continue
        already = used_by_match.get(opp.match_key, 0.0)
        rem = max(0.0, max_match_pct - already)
        capped_pct = round(min(opp.kelly_stake_pct, rem), 5)
        if capped_pct < MIN_STAKE_PCT_JOUER:
            opp = opp.model_copy(
                update={
                    "verdict": "SURVEILLER",
                    "kelly_stake_pct": capped_pct,
                    "kelly_stake_eur": stake_eur_ceil(capped_pct, bankroll),
                    "reasons": opp.reasons + ["Plafond 5 % match atteint"],
                }
            )
        else:
            used_by_match[opp.match_key] = already + capped_pct
            opp = opp.model_copy(
                update={
                    "kelly_stake_pct": capped_pct,
                    "kelly_stake_eur": stake_eur_ceil(capped_pct, bankroll),
                }
            )
        out.append(opp)
    return out
