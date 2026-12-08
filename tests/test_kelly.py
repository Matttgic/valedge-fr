from datetime import UTC, datetime, timedelta

from valedge.math.kelly import (
    cap_match_stakes,
    check_anti_steam,
    classify_verdict_and_confidence,
    effective_edge,
    kelly_stake_pct,
    min_playable_odds,
    stake_eur_ceil,
)
from valedge.models import Opportunity


def test_effective_edge_and_kelly():
    eff = effective_edge(0.05)  # 0.72*0.05 - 0.012 = 0.024
    assert round(eff, 4) == 0.024
    st = kelly_stake_pct(2.20, eff, fraction=0.125, multiplier=1.0)
    assert 0.002 < st < 0.005
    # Plafonné à 5 %
    st_big = kelly_stake_pct(1.50, 0.25, fraction=0.5, multiplier=2.0)
    assert st_big == 0.05
    assert min_playable_odds(0.5) == 2.07


def test_stake_eur_ceil():
    assert stake_eur_ceil(0.01182, 1000.0) == 12.0
    assert stake_eur_ceil(0.012, 1000.0) == 12.0
    assert stake_eur_ceil(0.0001, 1000.0) == 1.0
    assert stake_eur_ceil(0.0, 1000.0) == 0.0


def test_anti_steam_triggers_on_self_rise():
    now = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    series = [
        ((now - timedelta(minutes=5)).isoformat(), 2.10),
        ((now - timedelta(minutes=2)).isoformat(), 2.12),
    ]
    warn, reason = check_anti_steam(2.18, series, {}, now)  # +3.8 % vs 2.10
    assert warn is True
    assert reason is not None

    # Stable odds -> no warning
    warn_ok, _ = check_anti_steam(2.11, series, {}, now)
    assert warn_ok is False


def test_anti_steam_triggers_on_cross_books():
    now = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    others = {
        "pmu": [((now - timedelta(minutes=8)).isoformat(), 2.00), ((now - timedelta(minutes=1)).isoformat(), 2.05)],
        "winamax": [((now - timedelta(minutes=10)).isoformat(), 2.02), ((now - timedelta(minutes=1)).isoformat(), 2.06)],
    }
    warn, _ = check_anti_steam(2.10, [], others, now)
    assert warn is True


def test_verdict_classification_and_match_cap():
    verdict, conf, _ = classify_verdict_and_confidence(
        bookmaker="pmu",
        book_odds=2.40,
        raw_edge=0.06,
        eff_edge=effective_edge(0.06),
        stake_pct=0.008,
        freshness="LIVE_EXCHANGE",
        sharp_age_s=0,
        non_poly_count=1,
        total_sources=1,
        steam_warning=False,
        hours_to_kickoff=5.0,
    )
    assert verdict == "JOUER"
    assert conf >= 70

    # Horizon étendu à 72 h : 48 h et 70 h acceptés, 75 h rejeté
    v_48h, _, _ = classify_verdict_and_confidence(
        bookmaker="pmu",
        book_odds=2.40,
        raw_edge=0.06,
        eff_edge=effective_edge(0.06),
        stake_pct=0.01182,
        freshness="PINNACLE_SNIPER",
        sharp_age_s=15,
        non_poly_count=1,
        total_sources=1,
        steam_warning=False,
        hours_to_kickoff=48.0,
    )
    assert v_48h == "JOUER"

    v_70h_surv, _, _ = classify_verdict_and_confidence(
        bookmaker="pmu",
        book_odds=2.40,
        raw_edge=0.03,
        eff_edge=effective_edge(0.03),
        stake_pct=0.002,
        freshness="PINNACLE_CACHE",
        sharp_age_s=120,
        non_poly_count=1,
        total_sources=1,
        steam_warning=False,
        hours_to_kickoff=70.0,
    )
    assert v_70h_surv == "SURVEILLER"

    v_75h, _, _ = classify_verdict_and_confidence(
        bookmaker="pmu",
        book_odds=2.40,
        raw_edge=0.06,
        eff_edge=effective_edge(0.06),
        stake_pct=0.01,
        freshness="LIVE_EXCHANGE",
        sharp_age_s=0,
        non_poly_count=1,
        total_sources=1,
        steam_warning=False,
        hours_to_kickoff=75.0,
    )
    assert v_75h == "PIEGE"

    # Stale cache single source -> PIEGE
    v_stale, _, _ = classify_verdict_and_confidence(
        bookmaker="pmu",
        book_odds=2.40,
        raw_edge=0.06,
        eff_edge=effective_edge(0.06),
        stake_pct=0.008,
        freshness="STALE",
        sharp_age_s=650,
        non_poly_count=1,
        total_sources=1,
        steam_warning=False,
        hours_to_kickoff=5.0,
    )
    assert v_stale == "PIEGE"

    # Match cap 5 % + arrondi supérieur
    now = datetime.now(UTC)
    base = dict(
        match_key="football|2026-12-10|a|b",
        sport="football",
        league="L1",
        home="A",
        away="B",
        kickoff=now + timedelta(hours=3),
        market="RESULTAT_1N2",
        period="MATCH",
        line=None,
        outcome="DOM",
        book_odds=2.5,
        fair_prob=0.45,
        fair_odds=2.22,
        raw_edge=0.125,
        eff_edge=0.078,
        min_odds=2.3,
        verdict="JOUER",
        confidence=90,
        kelly_stake_pct=0.035,
        kelly_stake_eur=35.0,
        sharp_sources=["matchbook"],
        primary_sharp="matchbook",
        sharp_age_s=0,
        freshness_tier="LIVE_EXCHANGE",
        url="https://www.pmu.fr",
        detected_at=now,
    )
    o1 = Opportunity(id="1", bookmaker="pmu", bookmaker_label="PMU", **{k: v for k, v in base.items()})
    o2 = Opportunity(
        id="2",
        bookmaker="winamax",
        bookmaker_label="Winamax",
        **{**base, "confidence": 85, "kelly_stake_pct": 0.01182, "kelly_stake_eur": 12.0},
    )
    capped = cap_match_stakes([o1, o2], bankroll=1000.0, max_match_pct=0.05)
    jouer_sum = sum(o.kelly_stake_pct for o in capped if o.verdict == "JOUER")
    assert jouer_sum <= 0.05 + 1e-6
    assert capped[1].kelly_stake_eur == 12.0
