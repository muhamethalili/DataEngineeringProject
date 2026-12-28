-- app schema: the writable side of the warehouse.
-- app.hexagons is a keyed registry of the scored hexagons so that app.interventions can carry a real
-- foreign key to it; interventions survive a pipeline re-run because only unreferenced keys are refreshed.
CREATE SCHEMA IF NOT EXISTS app;

CREATE TABLE IF NOT EXISTS app.hexagons (
    hex_id VARCHAR PRIMARY KEY
);

CREATE SEQUENCE IF NOT EXISTS app.intervention_id_seq;

CREATE TABLE IF NOT EXISTS app.interventions (
    intervention_id     INTEGER PRIMARY KEY DEFAULT nextval('app.intervention_id_seq'),
    hex_id              VARCHAR NOT NULL REFERENCES app.hexagons (hex_id),
    title               VARCHAR NOT NULL CHECK (length(trim(title)) BETWEEN 3 AND 120),
    intervention_type   VARCHAR NOT NULL CHECK (intervention_type IN
                            ('school_route_upgrade', 'retrofit_active_travel', 'infill_connect', 'crossing', 'other')),
    status              VARCHAR NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'in_progress', 'done')),
    estimated_cost_eur  INTEGER CHECK (estimated_cost_eur >= 0),
    notes               VARCHAR,
    created_at          TIMESTAMP NOT NULL DEFAULT current_timestamp,
    updated_at          TIMESTAMP
);

-- refresh the keyed registry without touching keys that an intervention still references
DELETE FROM app.hexagons
WHERE hex_id NOT IN (SELECT hex_id FROM app.interventions);

INSERT INTO app.hexagons (hex_id)
SELECT hex_id FROM res.hex_scores
WHERE hex_id NOT IN (SELECT hex_id FROM app.interventions);
