from fastapi.testclient import TestClient
from valedge.api.app import create_app


def test_api_endpoints_crud_and_health(tmp_path):
    app = create_app(db_path=tmp_path / "api.db", start_background_scanner=False)
    with TestClient(app) as client:
        r_h = client.get("/health")
        assert r_h.status_code == 200
        assert r_h.json()["status"] == "ok"

        r_st = client.get("/api/status")
        assert r_st.status_code == 200
        assert "summary" in r_st.json()

        r_meta = client.get("/api/meta")
        assert r_meta.status_code == 200
        assert "unibet_psel" in r_meta.json()["anj_bookmakers"]

        r_opp = client.get("/api/opportunities")
        assert r_opp.status_code == 200
        assert r_opp.json() == {"items": [], "total": 0}

        r_fb = client.get("/api/freebets?bookmaker=winamax&amount=50&mode=snr")
        assert r_fb.status_code == 200

        # Settings update
        r_set = client.put(
            "/api/settings",
            json={
                "bankroll": 2500.0,
                "kelly_fraction": 0.25,
                "min_edge_alert": 0.04,
                "discord_webhook_url": "",
                "telegram_bot_token": "",
                "telegram_chat_id": "",
                "pushover_user": "",
                "pushover_token": "",
                "alerts_enabled": False,
            },
        )
        assert r_set.status_code == 200
        assert r_set.json()["bankroll"] == 2500.0

        # User bets CRUD
        r_create = client.post(
            "/api/user-bets",
            json={
                "sport": "football",
                "match_label": "Arsenal vs Chelsea",
                "bookmaker": "PMU",
                "selection": "Arsenal",
                "odds": 2.25,
                "stake_eur": 20.0,
                "fair_prob": 0.48,
                "notes": "Test",
            },
        )
        assert r_create.status_code == 200
        bet_id = r_create.json()["id"]

        r_upd = client.patch(f"/api/user-bets/{bet_id}", json={"status": "won"})
        assert r_upd.status_code == 200
        assert r_upd.json()["profit_eur"] == 25.0

        r_list = client.get("/api/user-bets")
        assert r_list.status_code == 200
        assert r_list.json()["kpis"]["profit_eur"] == 25.0

        r_del = client.delete(f"/api/user-bets/{bet_id}")
        assert r_del.status_code == 200
