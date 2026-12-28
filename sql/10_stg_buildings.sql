-- stg.buildings: cleaned buildings with levels, floor area and a residential flag.
-- Input: stg.buildings_pre (written by staging.py). Re-runnable.
CREATE OR REPLACE TABLE stg.buildings AS
SELECT building_id,
       hex_id,
       lat,
       lon,
       footprint_m2,
       COALESCE(levels_raw, $default_levels)                   AS levels,
       footprint_m2 * COALESCE(levels_raw, $default_levels)    AS floor_area_m2,
       btype,
       era_building_score,
       (btype NOT IN ($non_residential))                       AS is_residential
FROM stg.buildings_pre
WHERE footprint_m2 BETWEEN $min_footprint_m2 AND $max_footprint_m2;
