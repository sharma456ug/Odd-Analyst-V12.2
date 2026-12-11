import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("SNIPER_API_TOKEN", "test-token")
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "SNIPER_DB_PATH",
    str(Path(tempfile.gettempdir()) / "sniper-engine-v123-tests.sqlite3"),
)

from fastapi.testclient import TestClient
from app.main import app, db, init_db

init_db()
client = TestClient(app)
AUTH = {"Authorization": "Bearer test-token"}


def observation(event_id, odds, observed_at):
    return {
        "event_id": event_id,
        "competition": "Uganda Premier League",
        "kickoff_utc": "2026-12-12T15:00:00Z",
        "home_team": "Kampala FC",
        "away_team": "Entebbe FC",
        "market_key": "full_time_result",
        "market_name": "Full Time Result",
        "selection_key": "home",
        "selection_name": "Kampala FC",
        "decimal_odds": odds,
        "observed_at_utc": observed_at,
        "source_url": "https://bookmaker.example/event/1",
        "selection_status": "ACTIVE",
    }


def reset_market_data():
    with db() as conn:
        # Tests use the isolated SQLite test database. Clear only test snapshots;
        # never delete unrelated provider profiles from the shared test schema.
        conn.execute("DELETE FROM market_snapshots")
        conn.execute(
            "INSERT INTO bookmaker_profiles "
            "(provider_id, display_name, base_url, enabled) "
            "VALUES ('second_book', 'Second Book', 'https://second.example', 1) "
            "ON CONFLICT(provider_id) DO NOTHING"
        )


def test_market_ingest_requires_auth_and_persists_provider_snapshots():
    reset_market_data()
    payload = {
        "provider_id": "betpawa_ug",
        "observations": [observation("betpawa-event", 2.1, "2026-12-10T10:00:00Z")],
    }
    assert client.post("/api/v1/markets/observations", json=payload).status_code == 401
    response = client.post("/api/v1/markets/observations", headers=AUTH, json=payload)
    assert response.status_code == 201
    assert response.json()["new_rows"] == 1
    duplicate = client.post("/api/v1/markets/observations", headers=AUTH, json=payload)
    assert duplicate.status_code == 201
    assert duplicate.json()["new_rows"] == 0
    assert duplicate.json()["duplicates"] == 1


def test_comparison_uses_latest_quote_per_bookmaker_for_same_canonical_event():
    reset_market_data()
    a = client.post(
        "/api/v1/markets/observations",
        headers=AUTH,
        json={"provider_id": "betpawa_ug", "observations": [
            observation("bp-event", 2.10, "2026-12-10T10:00:00Z"),
            observation("bp-event", 2.20, "2026-12-10T10:05:00Z"),
        ]},
    )
    b = client.post(
        "/api/v1/markets/observations",
        headers=AUTH,
        json={"provider_id": "second_book", "observations": [
            observation("second-event", 2.35, "2026-12-10T10:04:00Z"),
        ]},
    )
    assert a.status_code == 201
    assert b.status_code == 201

    response = client.get("/api/v1/markets/compare", headers=AUTH)
    assert response.status_code == 200
    result = response.json()
    assert len(result["items"]) == 1
    group = result["items"][0]
    assert group["comparison"]["bookmaker_count"] == 2
    assert group["comparison"]["best_price"] == 2.35
    assert group["prices"]["betpawa_ug"]["decimal_odds"] == 2.20


def test_market_ingest_rejects_unregistered_provider_and_invalid_provenance():
    reset_market_data()
    unknown = client.post(
        "/api/v1/markets/observations",
        headers=AUTH,
        json={"provider_id": "unknown_book", "observations": [
            observation("unknown-event", 2.0, "2026-12-10T10:00:00Z")
        ]},
    )
    assert unknown.status_code == 422

    bad_source = observation("bad-source", 2.0, "2026-12-10T10:00:00Z")
    bad_source["source_url"] = "javascript:alert(1)"
    invalid = client.post(
        "/api/v1/markets/observations",
        headers=AUTH,
        json={"provider_id": "betpawa_ug", "observations": [bad_source]},
    )
    assert invalid.status_code == 422


def test_market_history_returns_chronological_quotes_for_one_provider():
    reset_market_data()
    response = client.post(
        "/api/v1/markets/observations",
        headers=AUTH,
        json={"provider_id": "betpawa_ug", "observations": [
            observation("history-event", 2.10, "2026-12-10T10:00:00Z"),
            observation("history-event", 2.20, "2026-12-10T10:05:00Z"),
        ]},
    )
    assert response.status_code == 201
    history = client.get(
        "/api/v1/markets/history",
        headers=AUTH,
        params={
            "provider_id": "betpawa_ug", "event_id": "history-event",
            "market_key": "full_time_result", "selection_key": "home",
        },
    )
    assert history.status_code == 200
    quotes = history.json()["items"]
    assert [quote["decimal_odds"] for quote in quotes] == [2.10, 2.20]


