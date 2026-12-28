-- feat.hex_terrain: street-network terrain and connectivity per hexagon.
CREATE OR REPLACE TABLE feat.hex_terrain AS
WITH node_stats AS (
    SELECT hex_id,
           count(*)                                AS node_count,
           count(*) FILTER (WHERE degree >= 3)     AS intersection_count,
           avg(mean_abs_grade)                     AS mean_grade,
           quantile_cont(max_abs_grade, 0.9)       AS p90_grade
    FROM stg.road_nodes
    GROUP BY hex_id
),
road AS (
    SELECT n.hex_id, sum(e.length_m) / 1000.0 AS road_km
    FROM stg.road_edges e
    JOIN stg.road_nodes n ON n.node_id = e.u
    GROUP BY n.hex_id
)
SELECT s.hex_id, s.node_count, s.intersection_count, s.mean_grade, s.p90_grade,
       COALESCE(r.road_km, 0) AS road_km
FROM node_stats s
LEFT JOIN road r ON r.hex_id = s.hex_id;
