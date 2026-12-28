"""Read GeoParquet robustly. Files written by some tools lack the 'geo' metadata geopandas expects."""
import geopandas as gpd
import pyarrow.parquet as pq
import shapely


def read_geoparquet(path):
    try:
        return gpd.read_parquet(path)
    except Exception:
        df = pq.read_table(path).to_pandas()
        geom = shapely.from_wkb(df["geometry"].to_numpy())
        return gpd.GeoDataFrame(df.drop(columns="geometry"), geometry=geom, crs=4326)   # Overture data is CRS84 = lon/lat
