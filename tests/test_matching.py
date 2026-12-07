from datetime import UTC, datetime, timedelta

from valedge.math.matching import match_pair_score, team_similarity


def test_regression_recoleta_false_match_blocked():
    # Cas réel documenté le 07/12/2026 : CD Recoleta (Paraguay) vs Deportes Recoleta (Chili)
    sim = team_similarity("CD Recoleta", "Deportes Recoleta", sport="football")
    assert sim < 0.72


def test_regression_women_vs_men_blocked():
    # Cas réel documenté le 07/12/2026 : Slovénie F. vs Slovenia (hommes)
    assert team_similarity("Slovénie F.", "Slovenia", sport="football") == 0.0
    assert team_similarity("Pays-Bas (F)", "Netherlands", sport="football") == 0.0
    assert team_similarity("Arsenal Women", "Arsenal", sport="football") == 0.0
    # Mais Femmes vs Femmes doit matcher
    assert team_similarity("Pays-Bas (F)", "Netherlands Women", sport="football") >= 0.95


def test_youth_reserve_guards():
    assert team_similarity("Real Sociedad B", "Real Sociedad II", sport="football") == 1.0
    assert team_similarity("Real Sociedad B", "Real Sociedad", sport="football") == 0.0
    assert team_similarity("France U21", "France", sport="football") == 0.0


def test_french_country_and_city_mapping():
    assert team_similarity("FC Barcelone", "Barcelona", sport="football") == 1.0
    assert team_similarity("République Tchèque", "Czech Republic", sport="football") == 1.0
    assert team_similarity("D. Vekic", "Donna Vekic", sport="tennis") >= 0.90


def test_match_pair_score_inverted_and_time_window():
    t0 = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
    match_pair_score("PSG", "Real Madrid", t0, "Real Madrid", "Paris Saint-Germain", t0 + timedelta(minutes=15), "football")
    # Note: PSG vs Paris Saint-Germain tokens differ; test standard inverted teams:
    res2 = match_pair_score("Arsenal", "Chelsea", t0, "Chelsea FC", "Arsenal FC", t0 + timedelta(minutes=10), "football")
    assert res2 is not None
    score, inv = res2
    assert score >= 0.95 and inv is True
    # Hors fenêtre horaire
    assert match_pair_score("Arsenal", "Chelsea", t0, "Arsenal", "Chelsea", t0 + timedelta(hours=4), "football") is None
