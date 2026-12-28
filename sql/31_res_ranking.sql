-- res.ranking: the headline list. res.type_summary: how many hexagons need what.
CREATE OR REPLACE TABLE res.ranking AS
SELECT priority_rank, hex_id,
       ROUND(lat, 5) AS lat, ROUND(lon, 5) AS lon,
       investment_type,
       ROUND(walk_score, 1) AS walk_score, ROUND(bike_score, 1) AS bike_score,
       ROUND(primary_school_min, 1) AS school_min,
       ROUND(p90_grade * 100, 1) AS p90_grade_pct,
       ROUND(intersections_per_km2, 0) AS intersections_per_km2,
       building_count,
       ROUND(residential_floor_m2, 0) AS residential_floor_m2,
       ROUND(old_stock_proxy, 2) AS old_stock_proxy,
       ROUND(priority_score, 4) AS priority_score
FROM res.hex_scores
WHERE priority_rank <= $top_n
ORDER BY priority_rank;

CREATE OR REPLACE TABLE res.type_summary AS
SELECT investment_type,
       count(*) AS hexagons,
       ROUND(avg(walk_score), 1) AS avg_walk_score,
       sum(building_count) AS buildings
FROM res.hex_scores
GROUP BY investment_type
ORDER BY hexagons DESC;
