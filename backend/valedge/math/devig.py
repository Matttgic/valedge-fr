"""Méthodes de retrait de marge (devigging) : Power, Shin et carnet Back/Lay des bourses."""
from __future__ import annotations

import math


def market_margin(odds: list[float]) -> float | None:
    if len(odds) < 2 or any(o is None or not math.isfinite(o) or o <= 1.0 for o in odds):
        return None
    return sum(1.0 / o for o in odds) - 1.0


def power_devig(odds: list[float], complete: bool = True) -> list[float] | None:
    """Méthode Power : p_i = (1/o_i)^k avec k tel que sum(p_i) = 1.

    Corrige le biais favori/outsider (Clarke, Kovalchik & Ingram, 2017).
    Si `complete=False` et sum(1/o_i) < 1, retourne les probabilités implicites brutes sans
    renormalisation optimiste.
    """
    if len(odds) < 2 or any(o is None or not math.isfinite(o) or o <= 1.0 for o in odds):
        return None
    inv = [1.0 / o for o in odds]
    s_inv = sum(inv)
    if s_inv < 1.0:
        if not complete:
            return inv
        return [x / s_inv for x in inv]

    k = 1.0
    for _ in range(100):
        xk = [x ** k for x in inv]
        f = sum(xk) - 1.0
        fp = sum(v * math.log(x) for v, x in zip(xk, inv))
        if fp == 0.0:
            break
        step = f / fp
        k = min(max(k - step, 0.2), 5.0)
        if abs(step) < 1e-12:
            break
    probs = [x ** k for x in inv]
    total = sum(probs)
    if total <= 0.0:
        return None
    return [p / total for p in probs]


def shin_devig(odds: list[float]) -> list[float] | None:
    """Méthode de Shin (1991/1993) approximant la proportion z de parieurs informés."""
    if len(odds) < 2 or any(o is None or not math.isfinite(o) or o <= 1.0 for o in odds):
        return None
    inv = [1.0 / o for o in odds]
    s = sum(inv)
    if s <= 1.0:
        return [x / s for x in inv]

    # Recherche de z in [0, 0.5] par dichotomie pour sum(p_i(z)) = 1
    lo, hi = 0.0, 0.5

    def _probs(z: float) -> list[float]:
        out = []
        for x in inv:
            disc = z * z + 4.0 * (1.0 - z) * (x * x) / s
            p = (math.sqrt(max(0.0, disc)) - z) / (2.0 * (1.0 - z))
            out.append(max(1e-9, p))
        return out

    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if sum(_probs(mid)) > 1.0:
            lo = mid
        else:
            hi = mid
    probs = _probs(0.5 * (lo + hi))
    total = sum(probs)
    return [p / total for p in probs]


def exchange_fair_prob(
    back_odds: float | None,
    lay_odds: float | None,
    back_liq: float | None = None,
    lay_liq: float | None = None,
    max_spread: float = 0.06,
    min_liq: float = 15.0,
) -> tuple[float, float, bool] | None:
    """Calcule la probabilité juste au milieu du carnet Back/Lay d'une bourse (Matchbook/Smarkets).

    Retourne `(fair_prob, spread, is_prudent)` ou `None` si le carnet est croisé, trop large ou illiquide.
    """
    if back_odds is None or lay_odds is None:
        return None
    if not (math.isfinite(back_odds) and math.isfinite(lay_odds)):
        return None
    if back_odds <= 1.0 or lay_odds <= 1.0 or back_odds > lay_odds:
        return None
    if back_liq is not None and back_liq < min_liq:
        return None
    if lay_liq is not None and lay_liq < min_liq:
        return None

    p_back = 1.0 / back_odds
    p_lay = 1.0 / lay_odds
    spread = p_back - p_lay  # >= 0 puisque back_odds <= lay_odds
    if spread > max_spread:
        return None
    mid_prob = 0.5 * (p_back + p_lay)
    if not (0.01 <= mid_prob <= 0.99):
        return None
    is_prudent = spread > 0.035
    return round(mid_prob, 6), round(spread, 5), is_prudent
