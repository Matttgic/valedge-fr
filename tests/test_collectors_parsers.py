"""Tests unitaires sur la normalisation des nouveaux marchés/handicaps ANJ."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from valedge.sources.betclic import _offers_to_quotes
from valedge.sources.betconstruct import _parse_game_markets
from valedge.sources.pmu import _parse_offer
from valedge.sources.unibet_psel import _classify_market


def test_betclic_handicap_2way_and_period_parsing():
    now = datetime.now(UTC)
    match = {
        "id": 999,
        "sport": "football",
        "home": "Paris SG",
        "away": "Marseille",
        "kickoff": now + timedelta(hours=3),
        "league": "Ligue 1",
    }
    offers = [
        {
            "title": "Écart de buts",
            "selections": [
                {"name": "Paris SG gagne de 2 buts ou +", "odds": 2.15},
                {"name": "Marseille ne perd pas ou perd de 1 exactement", "odds": 1.72},
            ],
        },
        {
            "title": "1ère mi-temps - Nombre total de buts",
            "selections": [
                {"name": "Plus de 1,5", "odds": 2.45},
                {"name": "Moins de 1,5", "odds": 1.52},
            ],
        },
        {
            "title": "Nombre de buts de Paris SG",
            "selections": [
                {"name": "Plus de 1,5", "odds": 1.62},
                {"name": "Moins de 1,5", "odds": 2.20},
            ],
        },
    ]
    qs = _offers_to_quotes(match, offers, now)
    hcp = {q.outcome: q for q in qs if q.market == "HANDICAP"}
    assert hcp["DOM"].line == -1.5
    assert hcp["EXT"].line == -1.5  # convention domicile partagée

    mt1 = {q.outcome: q for q in qs if q.market == "TOTAL" and q.period == "MT1"}
    assert mt1["PLUS"].line == 1.5
    assert mt1["MOINS"].odds == 1.52

    td = {q.outcome: q for q in qs if q.market == "TOTAL_DOM"}
    assert td["PLUS"].line == 1.5


def test_pmu_jeux_handicap_and_team_totals_and_reject_3way():
    now = datetime.now(UTC)
    ko_iso = (now + timedelta(hours=4)).isoformat()
    ev_tennis = {"id": 10, "homeName": "Carlos Alcaraz", "awayName": "Jannik Sinner", "group": "ATP", "start": ko_iso}
    offer_tennis_hcp = {
        "criterion": {"label": "Handicap de jeux", "englishLabel": "Game Handicap"},
        "betOfferType": {"englishName": "Handicap"},
        "outcomes": [
            {"type": "OT_ONE", "odds": 1900, "line": -2500, "status": "OPEN"},
            {"type": "OT_TWO", "odds": 1850, "line": 2500, "status": "OPEN"},
        ],
    }
    qs_t = _parse_offer(offer_tennis_hcp, ev_tennis, "tennis", now)
    assert len(qs_t) == 2
    assert all(q.market == "JEUX_HANDICAP" and q.line == -2.5 for q in qs_t)

    ev_foot = {"id": 20, "homeName": "Lyon", "awayName": "Monaco", "group": "Ligue 1", "start": ko_iso}
    offer_3way_hcp = {
        "criterion": {"label": "Handicap 0:1", "englishLabel": "Handicap"},
        "betOfferType": {"englishName": "Handicap"},
        "outcomes": [
            {"type": "OT_ONE", "odds": 2800, "line": -1000},
            {"type": "OT_CROSS", "odds": 3500, "line": 1000},
            {"type": "OT_TWO", "odds": 2100, "line": 1000},
        ],
    }
    assert _parse_offer(offer_3way_hcp, ev_foot, "football", now) == []

    offer_team_tot = {
        "criterion": {"label": "Total de buts - Lyon", "englishLabel": "Total Goals by Lyon"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 2100, "line": 1500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1700, "line": 1500, "status": "OPEN"},
        ],
    }
    qs_tot = _parse_offer(offer_team_tot, ev_foot, "football", now)
    assert len(qs_tot) == 2 and qs_tot[0].market == "TOTAL_DOM" and qs_tot[0].line == 1.5


def test_unibet_periods_and_team_totals_and_betconstruct_filters():
    assert _classify_market("1ère Mi-temps - Plus / Moins 1,5", "TWO_WAY", "football", "PSG", "OM") == ("TOTAL", "MT1")
    assert _classify_market("Total de buts - PSG - Plus / Moins 1,5", "TWO_WAY", "football", "PSG", "OM") == (
        "TOTAL_DOM",
        "MATCH",
    )
    assert _classify_market("2ème Mi-temps - Plus / Moins 1,5", "TWO_WAY", "football", "PSG", "OM") is None

    now = datetime.now(UTC)
    game = {"id": 501, "team1_name": "Lakers", "team2_name": "Celtics", "start_ts": int((now + timedelta(hours=2)).timestamp())}
    mkts = [
        {
            "type": "AsianHandicap",
            "name": "Handicap points",
            "base": -3.5,
            "event": [
                {"type": "Home", "price": 1.91, "base": -3.5},
                {"type": "Away", "price": 1.91, "base": 3.5},
            ],
        },
        {
            "type": "Handicap",
            "name": "Handicap européen",
            "event": [{"type": "Home", "price": 2.5}, {"type": "Draw", "price": 3.4}, {"type": "Away", "price": 2.4}],
        },
    ]
    qs_bc = _parse_game_markets("vbet", "Vbet", "basket", "NBA", game, mkts, now)
    assert len(qs_bc) == 2
    assert all(q.market == "HANDICAP" and q.line == -3.5 for q in qs_bc)


def test_pmu_rejects_time_intervals_penalties_and_one_sided_totals():
    now = datetime.now(UTC)
    ko_iso = (now + timedelta(hours=3)).isoformat()
    ev_foot = {"id": 30, "homeName": "Villarreal", "awayName": "Sabah FK", "group": "Ligue des Champions", "start": ko_iso}

    offer_interval = {
        "criterion": {"label": "Nombre total de buts - 0:00-14:59", "englishLabel": "Total Goals - 0:00-14:59"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [{"type": "OT_OVER", "odds": 2050, "line": 500, "status": "OPEN"}],
    }
    assert _parse_offer(offer_interval, ev_foot, "football", now) == []

    offer_one_sided = {
        "criterion": {"label": "Total de buts", "englishLabel": "Total Goals"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [{"type": "OT_OVER", "odds": 1200, "line": 500, "status": "OPEN"}],
    }
    assert _parse_offer(offer_one_sided, ev_foot, "football", now) == []

    offer_penalties = {
        "criterion": {"label": "Nombre total de penalties marqués", "englishLabel": "Total Penalties Scored"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 3400, "line": 500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1160, "line": 500, "status": "OPEN"},
        ],
    }
    assert _parse_offer(offer_penalties, ev_foot, "football", now) == []


def test_matching_isolates_youth_and_women_leagues():
    from valedge.math.matching import canonical_match_key, match_pair_score

    ko_youth = datetime(2026, 12, 9, 13, 0, tzinfo=UTC)
    ko_senior = datetime(2026, 12, 9, 20, 0, tzinfo=UTC)
    k_youth = canonical_match_key("football", "Arsenal", "Real Madrid", ko_youth, "UEFA - Youth League U19")
    k_senior = canonical_match_key("football", "Arsenal", "Real Madrid", ko_senior, "UEFA - Champions League")
    assert k_youth != k_senior

    assert (
        match_pair_score(
            "Arsenal",
            "Real Madrid",
            ko_youth,
            "Arsenal",
            "Real Madrid",
            ko_youth,
            sport="football",
            league_a="UEFA - Youth League U19",
            league_b="UEFA - Champions League",
        )
        is None
    )


def test_exporter_enforces_d1_byte_budgets(tmp_path):
    from valedge.db import Database
    from valedge.engine.exporter import (
        _MAX_FREEBET_BYTES,
        _MAX_MATCHES_BYTES,
        _json_bytes,
        build_ingest_payload,
    )
    from valedge.engine.scanner import ScannerEngine
    from valedge.models import BookQuote

    db = Database(tmp_path / "test.db")
    scanner = ScannerEngine(db)
    now = datetime.now(UTC)

    # Remplir volontairement un très gros volume de matchs/marchés et de freebets
    huge_url = "https://www.winamax.fr/paris-sportifs/match/" + ("x" * 180)
    with scanner._state_lock:
        for i in range(110):
            mk = f"football|2026-12-09|team_a_{i}|team_b_{i}"
            markets = []
            for j in range(25):
                markets.append({
                    "market": "RESULTAT_1N2" if j == 0 else "TOTAL",
                    "period": "MATCH",
                    "line": None if j == 0 else float(j) + 0.5,
                    "outcomes": {
                        oc: {
                            bk: {"odds": 1.9 + j * 0.01, "url": huge_url}
                            for bk in ("pmu", "winamax", "betclic", "unibet_psel", "vbet", "olybet")
                        }
                        for oc in (("DOM", "NUL", "EXT") if j == 0 else ("PLUS", "MOINS"))
                    },
                    "fair": {"DOM": {"fair_prob": 0.4, "fair_odds": 2.5, "sources": ["pinnacle"]}} if j == 0 else {},
                })
            scanner.matches_index[mk] = {
                "match_key": mk,
                "sport": "football",
                "league": "League " + str(i),
                "home": f"TeamA{i}",
                "away": f"TeamB{i}",
                "kickoff": (now + timedelta(hours=3)).isoformat(),
                "books_count": 6,
                "books": ["pmu", "winamax", "betclic", "unibet_psel", "vbet", "olybet"],
                "has_sharp": True,
                "markets": markets,
            }

        for i in range(350):
            for bk in ("winamax", "pmu"):
                for oc in ("DOM", "NUL", "EXT"):
                    scanner.book_quotes.append(
                        BookQuote(
                            bookmaker=bk,
                            bookmaker_label=bk.upper(),
                            sport="football",
                            league="Ligue 1",
                            match_id=f"{bk}|{i}",
                            home=f"EquDom{i}",
                            away=f"EquExt{i}",
                            kickoff=now + timedelta(hours=2),
                            market="RESULTAT_1N2",
                            period="MATCH",
                            line=None,
                            outcome=oc,
                            odds=2.5,
                            collected_at=now,
                            url=huge_url,
                        )
                    )

    payload = build_ingest_payload(scanner, db)
    assert _json_bytes(payload["matches"]) <= _MAX_MATCHES_BYTES
    assert _json_bytes(payload["freebet_quotes"]) <= _MAX_FREEBET_BYTES
    assert len(payload["matches"]) > 0
    assert payload["matches"][0]["markets"][0]["market"] == "RESULTAT_1N2"


def test_pmu_rejects_period2_and_break_points_and_maps_period1():
    now = datetime.now(UTC)
    ko_iso = (now + timedelta(hours=3)).isoformat()
    ev_hockey = {"id": 40, "homeName": "Minnesota Wild", "awayName": "Edmonton Oilers", "group": "NHL", "start": ko_iso}

    offer_p2_tot = {
        "criterion": {"label": "Nombre total de buts - Période 2", "englishLabel": "Total Goals - Period 2"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 4750, "line": 3500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1050, "line": 3500, "status": "OPEN"},
        ],
    }
    assert _parse_offer(offer_p2_tot, ev_hockey, "hockey", now) == []

    offer_p2_hcp = {
        "criterion": {"label": "Handicap - Période 2", "englishLabel": "Handicap - Period 2"},
        "betOfferType": {"englishName": "Handicap"},
        "outcomes": [
            {"type": "OT_ONE", "odds": 1020, "line": 1500, "status": "OPEN"},
            {"type": "OT_TWO", "odds": 6250, "line": -1500, "status": "OPEN"},
        ],
    }
    assert _parse_offer(offer_p2_hcp, ev_hockey, "hockey", now) == []

    offer_p1_tot = {
        "criterion": {"label": "Nombre total de buts - Période 1", "englishLabel": "Total Goals - Period 1"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 1850, "line": 1500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1850, "line": 1500, "status": "OPEN"},
        ],
    }
    qs_p1 = _parse_offer(offer_p1_tot, ev_hockey, "hockey", now)
    assert len(qs_p1) == 2 and all(q.market == "TOTAL" and q.period == "P1" for q in qs_p1)

    ev_tennis = {"id": 41, "homeName": "Moise Kouame", "awayName": "Pierluigi Basile", "group": "ATP", "start": ko_iso}
    offer_bp = {
        "criterion": {"label": "Nombre total de balles de break - Manche 1", "englishLabel": "Total Break Points - Set 1"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 2120, "line": 3500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1490, "line": 3500, "status": "OPEN"},
        ],
    }
    assert _parse_offer(offer_bp, ev_tennis, "tennis", now) == []

    offer_set1 = {
        "criterion": {"label": "Total de jeux - Manche 1", "englishLabel": "Total Games - Set 1"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 1900, "line": 9500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1800, "line": 9500, "status": "OPEN"},
        ],
    }
    qs_s1 = _parse_offer(offer_set1, ev_tennis, "tennis", now)
    assert len(qs_s1) == 2 and all(q.market == "JEUX_TOTAL" and q.period == "SET1" for q in qs_s1)


def test_netbet_tennis_sets_and_games_totals():
    from valedge.sources.netbet import _parse_event_quotes

    now = datetime.now(UTC)
    horizon_dt = now + timedelta(hours=24)
    ev = {
        "id": 12551152,
        "_sport": "tennis",
        "competitionLabel": "Challenger",
        "start": (now + timedelta(hours=3)).isoformat(),
        "actors": [
            {"label": "Moise Kouame", "type": "home"},
            {"label": "Pierluigi Basile", "type": "away"},
        ],
        "markets": [
            {
                "selection_order_type": "over_under",
                "bets": [
                    {
                        "label": "Plus ou moins de 3.5 sets ?",
                        "selections": [
                            {"label": "Plus de 3.5", "odds": 1.48},
                            {"label": "Moins de 3.5", "odds": 2.02},
                        ],
                    }
                ],
            },
            {
                "selection_order_type": "over_under",
                "bets": [
                    {
                        "label": "Plus ou moins de 22.5 jeux ?",
                        "selections": [
                            {"label": "Plus de 22.5", "odds": 1.65},
                            {"label": "Moins de 22.5", "odds": 1.75},
                        ],
                    }
                ],
            },
        ],
    }
    qs = _parse_event_quotes(ev, now, horizon_dt)
    by_mk = {q.market: q for q in qs}
    assert "TOTAL" not in by_mk
    assert by_mk["SETS_TOTAL"].line == 3.5
    assert by_mk["JEUX_TOTAL"].line == 22.5


def test_pmu_nhl_ot_shootout_and_basket_qt1():
    now = datetime.now(UTC)
    ko_iso = (now + timedelta(hours=3)).isoformat()
    ev_nhl = {"id": 60, "homeName": "Canadiens", "awayName": "Golden Knights", "group": "NHL", "start": ko_iso}

    offer_nhl_tot = {
        "criterion": {
            "label": "Nombre total de buts - Prolongations et séance de tirs au but incluses",
            "englishLabel": "Total Goals - Including Overtime and Penalty Shootout",
        },
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 1920, "line": 5500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1880, "line": 5500, "status": "OPEN"},
        ],
    }
    qs_tot = _parse_offer(offer_nhl_tot, ev_nhl, "hockey", now)
    assert len(qs_tot) == 2 and all(q.market == "TOTAL" and q.period == "MATCH" and q.line == 5.5 for q in qs_tot)

    offer_nhl_ml = {
        "criterion": {
            "label": "Cotes du match - Prolongations et séance de tirs au but incluses",
            "englishLabel": "Moneyline - Including Overtime and penalty shootout",
        },
        "betOfferType": {"englishName": "Match"},
        "outcomes": [
            {"type": "OT_ONE", "odds": 2150, "status": "OPEN"},
            {"type": "OT_TWO", "odds": 1720, "status": "OPEN"},
        ],
    }
    qs_ml = _parse_offer(offer_nhl_ml, ev_nhl, "hockey", now)
    assert len(qs_ml) == 2 and all(q.market == "VAINQUEUR" and q.period == "MATCH" for q in qs_ml)

    offer_nhl_hcp = {
        "criterion": {
            "label": "Handicap - Prolongations et séance de tirs au but incluses",
            "englishLabel": "Puck Line - Including Overtime and Penalty Shootout",
        },
        "betOfferType": {"englishName": "Handicap"},
        "outcomes": [
            {"type": "OT_ONE", "odds": 1620, "line": 1500, "status": "OPEN"},
            {"type": "OT_TWO", "odds": 2300, "line": -1500, "status": "OPEN"},
        ],
    }
    qs_hcp = _parse_offer(offer_nhl_hcp, ev_nhl, "hockey", now)
    assert len(qs_hcp) == 2 and all(q.market == "HANDICAP" and q.period == "MATCH" and q.line == 1.5 for q in qs_hcp)

    offer_so_prop = {
        "criterion": {"label": "Vainqueur aux tirs au but", "englishLabel": "Penalty Shootout Winner"},
        "betOfferType": {"englishName": "Match"},
        "outcomes": [
            {"type": "OT_ONE", "odds": 1900, "status": "OPEN"},
            {"type": "OT_TWO", "odds": 1900, "status": "OPEN"},
        ],
    }
    assert _parse_offer(offer_so_prop, ev_nhl, "hockey", now) == []

    offer_penalties = {
        "criterion": {"label": "Nombre total de penalties marqués", "englishLabel": "Total Penalties Scored"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 3400, "line": 500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1160, "line": 500, "status": "OPEN"},
        ],
    }
    assert _parse_offer(offer_penalties, ev_nhl, "football", now) == []

    ev_basket = {"id": 61, "homeName": "Hawks", "awayName": "Celtics", "group": "NBA", "start": ko_iso}
    offer_q1 = {
        "criterion": {"label": "Total de points - Quart-temps 1", "englishLabel": "Total Points - Quarter 1"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 1910, "line": 56500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1890, "line": 56500, "status": "OPEN"},
        ],
    }
    qs_q1 = _parse_offer(offer_q1, ev_basket, "basket", now)
    assert len(qs_q1) == 2 and all(q.market == "TOTAL" and q.period == "QT1" and q.line == 56.5 for q in qs_q1)

    offer_q2 = {
        "criterion": {"label": "Total de points - Quart-temps 2", "englishLabel": "Total Points - Quarter 2"},
        "betOfferType": {"englishName": "Over/Under"},
        "outcomes": [
            {"type": "OT_OVER", "odds": 1910, "line": 56500, "status": "OPEN"},
            {"type": "OT_UNDER", "odds": 1890, "line": 56500, "status": "OPEN"},
        ],
    }
    assert _parse_offer(offer_q2, ev_basket, "basket", now) == []

    assert _classify_market("1er Quart-temps - Plus / Moins 52,5", "TWO_WAY", "basket", "Hawks", "Celtics") == (
        "TOTAL",
        "QT1",
    )
    qs_bc = _offers_to_quotes(
        {"id": 62, "sport": "basket", "home": "Hawks", "away": "Celtics", "kickoff": now + timedelta(hours=3), "league": "NBA"},
        [{"title": "1er QT - Nombre total de points", "selections": [{"name": "Plus de 54,5", "odds": 1.9}, {"name": "Moins de 54,5", "odds": 1.9}]}],
        now,
    )
    assert len(qs_bc) == 2 and all(q.market == "TOTAL" and q.period == "QT1" for q in qs_bc)


def test_pmu_batch_splitting_on_2000_offer_cap():
    import time

    from valedge.sources.pmu import _fetch_batches_with_split

    now = datetime.now(UTC)
    ko = now + timedelta(hours=3)
    ko_iso = ko.isoformat()

    def make_offer(eid: str, line_k: int) -> dict:
        return {
            "eventId": int(eid),
            "criterion": {"label": "Nombre total de buts", "englishLabel": "Total Goals"},
            "betOfferType": {"englishName": "Over/Under"},
            "outcomes": [
                {"type": "OT_OVER", "odds": 1900, "line": line_k, "status": "OPEN"},
                {"type": "OT_UNDER", "odds": 1900, "line": line_k, "status": "OPEN"},
            ],
        }

    class FakeResp:
        def __init__(self, doc: dict):
            self.status_code = 200
            self._doc = doc

        def json(self) -> dict:
            return self._doc

    class FakeClient:
        def __init__(self):
            self.calls: list[list[str]] = []

        def get(self, url: str, params=None):
            ids = url.rsplit("/", 1)[-1].replace(".json", "").split(",")
            self.calls.append(ids)
            # Batch de 4 saturé (>= 4 offres) -> tronqué aux 2 premiers matchs ; lots de 2 -> complets
            if len(ids) > 2:
                offs = [make_offer(ids[0], 1500), make_offer(ids[0], 2500), make_offer(ids[1], 1500), make_offer(ids[1], 2500)]
            else:
                offs = [make_offer(eid, 2500) for eid in ids]
            return FakeResp({
                "events": [
                    {
                        "id": int(eid),
                        "homeName": f"Home{eid}",
                        "awayName": f"Away{eid}",
                        "group": "Ligue 1",
                        "start": ko_iso,
                    }
                    for eid in ids
                ],
                "betOffers": offs,
            })

    ordered_events = [
        (
            str(eid),
            (
                "football",
                {"id": eid, "homeName": f"Home{eid}", "awayName": f"Away{eid}", "group": "Ligue 1", "start": ko_iso},
                ko,
            ),
        )
        for eid in (101, 102, 103, 104)
    ]
    client = FakeClient()
    quotes = []
    seen_keys: set[tuple] = set()
    seen_matches: set[str] = set()

    rate_limited = _fetch_batches_with_split(
        client,  # type: ignore[arg-type]
        ordered_events,
        time.monotonic() + 20.0,
        now,
        quotes,
        seen_keys,
        seen_matches,
        max_splits=8,
        plafond_offres=4,
    )
    assert not rate_limited
    assert seen_matches == {"pmu|101", "pmu|102", "pmu|103", "pmu|104"}
    assert client.calls[0] == ["101", "102", "103", "104"]
    assert sorted(client.calls[1:]) == [["101", "102"], ["103", "104"]]
