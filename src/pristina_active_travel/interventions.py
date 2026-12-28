"""Business logic for the writable `app` schema: planned street interventions per hexagon.

Every query uses `?` parameters, every field is validated here (on the server side, whatever client
called), and the rules are the same ones the table's CHECK constraints enforce in DuckDB
(sql/32_res_app.sql). The API (api.py) and the demo script (scripts/interventions_demo.py) both call
these functions.
"""
ALLOWED_TYPES = ("school_route_upgrade", "retrofit_active_travel", "infill_connect", "crossing", "other")
ALLOWED_STATUSES = ("planned", "in_progress", "done")
FIELDS = ("title", "intervention_type", "status", "estimated_cost_eur", "notes")


def _check_hex(con, hex_id):
    if not isinstance(hex_id, str) or not hex_id.strip():
        raise ValueError("hex_id is required")
    hit = con.execute("SELECT 1 FROM app.hexagons WHERE hex_id = ?", [hex_id]).fetchone()
    if not hit:
        raise ValueError(f"unknown hex_id: {hex_id}")


def _clean(payload, partial=False):
    """Validate and normalise the fields of an intervention; raise ValueError with a readable message."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    out = {}
    if "title" in payload or not partial:
        title = str(payload.get("title") or "").strip()
        if not 3 <= len(title) <= 120:
            raise ValueError("title must be 3 to 120 characters")
        out["title"] = title
    if "intervention_type" in payload or not partial:
        kind = payload.get("intervention_type")
        if kind not in ALLOWED_TYPES:
            raise ValueError(f"intervention_type must be one of: {', '.join(ALLOWED_TYPES)}")
        out["intervention_type"] = kind
    if "status" in payload or not partial:
        status = payload.get("status") or "planned"
        if status not in ALLOWED_STATUSES:
            raise ValueError(f"status must be one of: {', '.join(ALLOWED_STATUSES)}")
        out["status"] = status
    if "estimated_cost_eur" in payload:
        cost = payload["estimated_cost_eur"]
        if cost is not None:
            if isinstance(cost, bool) or not isinstance(cost, int):
                raise ValueError("estimated_cost_eur must be a whole number of euros")
            if cost < 0 or cost > 1_000_000_000:
                raise ValueError("estimated_cost_eur must be between 0 and 1,000,000,000")
        out["estimated_cost_eur"] = cost
    if "notes" in payload:
        notes = payload["notes"]
        if notes is not None and (not isinstance(notes, str) or len(notes) > 500):
            raise ValueError("notes must be text of at most 500 characters")
        out["notes"] = notes
    return out


def _row(df):
    if df.empty:
        return None
    return df.astype(object).where(df.notna(), None).to_dict(orient="records")[0]


def list_interventions(con, hex_id=None, status=None):
    sql = "SELECT * FROM app.interventions WHERE 1 = 1"
    params = []
    if hex_id:
        sql += " AND hex_id = ?"
        params.append(hex_id)
    if status:
        sql += " AND status = ?"
        params.append(status)
    return con.execute(sql + " ORDER BY intervention_id", params).df()


def get_intervention(con, intervention_id):
    return _row(con.execute("SELECT * FROM app.interventions WHERE intervention_id = ?", [int(intervention_id)]).df())


def create_intervention(con, payload):
    data = _clean(payload)
    _check_hex(con, payload.get("hex_id"))
    new_id = con.execute("SELECT nextval('app.intervention_id_seq')").fetchone()[0]
    con.execute(
        "INSERT INTO app.interventions (intervention_id, hex_id, title, intervention_type, status, "
        "estimated_cost_eur, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [new_id, payload["hex_id"], data["title"], data["intervention_type"], data["status"],
         data.get("estimated_cost_eur"), data.get("notes")],
    )
    return get_intervention(con, new_id)


def update_intervention(con, intervention_id, payload):
    data = _clean(payload, partial=True)
    fields = [f for f in FIELDS if f in data]
    if not fields:
        raise ValueError("nothing to update: send at least one of title, intervention_type, status, estimated_cost_eur, notes")
    if not get_intervention(con, intervention_id):
        return None
    sets = ", ".join(f"{f} = ?" for f in fields)
    params = [data[f] for f in fields] + [int(intervention_id)]
    con.execute(f"UPDATE app.interventions SET {sets}, updated_at = current_timestamp "
                f"WHERE intervention_id = ?", params)
    return get_intervention(con, intervention_id)


def delete_intervention(con, intervention_id):
    if not get_intervention(con, intervention_id):
        return False
    con.execute("DELETE FROM app.interventions WHERE intervention_id = ?", [int(intervention_id)])
    return True
