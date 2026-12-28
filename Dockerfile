FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# system libraries the geospatial wheels expect at run time:
# libgomp1 (scikit-learn / rasterio OpenMP), libexpat1 and libsqlite3-0 (GDAL inside pyogrio/rasterio)
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libexpat1 libsqlite3-0 libcurl4 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[dev]"

COPY . .

# The image only builds when the whole test suite passes (synthetic city, no real downloads needed).
RUN pytest tests -q

# Builds a small warehouse from the synthetic city so the dashboard and the API work inside the image
# even without the real downloads. Mount a real build/ over /app/build to use the real data.
RUN python scripts/build_demo_db.py

EXPOSE 8501 8000

CMD ["sh", "-c", "streamlit run app.py --server.address 0.0.0.0 --server.port ${PORT:-8501} --server.headless true"]
