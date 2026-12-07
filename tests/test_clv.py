from datetime import UTC, datetime, timedelta

from valedge.math.clv import compute_clv, is_closing_frozen


def test_compute_clv():
    # Cote jouée 2.20, clôture juste 0.50 (cote juste 2.00) -> +10 % CLV
    assert compute_clv(2.20, 0.50) == 0.10
    assert compute_clv(1.80, 0.50) == -0.10
    assert compute_clv(2.00, None) is None


def test_frozen_pinnacle_closing_excluded():
    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    # Clôture Pinnacle lue 5 min après au même prix exact -> figée !
    assert is_closing_frozen(t0, t0 + timedelta(minutes=5), 0.45, 0.45, "pinnacle") is True
    # Clôture Pinnacle lue 25 min après au même prix -> valide (>= 20 min)
    assert is_closing_frozen(t0, t0 + timedelta(minutes=25), 0.45, 0.45, "pinnacle") is False
    # Clôture Pinnacle lue 5 min après avec changement réel de prix (> 0.1 %) -> valide
    assert is_closing_frozen(t0, t0 + timedelta(minutes=5), 0.45, 0.46, "pinnacle") is False
    # Clôture Matchbook (bourse sans cache) -> jamais figée
    assert is_closing_frozen(t0, t0 + timedelta(minutes=5), 0.45, 0.45, "matchbook") is False
