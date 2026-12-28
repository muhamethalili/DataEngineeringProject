"""CRUD, validation and integrity constraints of app.interventions on a real (synthetic) warehouse."""
import duckdb
import pytest

from pristina_active_travel import interventions


@pytest.fixture()
def con(synthetic_db):
    con = duckdb.connect(str(synthetic_db))
    yield con
    con.close()


@pytest.fixture()
def hex_id(con):
    return con.execute("SELECT hex_id FROM app.hexagons ORDER BY hex_id LIMIT 1").fetchone()[0]


def valid(hex_id, **over):
    body = {"hex_id": hex_id, "title": "Safe crossing near the school",
            "intervention_type": "school_route_upgrade", "estimated_cost_eur": 15000}
    body.update(over)
    return body


def test_create_read_update_delete_round_trip(con, hex_id):
    created = interventions.create_intervention(con, valid(hex_id))
    assert created["intervention_id"] > 0
    assert created["hex_id"] == hex_id
    assert created["status"] == "planned"                  # default status
    assert created["created_at"] is not None
    assert created["updated_at"] is None

    assert interventions.get_intervention(con, created["intervention_id"])["title"] == "Safe crossing near the school"
    assert created["intervention_id"] in interventions.list_interventions(con, hex_id=hex_id)["intervention_id"].tolist()

    updated = interventions.update_intervention(con, created["intervention_id"],
                                                {"status": "in_progress", "estimated_cost_eur": 24000})
    assert updated["status"] == "in_progress"
    assert updated["estimated_cost_eur"] == 24000
    assert updated["updated_at"] is not None

    assert interventions.delete_intervention(con, created["intervention_id"]) is True
    assert interventions.get_intervention(con, created["intervention_id"]) is None
    assert interventions.delete_intervention(con, created["intervention_id"]) is False


def test_missing_rows_are_reported(con):
    assert interventions.get_intervention(con, 999999) is None
    assert interventions.update_intervention(con, 999999, {"status": "done"}) is None
    assert interventions.delete_intervention(con, 999999) is False


def test_invalid_input_is_rejected_before_the_database(con, hex_id):
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid("not-a-real-hex"))
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid(hex_id, title="x"))
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid(hex_id, intervention_type="bogus"))
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid(hex_id, estimated_cost_eur=-5))
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid(hex_id, estimated_cost_eur=12.5))
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid(hex_id, estimated_cost_eur=True))
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid(hex_id, status="finished"))
    with pytest.raises(ValueError):
        interventions.create_intervention(con, valid(hex_id, notes="x" * 501))
    with pytest.raises(ValueError):
        interventions.update_intervention(con, 1, {})


def test_text_is_stored_literally_not_executed(con, hex_id):
    created = interventions.create_intervention(con, valid(hex_id, title="x'); DROP TABLE app.interventions; --"))
    assert created["title"] == "x'); DROP TABLE app.interventions; --"
    assert interventions.get_intervention(con, created["intervention_id"]) is not None


def test_database_constraints_hold_even_without_the_python_checks(con, hex_id):
    with pytest.raises(duckdb.Error):       # foreign key: unknown hexagon
        con.execute(
            "INSERT INTO app.interventions (hex_id, title, intervention_type) VALUES (?, ?, ?)",
            ["fffffffffffffff", "Bad hexagon", "other"])
    with pytest.raises(duckdb.Error):       # CHECK: title too short
        con.execute(
            "INSERT INTO app.interventions (hex_id, title, intervention_type) VALUES (?, ?, ?)",
            [hex_id, "x", "other"])
    with pytest.raises(duckdb.Error):       # CHECK: unknown type
        con.execute(
            "INSERT INTO app.interventions (hex_id, title, intervention_type) VALUES (?, ?, ?)",
            [hex_id, "Valid title", "bogus"])
    with pytest.raises(duckdb.Error):       # CHECK: negative cost
        con.execute(
            "INSERT INTO app.interventions (hex_id, title, intervention_type, estimated_cost_eur) "
            "VALUES (?, ?, ?, ?)", [hex_id, "Valid title", "other", -1])
