-- res.hex_scores: access scores, investment type and priority per hexagon.
-- A missing travel time (no destination reachable) scores 0 for that destination group.
CREATE OR REPLACE TABLE res.hex_scores AS
WITH g AS (
    SELECT *,
        COALESCE(GREATEST(0, LEAST(1, 1 - (walk_school_min  - $walk_good) / ($walk_max - $walk_good))), 0) AS walk_school_s,
        COALESCE(GREATEST(0, LEAST(1, 1 - (walk_shop_min    - $walk_good) / ($walk_max - $walk_good))), 0) AS walk_shop_s,
        COALESCE(GREATEST(0, LEAST(1, 1 - (walk_transit_min - $walk_good) / ($walk_max - $walk_good))), 0) AS walk_transit_s,
        COALESCE(GREATEST(0, LEAST(1, 1 - (bike_school_min  - $bike_good) / ($bike_max - $bike_good))), 0) AS bike_school_s,
        COALESCE(GREATEST(0, LEAST(1, 1 - (bike_shop_min    - $bike_good) / ($bike_max - $bike_good))), 0) AS bike_shop_s,
        COALESCE(GREATEST(0, LEAST(1, 1 - (bike_transit_min - $bike_good) / ($bike_max - $bike_good))), 0) AS bike_transit_s
    FROM feat.hex_features
),
sc AS (
    SELECT *,
        100.0 * ($w_school * walk_school_s + $w_shop * walk_shop_s + $w_transit * walk_transit_s)
              / ($w_school + $w_shop + $w_transit) AS walk_score,
        100.0 * ($w_school * bike_school_s + $w_shop * bike_shop_s + $w_transit * bike_transit_s)
              / ($w_school + $w_shop + $w_transit) AS bike_score
    FROM g
),
typ AS (
    SELECT *,
        $primary_score      AS primary_score,
        $primary_school_min AS primary_school_min,
        CASE
            WHEN $primary_score >= $good_score AND COALESCE($primary_school_min, 999) <= $school_far_min THEN 'no_action'
            WHEN intersections_per_km2 < $low_intersections                                              THEN 'infill_connect'
            WHEN COALESCE($primary_school_min, 999) > $school_far_min                                    THEN 'school_route_upgrade'
            WHEN p90_grade > $steep_grade OR old_stock_proxy > $old_stock                                THEN 'retrofit_active_travel'
            ELSE 'no_action'
        END AS investment_type
    FROM sc
),
pr AS (
    SELECT *,
        (100.0 - primary_score) / 100.0                       AS need,
        percent_rank() OVER (ORDER BY residential_floor_m2)   AS pop_pct
    FROM typ
),
fin AS (
    SELECT *,
        CASE WHEN investment_type = 'no_action' THEN 0.0
             ELSE need * pop_pct * (1.0 + $era_weight * old_stock_proxy) END AS priority_score
    FROM pr
)
SELECT *,
       CASE WHEN priority_score > 0
            THEN row_number() OVER (ORDER BY priority_score DESC, residential_floor_m2 DESC, hex_id)
       END AS priority_rank
FROM fin;
