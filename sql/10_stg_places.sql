-- stg.places: destinations (school, shop, transit) from Overture and OSM.
-- Overture rows must meet the confidence threshold; OSM rows have no confidence.
CREATE OR REPLACE TABLE stg.places AS
SELECT place_id, source, grp, lon, lat, taxonomy_primary, confidence
FROM stg.places_pre
WHERE grp IS NOT NULL
  AND (source <> 'overture' OR confidence >= $min_confidence);
