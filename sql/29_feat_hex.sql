-- feat.hex_features: ONE ROW PER HEXAGON with everything the scoring step needs.
-- Only hexagons with at least $min_buildings buildings are kept.
CREATE OR REPLACE TABLE feat.hex_features AS
SELECT h.hex_id, h.parent_hex, h.lat, h.lon, h.area_km2, h.elev_m,
       b.building_count, b.residential_count, b.footprint_m2, b.residential_floor_m2,
       b.footprint_m2 / (h.area_km2 * 1000000.0)           AS coverage_ratio,
       b.mean_levels,
       COALESCE(t.intersection_count, 0) / h.area_km2      AS intersections_per_km2,
       COALESCE(t.road_km, 0) / h.area_km2                 AS road_km_per_km2,
       COALESCE(t.mean_grade, 0)                           AS mean_grade,
       COALESCE(t.p90_grade, 0)                            AS p90_grade,
       $old_stock_expr                                     AS old_stock_proxy,
       a.walk_school_min, a.walk_shop_min, a.walk_transit_min,
       a.bike_school_min, a.bike_shop_min, a.bike_transit_min,
       a.snap_walk_m, a.snap_bike_m
FROM stg.hexes h
JOIN feat.hex_buildings b ON b.hex_id = h.hex_id
LEFT JOIN feat.hex_terrain t ON t.hex_id = h.hex_id
LEFT JOIN feat.hex_access a ON a.hex_id = h.hex_id
WHERE b.building_count >= $min_buildings;
