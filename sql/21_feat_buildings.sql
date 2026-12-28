-- feat.hex_buildings: building counts, size and era-proxy part per hexagon.
CREATE OR REPLACE TABLE feat.hex_buildings AS
SELECT hex_id,
       count(*)                                              AS building_count,
       count(*) FILTER (WHERE is_residential)                AS residential_count,
       sum(footprint_m2)                                     AS footprint_m2,
       COALESCE(sum(floor_area_m2) FILTER (WHERE is_residential), 0) AS residential_floor_m2,
       avg(levels)                                           AS mean_levels,
       avg(era_building_score)                               AS era_building_part
FROM stg.buildings
GROUP BY hex_id;
