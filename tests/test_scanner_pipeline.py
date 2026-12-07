from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from valedge.db import Database
from valedge.engine.exporter import build_ingest_payload
from valedge.engine.scanner import ScannerEngine
from valedge.models import BookQuote, SharpQuote
from valedge.sources.base import FetchResult


def test_scanner_pipeline_end_to_end(tmp_path):
    db = Database(tmp_path / "test.db")
    scanner = ScannerEngine(db)
    now = datetime.now(UTC)
    ko = now + timedelta(hours=4)

    pin_bulk = SharpQuote(
        source="pinnacle",
        sport="football",
        league="Ligue 1",
        match_id="999",
        home="PSG",
        away="Lyon",
        kickoff=ko,
        market="RESULTAT_1N2",
        period="MATCH",
        line=None,
        outcome="DOM",
        raw_odds=1.80,
        fair_prob=0.52,
        fair_odds=1.923,
        age_s=450,
        freshness="STALE",
        collected_at=now,
        raw_matchup_id="999",
    )
    pin_sniper = pin_bulk.model_copy(update={"age_s": 8, "freshness": "PINNACLE_SNIPER", "is_sniper": True, "fair_prob": 0.53})

    pmu_q = BookQuote(
        bookmaker="pmu",
        bookmaker_label="PMU",
        sport="football",
        league="Ligue 1",
        match_id="pmu|123",
        home="Paris SG",
        away="Olympique Lyonnais",
        kickoff=ko,
        market="RESULTAT_1N2",
        period="MATCH",
        line=None,
        outcome="DOM",
        odds=2.10,
        collected_at=now,
        url="https://www.pmu.fr/sport/event/123",
    )
    # Note: Paris SG vs PSG might not match directly without alias; let's use exact clear team name "Arsenal" / "Chelsea"
    pin_bulk = pin_bulk.model_copy(update={"home": "Arsenal", "away": "Chelsea"})
    pin_sniper = pin_sniper.model_copy(update={"home": "Arsenal", "away": "Chelsea"})
    pmu_q = pmu_q.model_copy(update={"home": "Arsenal FC", "away": "Chelsea FC"})
    wina_q = pmu_q.model_copy(
        update={
            "bookmaker": "winamax",
            "bookmaker_label": "Winamax",
            "match_id": "winamax|456",
            "odds": 2.08,
            "outcome": "EXT",
            "url": "https://www.winamax.fr/paris-sportifs/match/456",
        }
    )

    with (
        patch(
            "valedge.engine.scanner.collect_pinnacle",
            return_value=FetchResult(
                source_name="pinnacle",
                display_name="Pinnacle",
                role="sharp",
                ok=True,
                sharp_quotes=[pin_bulk],
                matches_count=1,
                meta={"api_key": "k", "matchups_cache": {"999": {"id": 999}}},
            ),
        ),
        patch(
            "valedge.engine.scanner.fetch_single_matchup_fresh",
            return_value={"999": [pin_sniper]},
        ),
        patch("valedge.engine.scanner.collect_matchbook", return_value=FetchResult("matchbook", "Matchbook", "sharp", True)),
        patch("valedge.engine.scanner.collect_smarkets", return_value=FetchResult("smarkets", "Smarkets", "sharp", True)),
        patch("valedge.engine.scanner.collect_polymarket", return_value=FetchResult("polymarket", "Polymarket", "sharp", True)),
        patch("valedge.engine.scanner.collect_pmu", return_value=FetchResult("pmu", "PMU", "bookmaker", True, book_quotes=[pmu_q], matches_count=1)),
        patch("valedge.engine.scanner.collect_betclic", return_value=FetchResult("betclic", "Betclic", "bookmaker", True)),
        patch("valedge.engine.scanner.collect_unibet_psel", return_value=FetchResult("unibet_psel", "Unibet / Parions Sport", "bookmaker", True)),
        patch("valedge.engine.scanner.collect_winamax", return_value=FetchResult("winamax", "Winamax", "bookmaker", True, book_quotes=[wina_q], matches_count=1)),
        patch("valedge.engine.scanner.collect_netbet", return_value=FetchResult("netbet", "NetBet", "bookmaker", True)),
        patch("valedge.engine.scanner.collect_betconstruct", return_value=FetchResult("vbet", "Vbet", "bookmaker", True)),
    ):
        summary = scanner.run_cycle()

    assert summary.sniper_refreshed == 1
    assert summary.opportunities_jouer == 1
    opp = scanner.opportunities[0]
    assert opp.verdict == "JOUER"
    assert opp.freshness_tier == "PINNACLE_SNIPER"
    assert opp.sharp_age_s == 8
    assert round(opp.raw_edge, 4) == round(2.10 * 0.53 - 1.0, 4)

    # Ledger doit contenir ce pari
    ledger = scanner.ledger.get_paper_ledger_summary()
    assert ledger["kpis"]["total"] == 1
    assert ledger["bets"][0]["verdict"] == "JOUER"

    # Exporter pour Cloudflare D1
    exported = build_ingest_payload(scanner, db)
    assert exported["summary"]["opportunities_jouer"] == 1
    assert len(exported["opportunities"]) == 1
    assert len(exported["freebet_quotes"]) == 2
    assert len(exported["matches"]) == 1
    assert len(exported["quote_history_recent"]) == 2