def test_fixture_intelligence_connects_history_model_and_fresh_bookmaker_market():
    reset_market_data()
    fixture_ids = list(range(990001, 990011))
    try:
        with db() as conn:
            for i in range(5):
                conn.execute(
                    """INSERT INTO fixtures
                       (match_id, competition_code, utc_date, status, home_team, away_team, home_score, away_score)
                       VALUES (?, 'UGA', ?, 'FINISHED', 'Kampala FC', ?, 2, 0)""",
                    (fixture_ids[i], f"2026-12-0{i + 1}T15:00:00Z", f"Opponent H{i}"),
                )
                conn.execute(
                    """INSERT INTO fixtures
                       (match_id, competition_code, utc_date, status, home_team, away_team, home_score, away_score)
                       VALUES (?, 'UGA', ?, 'FINISHED', ?, 'Entebbe FC', 1, 1)""",
                    (fixture_ids[5 + i], f"2026-12-0{i + 1}T17:00:00Z", f"Opponent A{i}"),
                )
            conn.execute(
                """INSERT INTO fixtures
                   (match_id, competition_code, utc_date, status, home_team, away_team)
                   VALUES (?, 'UGA', '2026-12-12T15:00:00Z', 'SCHEDULED', 'Kampala FC', 'Entebbe FC')""",
                (fixture_ids[9],),
            )

        observed = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        selections = [
            ("home", "Kampala FC", 2.0),
            ("draw", "Draw", 3.5),
            ("away", "Entebbe FC", 4.0),
        ]
        observations = [{
            "event_id": "ug-fixture-990010",
            "competition": "UGA",
            "kickoff_utc": "2026-12-12T15:00:00Z",
            "home_team": "Kampala FC",
            "away_team": "Entebbe FC",
            "event_status": "SCHEDULED",
            "market_key": "1x2",
            "market_name": "Full Time Result",
            "selection_key": key,
            "selection_name": name,
            "decimal_odds": odds,
            "selection_status": "ACTIVE",
            "observed_at_utc": observed,
            "source_url": "https://bookmaker.example/event/990010",
        } for key, name, odds in selections]
        stored = client.post(
            "/api/v1/markets/observations",
            headers=AUTH,
            json={"provider_id": "betpawa_ug", "observations": observations},
        )
        assert stored.status_code == 201

        response = client.get(
            f"/api/v1/fixtures/{fixture_ids[9]}/intelligence", headers=AUTH
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "analysis_ready"
        assert body["probability_analysis"]["model"] == "dixon_coles"
        assert body["market_alignment"]["providers"][0]["status"] == "comparable"
        assert body["decision_policy"] == "analysis_only_no_automated_bet_decisions"
    finally:
        with db() as conn:
            conn.executemany("DELETE FROM fixtures WHERE match_id=?", [(item,) for item in fixture_ids])
            conn.execute("DELETE FROM market_snapshots WHERE event_id='ug-fixture-990010'")



def test_legacy_candidate_endpoint_is_preview_only_and_requires_all_four_fresh_markets():
    reset_market_data()
    match_id = 990099
    event_id = "legacy-preview-990099"
    previous_provider = None
    previous_profile_enabled = None
    try:
        with db() as conn:
            previous = conn.execute("SELECT active_provider_id FROM bookmaker_settings WHERE id=1").fetchone()
            previous_provider = previous["active_provider_id"] if previous else None
            profile = conn.execute("SELECT enabled FROM bookmaker_profiles WHERE provider_id='betpawa_ug'").fetchone()
            previous_profile_enabled = profile["enabled"] if profile else None
            conn.execute("UPDATE bookmaker_settings SET active_provider_id='betpawa_ug', markets_enabled=0 WHERE id=1")
            conn.execute("UPDATE bookmaker_profiles SET enabled=1 WHERE provider_id='betpawa_ug'")
            conn.execute(
                """INSERT INTO fixtures
                   (match_id, competition_code, utc_date, status, home_team, away_team)
                   VALUES (?, 'UGA', '2026-12-12T15:00:00Z', 'SCHEDULED', 'Kampala FC', 'Entebbe FC')""",
                (match_id,),
            )
        observed = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        markets = [
            ("1x2", "home", "Kampala FC", 2.1),
            ("1x2", "draw", "Draw", 3.4),
            ("1x2", "away", "Entebbe FC", 3.8),
            ("over_under_2_5", "over", "Over 2.5", 1.9),
        ]
        observations = [{
            "event_id": event_id,
            "competition": "UGA",
            "kickoff_utc": "2026-12-12T15:00:00Z",
            "home_team": "Kampala FC",
            "away_team": "Entebbe FC",
            "event_status": "SCHEDULED",
            "market_key": market,
            "market_name": market,
            "selection_key": selection,
            "selection_name": name,
            "decimal_odds": odds,
            "selection_status": "ACTIVE",
            "observed_at_utc": observed,
            "source_url": "https://bookmaker.example/event/990099",
        } for market, selection, name, odds in markets]
        stored = client.post(
            "/api/v1/markets/observations",
            headers=AUTH,
            json={"provider_id": "betpawa_ug", "observations": observations},
        )
        assert stored.status_code == 201

        preview = client.get(
            f"/api/v1/fixtures/{match_id}/legacy-candidate", headers=AUTH
        )
        assert preview.status_code == 200
        body = preview.json()
        assert body["status"] == "candidate_ready"
        assert body["candidate"]["odds"] == {
            "home": 2.1, "draw": 3.4, "away": 3.8, "o25": 1.9
        }
        assert body["integration_policy"] == "preview_only_no_legacy_state_mutation"
        assert "does not insert into legacy games" in body["warning"]
    finally:
        with db() as conn:
            conn.execute("DELETE FROM fixtures WHERE match_id=?", (match_id,))
            conn.execute("DELETE FROM market_snapshots WHERE event_id=?", (event_id,))
            if previous_provider:
                conn.execute("UPDATE bookmaker_settings SET active_provider_id=? WHERE id=1", (previous_provider,))
            if previous_profile_enabled is not None:
                conn.execute("UPDATE bookmaker_profiles SET enabled=? WHERE provider_id='betpawa_ug'", (previous_profile_enabled,))
