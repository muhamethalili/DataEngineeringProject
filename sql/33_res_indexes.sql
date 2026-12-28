-- Indexes behind the dashboard and the API queries. The measured effect is reported in
-- build/reports/performance.md by scripts/benchmark.py.
CREATE INDEX IF NOT EXISTS res_hex_scores_type_idx ON res.hex_scores (investment_type);
CREATE INDEX IF NOT EXISTS res_hex_scores_priority_idx ON res.hex_scores (priority_rank);
CREATE INDEX IF NOT EXISTS res_hex_scores_walk_idx ON res.hex_scores (walk_score);
CREATE INDEX IF NOT EXISTS res_hex_scores_school_idx ON res.hex_scores (primary_school_min);
CREATE INDEX IF NOT EXISTS app_interventions_hex_idx ON app.interventions (hex_id);
CREATE INDEX IF NOT EXISTS stg_buildings_hex_idx ON stg.buildings (hex_id);
