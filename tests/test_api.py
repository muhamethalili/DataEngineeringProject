"""API tests: read endpoints, input validation, access control and the CRUD round trip."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import api  # noqa: E402

KEY = "test-api-key"


@pytest.fixture(scope="module")
def client(synthetic_db):
    mp = pytest.MonkeyPatch()
    mp.setenv("PRISTINA_DB", str(synthetic_db))
    mp.setenv("PRISTINA_API_KEY", KEY)
    yield TestClient(api.app)
    mp.undo()


def test_health_and_summary(client):
    assert client.get("/health").json()["database"] is True
    summary = client.get("/api/v1/summary").json()
    assert summary["hexagons_scored"] > 0
    assert 0 <= summary["mean_walk_score"] <= 100
    assert summary["buildings_analysed"] > 0


def test_ranking_and_hexagon_detail(client):
    ranking = client.get("/api/v1/ranking", params={"limit": 5}).json()
    assert len(ranking) <= 5
    assert ranking[0]["priority_rank"] == 1
    hex_id = ranking[0]["hex_id"]
    assert client.get(f"/api/v1/hexagons/{hex_id}").json()["hex_id"] == hex_id
    assert client.get("/api/v1/hexagons/nope").status_code == 404


def test_hexagon_filters_and_validation(client):
    r = client.get("/api/v1/hexagons", params={"investment_type": "no_action", "limit": 3})
    assert r.status_code == 200
    assert len(r.json()) <= 3
    assert all(h["investment_type"] == "no_action" for h in r.json())
    assert client.get("/api/v1/hexagons", params={"limit": 0}).status_code == 422
    assert client.get("/api/v1/hexagons", params={"min_walk_score": 150}).status_code == 422
    assert client.get("/api/v1/hexagons", params={"investment_type": "bogus"}).status_code == 422


def test_unknown_routes_and_bad_ids(client):
    assert client.get("/api/v1/nothing").status_code == 404
    assert client.get("/api/v1/interventions/abc").status_code == 422
    assert client.get("/api/v1/interventions/999999").status_code == 404


def test_sql_injection_attempts_are_just_text(client):
    r = client.get("/api/v1/hexagons/%27%20OR%201%3D1%20--")
    assert r.status_code == 404
    r = client.get("/api/v1/interventions", params={"hex_id": "' OR 1=1 --"})
    assert r.status_code == 200 and r.json() == []


def test_write_endpoints_need_the_api_key(client):
    body = {"hex_id": "x", "title": "Safe crossing", "intervention_type": "crossing"}
    assert client.post("/api/v1/interventions", json=body).status_code == 401
    assert client.post("/api/v1/interventions", json=body, headers={"X-API-Key": "wrong"}).status_code == 401


def test_write_endpoints_are_closed_when_no_key_is_configured(client, monkeypatch):
    monkeypatch.delenv("PRISTINA_API_KEY", raising=False)
    r = client.post("/api/v1/interventions", json={"hex_id": "x", "title": "Safe crossing",
                                                   "intervention_type": "crossing"}, headers={"X-API-Key": "x"})
    assert r.status_code == 503


def test_intervention_crud_round_trip(client):
    hex_id = client.get("/api/v1/ranking", params={"limit": 1}).json()[0]["hex_id"]
    body = {"hex_id": hex_id, "title": "Safe crossing", "intervention_type": "crossing", "estimated_cost_eur": 12000}
    created = client.post("/api/v1/interventions", json=body, headers={"X-API-Key": KEY})
    assert created.status_code == 201
    new_id = created.json()["intervention_id"]
    assert created.json()["status"] == "planned"

    assert client.get(f"/api/v1/interventions/{new_id}").status_code == 200
    assert any(i["intervention_id"] == new_id for i in client.get("/api/v1/interventions", params={"hex_id": hex_id}).json())

    updated = client.put(f"/api/v1/interventions/{new_id}", json={"status": "done"}, headers={"X-API-Key": KEY})
    assert updated.status_code == 200 and updated.json()["status"] == "done"

    assert client.delete(f"/api/v1/interventions/{new_id}", headers={"X-API-Key": KEY}).status_code == 204
    assert client.get(f"/api/v1/interventions/{new_id}").status_code == 404
    assert client.put(f"/api/v1/interventions/{new_id}", json={"status": "planned"},
                      headers={"X-API-Key": KEY}).status_code == 404


def test_invalid_payloads_are_rejected(client):
    hex_id = client.get("/api/v1/ranking", params={"limit": 1}).json()[0]["hex_id"]
    cases = [
        ({"hex_id": hex_id, "title": "x", "intervention_type": "other"}, 422),
        ({"hex_id": hex_id, "title": "Valid title", "intervention_type": "other", "estimated_cost_eur": -1}, 422),
        ({"hex_id": hex_id, "title": "Valid title", "intervention_type": "bogus"}, 422),
        ({"hex_id": "unknown-hex", "title": "Valid title", "intervention_type": "other"}, 400),
        ({"title": "Valid title", "intervention_type": "other"}, 422),
    ]
    for body, expected in cases:
        r = client.post("/api/v1/interventions", json=body, headers={"X-API-Key": KEY})
        assert r.status_code == expected, (body, r.text)
