"""REST API over the results warehouse (read) and the interventions table (write).

    uv run uvicorn api:app --port 8000          # docs at http://localhost:8000/docs

Read endpoints are open. Write endpoints need the header `X-API-Key` equal to the PRISTINA_API_KEY
environment variable (see .env.example); no key is stored in the source code.
"""
import os
import secrets
import sys
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import duckdb  # noqa: E402
import pandas as pd  # noqa: E402
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from pristina_active_travel import interventions  # noqa: E402
from pristina_active_travel.config import load_config, rpath  # noqa: E402

cfg = load_config()
DB_PATH = rpath(cfg, cfg["paths"]["database"])


def db_path():
    """Database file: PRISTINA_DB when set (tests, demo), otherwise the path in config.yaml."""
    return Path(os.getenv("PRISTINA_DB") or DB_PATH)

app = FastAPI(
    title="Pristina active travel API",
    description="Walking and cycling investment priorities per H3 hexagon, plus planned interventions.",
    version="1.0.0",
)


# ----------------------------------------------------------------------------- database
def _connect(read_only):
    path = db_path()
    if not path.exists():
        raise HTTPException(status_code=503, detail="database not built yet: run `uv run python run_pipeline.py all`")
    try:
        return duckdb.connect(str(path), read_only=read_only)
    except duckdb.Error as e:
        raise HTTPException(status_code=503, detail=f"database is busy ({str(e).splitlines()[0]})")


def read_db():
    con = _connect(read_only=True)
    try:
        yield con
    finally:
        con.close()


def write_db():
    con = _connect(read_only=False)
    try:
        yield con
    finally:
        con.close()


def records(df):
    """DataFrame -> JSON-safe list of dicts (NaN becomes null)."""
    return df.astype(object).where(pd.notna(df), None).to_dict(orient="records")


def rows(con, sql, params=None):
    try:
        return records(con.execute(sql, params or []).df())
    except duckdb.Error as e:
        raise HTTPException(status_code=503, detail=str(e).splitlines()[0])


def require_key(x_api_key: str | None = Header(default=None, description="PRISTINA_API_KEY value")):
    expected = os.getenv("PRISTINA_API_KEY")
    if not expected:
        raise HTTPException(status_code=503, detail="write access is not configured: set PRISTINA_API_KEY")
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


# ----------------------------------------------------------------------------- schemas
class InterventionIn(BaseModel):
    hex_id: str = Field(min_length=1, max_length=40, examples=["8928308280fffff"])
    title: str = Field(min_length=3, max_length=120, examples=["Safe crossing at the school"])
    intervention_type: Literal["school_route_upgrade", "retrofit_active_travel", "infill_connect", "crossing", "other"]
    status: Literal["planned", "in_progress", "done"] = "planned"
    estimated_cost_eur: int | None = Field(default=None, ge=0, le=1_000_000_000)
    notes: str | None = Field(default=None, max_length=500)


class InterventionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=120)
    intervention_type: Literal["school_route_upgrade", "retrofit_active_travel", "infill_connect", "crossing", "other"] | None = None
    status: Literal["planned", "in_progress", "done"] | None = None
    estimated_cost_eur: int | None = Field(default=None, ge=0, le=1_000_000_000)
    notes: str | None = Field(default=None, max_length=500)


# ----------------------------------------------------------------------------- read endpoints
@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok", "database": db_path().exists()}


@app.get("/api/v1/summary", tags=["results"])
def summary(con=Depends(read_db)):
    sql = """
        SELECT count(*)                                                        AS hexagons_scored,
               round(avg(walk_score), 1)                                       AS mean_walk_score,
               round(avg(bike_score), 1)                                       AS mean_bike_score,
               count(*) FILTER (WHERE investment_type <> 'no_action')          AS hexagons_needing_action,
               sum(building_count)                                             AS buildings_analysed,
               round(quantile_cont(walk_score, 0.5), 1)                        AS median_walk_score
        FROM res.hex_scores
    """
    extra = rows(con, "SELECT count(*) AS destinations, count(DISTINCT source) AS destination_sources FROM stg.places")[0]
    return {**rows(con, sql)[0], **extra}


@app.get("/api/v1/ranking", tags=["results"])
def ranking(limit: int = Query(20, ge=1, le=100), con=Depends(read_db)):
    """The headline list: hexagons ordered by priority_score."""
    return rows(con, "SELECT * FROM res.ranking ORDER BY priority_rank LIMIT ?", [limit])


