import math

from valedge.math.devig import exchange_fair_prob, market_margin, power_devig, shin_devig


def test_power_devig_sums_to_one():
    probs = power_devig([1.90, 1.90])
    assert probs is not None
    assert math.isclose(sum(probs), 1.0, rel_tol=1e-6)
    assert math.isclose(probs[0], 0.5, rel_tol=1e-6)


def test_power_devig_3way_fav_longshot_bias():
    # Pour 1.40 / 4.50 / 8.00, power donne moins de probabilité au gros outsider que la normalisation linéaire
    odds = [1.40, 4.50, 8.00]
    p_power = power_devig(odds)
    assert p_power is not None
    assert math.isclose(sum(p_power), 1.0, rel_tol=1e-6)
    inv = [1.0 / o for o in odds]
    p_linear = [x / sum(inv) for x in inv]
    assert p_power[2] < p_linear[2]
    assert p_power[0] > p_linear[0]


def test_power_devig_incomplete_under_one():
    probs = power_devig([3.0, 4.0], complete=False)
    assert probs is not None
    assert math.isclose(probs[0], 1.0 / 3.0, rel_tol=1e-6)
    assert math.isclose(probs[1], 0.25, rel_tol=1e-6)


def test_shin_devig_valid():
    probs = shin_devig([1.55, 4.20, 6.50])
    assert probs is not None
    assert math.isclose(sum(probs), 1.0, rel_tol=1e-5)


def test_exchange_fair_prob_checks():
    res = exchange_fair_prob(2.04, 2.08, 120.0, 95.0)
    assert res is not None
    fp, spread, prudent = res
    assert 0.48 < fp < 0.49
    assert spread < 0.02
    assert not prudent

    # Rejette carnet croisé, trop large ou illiquide
    assert exchange_fair_prob(2.10, 2.05, 100.0, 100.0) is None
    assert exchange_fair_prob(1.50, 2.50, 100.0, 100.0) is None
    assert exchange_fair_prob(2.00, 2.04, 5.0, 100.0) is None
    assert market_margin([2.0, 2.0]) == 0.0
