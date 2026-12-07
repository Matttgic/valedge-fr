from datetime import UTC, datetime, timedelta

from valedge.math.arbitrage import find_anj_middles, find_anj_surebets, find_freebet_conversions
from valedge.models import BookQuote


def _q(bk: str, label: str, outcome: str, odds: float, market: str = "VAINQUEUR", line: float | None = None) -> BookQuote:
    ko = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
    return BookQuote(
        bookmaker=bk,
        bookmaker_label=label,
        sport="tennis",
        league="ATP",
        match_id=f"{bk}|1",
        home="Sinner",
        away="Alcaraz",
        kickoff=ko,
        market=market,
        period="MATCH",
        line=line,
        outcome=outcome,
        odds=odds,
        collected_at=ko - timedelta(hours=2),
        url="https://example.fr",
    )


def test_surebet_anj_dedup_unibet_psel():
    # Si seul unibet_psel est présent, pas de surebet entre Unibet et Parions Sport
    qs_same = [_q("unibet_psel", "Unibet / Parions Sport", "DOM", 2.15), _q("unibet_psel", "Unibet / Parions Sport", "EXT", 2.10)]
    assert find_anj_surebets(qs_same) == []

    # Mais PMU + Winamax = 2 bookmakers distincts ANJ -> Surebet détecté
    qs_arb = [_q("pmu", "PMU", "DOM", 2.12), _q("winamax", "Winamax", "EXT", 2.08)]
    arbs = find_anj_surebets(qs_arb)
    assert len(arbs) == 1
    assert arbs[0].roi_pct > 4.0


def test_freebet_snr_conversion():
    qs = [_q("winamax", "Winamax", "DOM", 5.00), _q("pmu", "PMU", "EXT", 1.28)]
    convs = find_freebet_conversions(qs, target_bookmaker="winamax", freebet_amount=100.0, mode="snr")
    assert len(convs) == 1
    # target return = 100 * 4 = 400. hedge = 400 / 1.28 = 312.5. profit = 87.5 -> 87.5 %
    assert convs[0].conversion_rate_pct == 87.5
    assert convs[0].guaranteed_profit_eur == 87.5
    assert convs[0].total_hedge_eur == 312.5


def test_anj_middle_detection():
    qs = [
        _q("pmu", "PMU", "PLUS", 2.05, market="TOTAL", line=2.5),
        _q("winamax", "Winamax", "MOINS", 2.05, market="TOTAL", line=3.5),
    ]
    sharp = {
        "tennis|2026-12-10|sinner|alcaraz": {
            ("TOTAL", "MATCH", 2.5, "PLUS"): 0.56,
            ("TOTAL", "MATCH", 3.5, "MOINS"): 0.56,
        }
    }
    mids = find_anj_middles(qs, sharp)
    assert len(mids) == 1
    assert round(mids[0].middle_prob, 2) == 0.12
    assert mids[0].ev_pct > 10.0