@app.get("/api/v1/hexagons", tags=["results"])
def hexagons(
    investment_type: str | None = Query(None, pattern="^(no_action|retrofit_active_travel|school_route_upgrade|infill_connect)$"),
    min_walk_score: float | None = Query(None, ge=0, le=100),
    max_school_min: float | None = Query(None, ge=0, le=240),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    con=Depends(read_db),
):
    """Scored hexagons, filtered and paginated. All values are bound as SQL parameters."""
    sql = ("SELECT hex_id, lat, lon, investment_type, round(walk_score, 1) AS walk_score, "
           "round(bike_score, 1) AS bike_score, round(primary_school_min, 1) AS primary_school_min, "
           "round(p90_grade * 100, 1) AS p90_grade_pct, building_count, priority_rank "
           "FROM res.hex_scores WHERE 1 = 1")
    params = []
    if investment_type:
        sql += " AND investment_type = ?"
        params.append(investment_type)
    if min_walk_score is not None:
        sql += " AND walk_score >= ?"
        params.append(min_walk_score)
    if max_school_min is not None:
        sql += " AND COALESCE(primary_school_min, 999) <= ?"
        params.append(max_school_min)
    sql += " ORDER BY priority_rank NULLS LAST, walk_score ASC LIMIT ? OFFSET ?"
    params += [limit, offset]
    return rows(con, sql, params)


@app.get("/api/v1/hexagons/{hex_id}", tags=["results"])
def hexagon(hex_id: str, con=Depends(read_db)):
    found = rows(con, "SELECT * FROM res.hex_scores WHERE hex_id = ?", [hex_id])
    if not found:
        raise HTTPException(status_code=404, detail=f"hexagon {hex_id} not found")
    return found[0]


@app.get("/api/v1/type-summary", tags=["results"])
def type_summary(con=Depends(read_db)):
    return rows(con, "SELECT * FROM res.type_summary ORDER BY hexagons DESC")


@app.get("/api/v1/datasets", tags=["meta"])
def datasets(con=Depends(read_db)):
    return rows(con, "SELECT name, path, bytes, modified_utc, sha256 FROM ref.manifest")


# ----------------------------------------------------------------------------- interventions (CRUD)
def _check_ready(con):
    try:
        con.execute("SELECT 1 FROM app.interventions LIMIT 1")
    except duckdb.Error as e:
        raise HTTPException(status_code=503, detail=f"app schema missing ({str(e).splitlines()[0]}); run scoring")


@app.get("/api/v1/interventions", tags=["interventions"])
def list_interventions(hex_id: str | None = None,
                       status: Literal["planned", "in_progress", "done"] | None = None,
                       con=Depends(read_db)):
    _check_ready(con)
    df = interventions.list_interventions(con, hex_id=hex_id, status=status)
    return records(df)


@app.get("/api/v1/interventions/{intervention_id}", tags=["interventions"])
def get_intervention(intervention_id: int, con=Depends(read_db)):
    _check_ready(con)
    found = interventions.get_intervention(con, intervention_id)
    if not found:
        raise HTTPException(status_code=404, detail=f"intervention {intervention_id} not found")
    return found


@app.post("/api/v1/interventions", status_code=201, tags=["interventions"], dependencies=[Depends(require_key)])
def create_intervention(body: InterventionIn, con=Depends(write_db)):
    _check_ready(con)
    try:
        return interventions.create_intervention(con, body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except duckdb.Error as e:
        raise HTTPException(status_code=400, detail=str(e).splitlines()[0])


@app.put("/api/v1/interventions/{intervention_id}", tags=["interventions"], dependencies=[Depends(require_key)])
def update_intervention(intervention_id: int, body: InterventionUpdate, con=Depends(write_db)):
    _check_ready(con)
    try:
        row = interventions.update_intervention(con, intervention_id, body.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except duckdb.Error as e:
        raise HTTPException(status_code=400, detail=str(e).splitlines()[0])
    if not row:
        raise HTTPException(status_code=404, detail=f"intervention {intervention_id} not found")
    return row


@app.delete("/api/v1/interventions/{intervention_id}", status_code=204, tags=["interventions"],
            dependencies=[Depends(require_key)])
def delete_intervention(intervention_id: int, con=Depends(write_db)):
    _check_ready(con)
    if not interventions.delete_intervention(con, intervention_id):
        raise HTTPException(status_code=404, detail=f"intervention {intervention_id} not found")
    return Response(status_code=204)
