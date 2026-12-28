# Dokumentacioni teknik — Pristina Active Travel

Projekt për lëndën **Sistemet e procesimit të të dhënave Dizajnuese**.
Sistemi vlerëson çdo heksagon të Komunës së Prishtinës për ecje dhe çiklizëm (kohë udhëtimi e
përshtatur me pjerrësinë e terrenit drejt shkollave, dyqaneve dhe transportit publik), e klasifikon
lloji i ndërhyrjes urbanistike dhe e rendit prioritetin e rrugëve për investim. Të gjitha të dhënat
janë të hapura: OpenStreetMap, Overture Maps, Copernicus DEM, Census 2024.

Ky dokument ndjek pikat 2.1 – 2.10 dhe kapitullin 3 të kërkesave teknike. Kodi burimor ndodhet në
të njëjtin repozitor (`src/pristina_active_travel`, `sql/`, `app.py`, `api.py`, `scripts/`, `tests/`).

---

## 1. Analiza e problemit dhe specifikimi i kërkesave (2.1)

### 1.1 Problemi, konteksti, objektivat

Komuna e Prishtinës duhet të vendosë se ku të investohet në infrastrukturën e ecjes dhe çiklizmit.
Planifikuesit nuk kanë një listë të bazuar në të dhëna për ato lagje që arrihen më vështirësisht me
këmbë apo me biçikletë për shkak të terrenit (kodrat rreth qytetit) dhe strukturës së rrjetit rrugor.
Objektivat e sistemit:

1. Të ndërtojë një depo të dhënash të vetme (`build/pristina.duckdb`) nga burime heterogjene
   (vektor, raster, tabelë PDF).
2. Të llogarisë për çdo heksagon H3 të vlefshëm: kohën më të shkurtër drejt shkollës, dyqanit dhe
   stacionit të autobusit (ecje dhe çiklizëm), pjerrësinë, dendësinë e kryqëzimeve dhe të ndërtesave.
3. Të krijojë një tipologji investimi me rregulla transparente dhe një renditje prioriteti.
4. Të paraqesë rezultatet në një panel interaktiv (Streamlit) dhe t'i ekspozojë ato përmes një API
   REST (FastAPI) për sisteme të tjera dhe për regjistrimin e ndërhyrjeve të planifikuara.

**Kufizimi i njohur**: sistemi mat arritshmërinë me këmbë/biçikletë sipas terrenit dhe rrjetit; nuk
mat trafikun, sigurinë, gjendjen e trotuareve ose dëshirat e banorëve.

### 1.2 Përdoruesit, aktorët dhe rolet

| Aktori | Roli | Qasja |
|---|---|---|
| Planifikuesi urban | lexon renditjen, filtrat, hartat, shkarkon CSV | plotësisht e hapur (vetëm lexim) |
| Analisti / studenti | ekzekuton pipeline-in, ndryshon `config.yaml`, riprodhon rezultatet | makinë lokale, CLI |
| Klienti i API-së (sistem i jashtëm) | lexon rezultatet përmes JSON | `GET` publik |
| Operatorët / mbikëqyrësit e punëve | regjistrojnë, përditësojnë, fshijnë ndërhyrje | `POST/PUT/DELETE` me `X-API-Key` |
| Administruesi i të dhënave | zëvendëson burimet në `data/raw/`, rigjen raportin e kualitetit | level file system / CLI |

Rolet e API-së: **viewer** (lexim publik, pa çelës) dhe **editor** (shkrim, kërkon çelësin
`PRISTINA_API_KEY`).

### 1.3 Kërkesat funksionale

| ID | Kërkesa | Implementimi |
|---|---|---|
| KF-1 | Nxjerrja (Extract) e burimeve të papërpunuara dhe mbajtja e tyre të pandryshuara, me manifest (madhësi, datë, SHA-256) | `extract.py`, `ref.manifest` |
| KF-2 | Pastrimi dhe njësimi (Staging): prerja në kufirin e komunës, projeksioni UTM 34N, caktimi H3, mostrimi i lartësisë përgjatë rrugëve, ndërtimi i grafut rrugor me pjerrësi | `staging.py`, `sql/10_stg_*.sql` |
| KF-3 | Llogaritja e kohëve të udhëtimit për tre grupe destinacionesh (shkollë, dyqan, transport) me rrugë më të shkurtër (Dijkstra) dhe model shpejtësie sipas pjerrësisë | `features.py`, `sql/2?_feat_*.sql` |
| KF-4 | Pikëtimi (0–100) për ecje dhe çiklizëm, tipologjia e katër llojeve të investimit dhe renditja sipas nevojës × popullsisë (sipërfaqja e kateve) | `sql/30_res_scores.sql`, `sql/31_res_ranking.sql` |
| KF-5 | Tabela e rakordimit (raw → stg → feat → res) që shpjegon çdo rresht të hedhur dhe raport kualiteti | `db.log_step`, `validate.py`, `build/reports/data_quality.md` |
| KF-6 | Panel interaktiv: tregues kryesorë, renditje, filtra, 4 harta H3, analitika, modeli, kualiteti i të dhënave, metodologjia | `app.py` |
| KF-7 | API REST për rezultatet (lexim i filtruar, paginim) dhe CRUD i plotë për ndërhyrjet e planifikuara | `api.py`, `interventions.py` |
| KF-8 | Analizë shtesë me mësim makine (R² me ndarje të rastësishme vs hapësinore, mbetjet për heksagonët më të këqinj se struktura) | `modeling.py`, `sql` → `res.model_scores`, `res.residuals` |
| KF-9 | Eksperimente ndjeshmërie (rezolucion H3, pesha e era-proxy, mënyra bike, min_buildings) me krahasim të top-N | `experiments.py`, `config.yaml` |
| KF-10 | Eksport i rezultateve (CSV, harta HTML) dhe matje performance | `scoring.export_tables`, `maps.build_maps`, `scripts/benchmark.py` |

### 1.4 Kërkesat jofunksionale

| ID | Kërkesa | Masa në sistem |
|---|---|---|
| KJ-1 Siguria | Validim në server, pyetje të parametrizuara, sekrete jashtë kodit, autentikim për shkrim, gabime të sigurta | `interventions._clean`, `?` në çdo SQL, `.env.example`, `require_key`, `HTTPException` me mesazhe të kontrolluara |
| KJ-2 Performanca | Indekse, faqe të kufizuara (LIMIT/OFFSET ≤ 1000), tabela të para-llogaritura `res.*`, matje të dokumentuara | `sql/33_res_indexes.sql`, `scripts/benchmark.py`, `ref.step_timings` |
| KJ-3 Besueshmëria | Kontroll integriteti në bazë (PK, FK, CHECK), rakordim i çdo hapi, testet mbi qytet sintetik | `sql/32_res_app.sql`, `ref.reconciliation`, `tests/` |
| KJ-4 Mirëmbajtshmëria | Modul i vetëm konfigurimi (`config.yaml`), SQL i numëruar, kod i ndarë në module të vogla, pa numpy/scipy (vetëm biblioteka standarde + pandas/geopandas/duckdb) | struktura e repo-s, README |
| KJ-5 Riprodhueshmëria | Të gjitha burimet me hash, pipeline me një komandë, Docker, CI | `run_pipeline.py`, `Dockerfile`, `.github/workflows/ci.yml` |
| KJ-6 Shkallëzueshmëria | Shtresa e të dhënave e ndarë nga logjika; API pa gjendje; pipeline i ndarë në hapa idempotentë | arkitektura §2 |

---

## 2. Projektimi i arkitekturës (2.2)

### 2.1 Arkitektura logjike (shtresore, monolit modular)

```
┌─────────────────────────────── Shtresa e paraqitjes ───────────────────────────────┐
│  app.py — Streamlit (vetëm lexim: res.*, app.*, ref.*)    harta pydeck + altair    │
└───────────────────────────────────────┬────────────────────────────────────────────┘
                                        │ SQL vetëm-lexim (lidhje të shkurtra)
┌───────────────────────────────────────▼────────── Shtresa e shërbimeve ───────────┐
│  api.py — FastAPI          interventions.py (logjika e biznesit, validimi)         │
│  run_pipeline.py — orkestrimi: extract → staging → features → scoring → modeling   │
│                   → maps → validate                                                │
│  pristina_active_travel/*  (extract, staging, features, scoring, modeling,         │
│                            maps, validate, experiments, config, db, geo)           │
└───────────────────────────────────────┬────────────────────────────────────────────┘
                                        │ DuckDB (SQL i parametrizuar)
┌───────────────────────────────────────▼────────── Shtresa e të dhënave ───────────┐
│  build/pristina.duckdb — skemat: ref | stg | feat | res | app                      │
│  data/raw/*  — Parquet / GeoParquet / GeoTIFF / PBF / PDF (të pandryshuara)        │
└────────────────────────────────────────────────────────────────────────────────────┘
```

**Përgjegjësitë e komponentëve**

| Komponenti | Përgjegjësia | Komunikimi |
|---|---|---|
| `extract.py` | kontrollon burimet, shkruan manifestin, konverton OSM PBF → Parquet | skedarë → DuckDB (`ref`, `stg`) |
| `staging.py` + `sql/10_stg_*` | pastrim, projeksion, H3, DEM, graf rrugor | lexon Parquet, shkruan `stg.*` |
| `features.py` + `sql/2?_feat_*` | kohë udhëtimi (Dijkstra), agregime për heksagon | `stg.*` → `feat.*` |
| `scoring.py` + `sql/3?_res_*` | pikë, tipologji, renditje, skema `app`, indekse | `feat.*` → `res.*`, `app.*` |
| `modeling.py` | R² i ndarjes rastësore vs hapësinore, mbetjet | `res.*` |
| `validate.py` | kontrolle kualiteti, raport | `ref.reconciliation` → `build/reports/` |
| `api.py` | API REST, validim hyrjeje, kontroll qasjeje | HTTP ⇄ DuckDB |
| `app.py` | panel, filtra, harta, grafikë | SQL vetëm-lexim |
| `config.yaml` | të gjitha rrugët, pragjet dhe supozimet në një vend | lexohet nga të gjithë |

**Rrjedha e të dhënave**: `data/raw` → (`extract`) → `stg.*_pre` → (`staging`) → `stg.buildings/places/road_nodes/road_edges/hexes`
→ (`features`) → `feat.hex_access` → `feat.hex_features` → (`scoring`) → `res.hex_scores` → `res.ranking/type_summary`
→ `app.hexagons/interventions` → (`api.py`, `app.py`) → përdoruesi.

### 2.2 Zgjedhjet teknologjike dhe arsyetimi

| Zgjedhja | Alternativa | Arsyeja |
|---|---|---|
| **DuckDB** (in-process SQL) | PostgreSQL, Spark, SQLite | të dhënat janë < 1 GB; DuckDB lexon Parquet drejtpërdrejt, ka SQL të plotë analitik (window functions, `FILTER`, `quantile_cont`), zero administrim, një skedar i vetëm |
| Pa **Spark/Kafka** | streaming i vazhdueshëm | tubimi i të dhënave është batch, i përsëritshëm javë-pas-jave; Kafka/Spark do të shtonin kompleksitet pa përfitim të matshëm (kërkesa 2.4 i lejon të dyja) |
| **GeoPandas/Shapely/PyProj** | PostGIS | geometria është e vogël (≈ 30 MB PBF); mjetet e skedarëve janë më të thjeshta se një server gjeometrik |
| **Llogaritjet në DuckDB SQL + Python i pastër** (pa numpy/scipy) | vargje numpy + scipy | më pak varësi, kodi lexohet si SQL/tabela; Dijkstra me `heapq` (≈ 25 rreshta) dhe `sjoin_nearest` zëvendësojnë `scipy.sparse` dhe `cKDTree` |
| **Streamlit** | React + backend | panel analitik në Python, i riprodhueshëm, pa kod front-end |
| **FastAPI** | Flask, Django | validim me Pydantic, dokumentim automatik OpenAPI (`/docs`), tipizim i përgjigjeve |
| **Docker + GitHub Actions** | konfigurim manual | mjedis i standardizuar, testet ekzekutohen në çdo push |
| Arkitekturë **monolit modulare** (jo mikrosherbime) | mikrosherbime | shtresa të ndara logjikisht (UI / shërbime / të dhëna) mjafton për këtë vëllim; mikrosherbimet nuk sjellin përfitim real për një tubim batch me një nyje |

Kriteret e ndarjes në shtresa: ndërfaqja (`app.py`) nuk llogarit asgjë dhe nuk shkruan në bazë;
logjika (`pristina_active_travel/*`, `interventions.py`) përmban të gjitha rregullat; të dhënat
(`build/*.duckdb`, `data/raw`) janë të vetmet burime të vërteta.

---

## 3. Modelimi dhe menaxhimi i të dhënave (2.3)

### 3.1 Burimet e të dhënave

| Burimi | Formati | Vëllimi (referencë) | Përgatitja |
|---|---|---|---|
| OpenStreetMap Kosovo | `.osm.pbf` (≈ 29 MB) | ~ 300 000 nyje/linja brenda buffer-it | `extract.py` → `roads.parquet`, `buildings.parquet`, `osm_pois.parquet` (tagjet si kolona) |
| Overture Maps places | GeoParquet | 11 384 pika në drejtkëndëshin e Prishtinës | filtrohet `confidence ≥ 0.5`, klasifikohet në grup |
| Overture division areas | GeoParquet | 124 zona | zgjidhet poligoni i komunës (`save_boundary.py`) |
| Copernicus DEM | GeoTIFF (arc-sekondë, ~ 31×23 m) | dritare mbi Prishtinë | mostrohet përgjatë rrugëve, lëmuar me mesatare 3×3 |
| Census 2024 Tab 4.13 | PDF/tabelë | një rresht për komunë | përdoret si pjesë e era-proxy (peshë 0.3) kur jepet pjesa e banesave të vjetra |

Të gjitha burimet regjistrohen në `ref.manifest` (emri, rruga, bajtët, data, SHA-256), kështu që
çdo rezultat është i riprodhueshëm nga hyrja e pandryshuar.

### 3.2 Entitetet, çelësat, marrëdhëniet

| Skema | Tabela | Çelësi primar | Kolona kyçe | Lidhjet |
|---|---|---|---|---|
| `ref` | `manifest` | `name` | `bytes`, `sha256`, `modified_utc` | — |
| `ref` | `reconciliation` | (`stage`, `item`) | `rows_in`, `rows_out`, `dropped`, `reason` | — |
| `ref` | `step_timings` | `step` | `seconds` | — |
| `stg` | `buildings` | `building_id` | `hex_id`, `footprint_m2`, `levels`, `floor_area_m2`, `is_residential`, `era_building_score` | `hex_id` → `stg.hexes.hex_id` |
| `stg` | `places` | `place_id` | `source`, `grp`, `confidence`, `lon`, `lat` | — |
| `stg` | `road_nodes` | `node_id` | `hex_id`, `x`, `y`, `elev_m`, `degree`, `max_abs_grade` | — |
| `stg` | `road_edges` | (`u`, `v`, `highway`, `length_m`) | `grade` | `u`, `v` → `stg.road_nodes.node_id` |
| `stg` | `hexes` | `hex_id` | `lat`, `lon`, `area_km2`, `parent_hex`, `elev_m` | — |
| `feat` | `hex_access` | `hex_id` | `walk_*_min`, `bike_*_min`, `snap_*_m` | `hex_id` → `stg.hexes.hex_id` |
| `feat` | `hex_buildings` / `hex_terrain` | `hex_id` | agregatet për heksagon | `hex_id` → `stg.hexes.hex_id` |
| `feat` | `hex_features` | `hex_id` | të gjitha atributet e pikësimit (një rresht për heksagon) | `hex_id` → `stg.hexes.hex_id` |
| `res` | `hex_scores` | `hex_id` | `walk_score`, `bike_score`, `investment_type`, `priority_score`, `priority_rank` | `hex_id` → `feat.hex_features.hex_id` |
| `res` | `ranking`, `type_summary`, `model_scores`, `residuals` | — | pamje/agregate të gatshme për panelin | — |
| `app` | `hexagons` | `hex_id` (PK) | regjistër i çelësave të heksagonëve të pikësuar | `hex_id` → `res.hex_scores.hex_id` (logjik) |
| `app` | `interventions` | `intervention_id` (PK, sekuencë) | `hex_id` (**FK** → `app.hexagons`), `title`, `intervention_type`, `status`, `estimated_cost_eur`, `notes`, `created_at`, `updated_at` | FK me `app.hexagons` |

**Integriteti i deklaruar në bazën e të dhënave** (`sql/32_res_app.sql`):

- `PRIMARY KEY` mbi `app.hexagons.hex_id` dhe `app.interventions.intervention_id`;
- `FOREIGN KEY (hex_id) REFERENCES app.hexagons(hex_id)`;
- `NOT NULL` për `hex_id`, `title`, `intervention_type`, `status`;
- `CHECK` për gjatësinë e titullit (3–120), listën e llojeve të lejuara, listën e statuseve,
  koston jo-negative (`estimated_cost_eur >= 0`);
- vlera e paracaktuar `status = 'planned'` dhe `created_at = current_timestamp()`.

**Normalizimi**: skemat `stg`/`feat`/`res` janë në formë të normalizuar (3NF) në kuptimin që çdo
fakt ruhet një herë në nivelin e tij (ndërtesë, segment rrugor, heksagon) dhe agregatet llogariten
me SQL mbi to; `res.ranking` dhe `res.type_summary` janë materializime të qëllimshme (jo redundancë e
panevojshme) për të shmangur rikalkulimin në çdo kërkesë të panelit. Historiku `stg.buildings_pre`,
`feat.hex_access` mbahen të ndara nga tabelat e pastruara, që rakordimi të jetë i mundur.

### 3.3 CRUD dhe të dhëna testuese

- **CRUD** mbi `app.interventions`: `interventions.py` (`create_intervention`, `get_intervention`,
  `list_interventions`, `update_intervention`, `delete_intervention`), i ekspozuar nga API-ja
  (§5) dhe i demonstruar nga `scripts/interventions_demo.py` + `tests/test_interventions.py`.
- **Të dhëna testuese**: `tests/make_synthetic_data.py` ndërton një "Prishtinë të vogël" (rrjet
  20×20 rrugësh, 1 200 ndërtesa, DEM me kodër në veri, 8 pika Overture) pa asnjë shkarkim real;
  të gjitha testet e pipeline-it dhe të API-së punojnë mbi të.

---

## 4. Implementimi i procesimit të të dhënave (2.4)

### 4.1 Procesi ETL/ELT (batch)

| Hapi | Hyrja | Përpunimi | Dalja |
|---|---|---|---|
| 1. Extract | `data/raw/*` | kontroll ekzistence, hash SHA-256, eksport OSM (ways me `highway`, poligone me `building` + `building:levels`, POI `amenity=school/kindergarten`, `highway=bus_stop`) | `ref.manifest`, `roads/buildings/osm_pois.parquet` |
| 2. Staging | Parquet | prerja në komunë, projeksion EPSG:32634, H3 res 9, mostrim i DEM me interpolim bilinear, lëmim i profilit të lartësisë përgjatë rrugës (±25 m), ndërtim nyjesh/segmenteve me pjerrësi të kufizuar në ±25 % | `stg.*` |
| 2b. SQL staging | `stg.*_pre` | filtra madhësie (15–5 000 m²), `COALESCE` e kateve, `floor_area_m2`, flamuri `is_residential`, filtri i konfidencës | `stg.buildings`, `stg.places` |
| 3. Features | `stg.*` | model shpejtësie (Tobler për ecje; model linear me pjerrësi për biçikletë), Dijkstra i kundërt nga një burim virtual drejt të gjitha destinacioneve, agregime për heksagon | `feat.hex_access`, `feat.hex_features` |
| 4. Scoring | `feat.*` | pikë 0–100 për grup destinacioni dhe total, tipologji me 4 rregulla sipas radhës, prioritet = nevoja × përqindja e popullsisë × (1 + pesha e era), rank me window function | `res.hex_scores`, `res.ranking`, `res.type_summary` |
| 5. Modeling | `res.*` | Ridge dhe Gradient Boosting me 5-fish `KFold` dhe `GroupKFold` mbi qelizën prind H3 | `res.model_scores`, `res.residuals` |
| 6. Validate | të gjitha | kontrolle kualiteti (tabelat jo bosh, pikët 0–100, lista top-N e plotë, shkollat e arritshme, renditja e plotë, qendrat pranë rrugëve) + raport Markdown | `build/reports/data_quality.md` |

### 4.2 Validimi dhe trajtimi i të dhënave të pavlefshme / të paplota / të përsëritura

| Situata | Trajtimi | Evidenca |
|---|---|---|
| Gjeometri bosh ose qesharake | hiqet rreshti, shënohet arsyeja | `ref.reconciliation` (stage `stg`) |
| Ndërtesë jashtë komunës | hiqet sipas centroidit | `ref.reconciliation` |
| Sipërfaqe < 15 m² ose > 5 000 m² | hiqet me filtër SQL | `log_step` "footprint size filter" |
| `building:levels` mungon / < 1 / > 40 | `NULL` → vlera e paracaktuar 2, ose 0.35 në era-proxy | `sql/10_stg_buildings.sql`, `staging.era_building_score` |
| Destinacion me `confidence < 0.5` | hiqet | `sql/10_stg_places.sql` |
| Destinacion jo shkollë/dyqan/transport | `grp IS NULL` → hiqet | `sql/10_stg_places.sql` |
| Destinacion > 300 m nga rruga | nuk i atribuohet asnjë nyje; raportohet në rakordim | `log_step` "destinations snapped to streets" |
| Segment rrugor i dyfishtë (u→v i përsëritur) | mbahet harku më i shpejtë (`groupby min`) | `features.mode_arcs` |
| Nyje të shkëputura nga rrjeti kryesor | përjashtohen nga `largest_component` para `snap` | `features.largest_component` |
| Pjerrësi absurde (> 25 %) nga çatitë/pemet në DEM | `grade_cap`, lëmim i profilit, lëmim 3×3 i rasterit | `staging.load_dem`, `smooth_profile` |
| `nodata` në DEM | mesatare e dritares, pa `NaN` në dalje | `staging.load_dem` |
| Vlera që mungon në pikësim (destinacion i paarritshëm) | pikë 0 për atë grup; `NULL` në tabelë | `sql/30_res_scores.sql` |
| Hyrje të pavlefshme në API | 422 (Pydantic) ose 400 (logjika), pa prekje të bazës | `interventions._clean`, `tests/test_api.py` |

### 4.3 Operacionet e përpunimit

- **Filtrimi**: pragu i konfidencës, madhësia e gjurmës, `min_buildings`, `confidence`, filtrat e
  panelit dhe të API-së.
- **Transformimi**: projeksion, H3, njësi metrike, shndërrimi i pjerrësisë në kohë (Tobler:
  `v = 6·exp(−3.5·|g+0.05|)` km/h; biçikleta: `v = 15/(1+12·g)` lart, `15·(1+6·|g|)` poshtë, e
  kufizuar në 4–25 km/h), kthimi i kohës në pikë lineare (plot pikë ≤ 5 min, zero ≥ 20 min).
- **Agregimi**: `count`, `sum`, `avg`, `quantile_cont(…, 0.9)`, window functions
  (`percent_rank`, `row_number`) në SQL.
- **Klasifikimi**: tipologjia me katër rregulla sipas radhës (`no_action` → `infill_connect` →
  `school_route_upgrade` → `retrofit_active_travel`), transparence e plotë në SQL.
- **Treguesit**: `walk_score`, `bike_score`, `priority_score`, `priority_rank`, `coverage_ratio`,
  `intersections_per_km2`, `p90_grade`, `old_stock_proxy`.

### 4.4 Ruajtja e rezultateve dhe demonstrimi

Rezultatet ruhen në `res.*`, eksportohen në `build/tables/*.csv` dhe `build/maps/*.html`, dhe
shërbehen nga `app.py` / `api.py`. Demonstrimi me të dhëna testuese bëhet me
`uv run python scripts/build_demo_db.py` (ndërton depon nga qyteti sintetik) ose
`uv run pytest tests` (të gjithë hapat).

---

## 5. API-të dhe integrimi i komponentëve (2.5)

`api.py` (FastAPI, dokumentim automatik në `/docs`). Formati: JSON; gabimet: `{"detail": "..."}`.

| Metoda | Rruga | Parametrat hyrës | Përgjigja | Qasja |
|---|---|---|---|---|
| GET | `/health` | — | `{"status":"ok","database":true}` | publike |
| GET | `/api/v1/summary` | — | treguesit kryesorë (heksagonë, mesatare, ndërtesa, destinacione) | publike |
| GET | `/api/v1/ranking` | `limit` 1–100 (20) | lista e prioriteteve | publike |
| GET | `/api/v1/hexagons` | `investment_type` (enum), `min_walk_score` 0–100, `max_school_min` 0–240, `limit` 1–1000, `offset` ≥ 0 | heksagonët e filtruar, të faqosur | publike |
| GET | `/api/v1/hexagons/{hex_id}` | `hex_id` | një heksagon ose 404 | publike |
| GET | `/api/v1/type-summary` | — | numrat për lloj investimi | publike |
| GET | `/api/v1/datasets` | — | manifesti i burimeve | publike |
| GET | `/api/v1/interventions` | `hex_id`, `status` | ndërhyrjet | publike |
| POST | `/api/v1/interventions` | JSON i detyrueshëm: `hex_id`, `title`, `intervention_type`, opsionale `status`, `estimated_cost_eur`, `notes` | 201 + rreshti i krijuar | `X-API-Key` |
| GET | `/api/v1/interventions/{id}` | `id` | rreshti ose 404 | publike |
| PUT | `/api/v1/interventions/{id}` | JSON i pjesshëm (vetëm fushat e dërguara) | 200 + rreshti i ndryshuar | `X-API-Key` |
| DELETE | `/api/v1/interventions/{id}` | `id` | 204 ose 404 | `X-API-Key` |

Trajtimi i gabimeve: 400 (rregull biznesi: heksagon i panjohur, fushë e pavlefshme), 401 (çelës i
munguar/i gabuar), 422 (validim i tipit/intervalit), 404 (burimi nuk ekziston), 503 (baza nuk
është ndërtuar / është e zënë / çelësi i shkrimit nuk është konfiguruar). Çdo gabim kthehet si JSON
me `detail` të lexueshëm; gjurmët e brendshme nuk ekspozohen.

Shembull:

```bash
curl -X POST http://localhost:8000/api/v1/interventions \
  -H "Content-Type: application/json" -H "X-API-Key: $PRISTINA_API_KEY" \
  -d '{"hex_id":"8928308280fffff","title":"Kalim i sigurt te shkolla","intervention_type":"school_route_upgrade","estimated_cost_eur":18000}'
```

---

## 6. Siguria dhe integriteti i të dhënave (2.6)

| Rreziku | Masa | Ku |
|---|---|---|
| SQL Injection | çdo pyetje me `?` dhe listë parametrash; asnjë f-string me vlera përdoruesi në API | `api.rows`, `interventions.*`; test `test_sql_injection_attempts_are_just_text` |
| Hyrje e pavlefshme | validim me Pydantic (tip, gjatësi, interval, enum) + validim biznesi në server (`_clean`, `_check_hex`) + `CHECK` në bazë | `api.InterventionIn/Update`, `interventions._clean`, `sql/32_res_app.sql` |
| Sekrete në kod | çelësi lexohet nga `os.getenv("PRISTINA_API_KEY")`; `.env` është në `.gitignore`, shembulli në `.env.example`; krahasimi me `secrets.compare_digest` | `api.require_key` |
| Autentikim / autorizim | lexim publik (roli viewer); shkrim vetëm me `X-API-Key` (roli editor); nëse çelësi s'është konfiguruar, shkrimi është i mbyllur (503) | `api.require_key` |
| Privilegje minimale | paneli dhe endpoint-et e leximit hapin DuckDB me `read_only=True`; lidhjet hapen dhe mbyllen për çdo kërkesë | `app.q`, `api.read_db` |
| Gabime të sigurta | `HTTPException` me mesazhe të kontrolluara; gabimet e DuckDB kthehen pa stivë | `api._connect`, `api.rows` |
| Integriteti referencial | FK `interventions.hex_id → app.hexagons.hex_id`; `app.hexagons` rifreskohet pa DROP (fshirje/insertim vetëm i çelësave të pareferuar), kështu FK mbetet e vlefshme pas çdo riekzekutimi | `sql/32_res_app.sql` |
| Gjurmueshmëria | hash SHA-256 i çdo burimi, `ref.reconciliation` për çdo rresht të hedhur, `ref.step_timings` | `extract.build_manifest`, `db.log_step` |

---

## 7. Performanca, shkallëzueshmëria, besueshmëria (2.7)

**Indekse** (`sql/33_res_indexes.sql`): `res.hex_scores(investment_type)`, `(priority_rank)`,
`(walk_score)`, `(primary_school_min)`, `app.interventions(hex_id)`, `stg.buildings(hex_id)`.

**Optimizime të zbatuara**

1. Rezultatet e pikësimit dhe renditjes para-llogariten një herë në `res.*` — paneli dhe API-ja
   lexojnë tabela të gatshme, jo pyetje të rënda mbi `feat.*`.
2. Të gjitha kërkesat e API-së janë të kufizuara me `LIMIT` (≤ 1000) dhe `OFFSET`; `res.ranking`
   është klasifikuar tashmë sipas `priority_rank`, kështu që `LIMIT 20` lexon 20 rreshta.
3. `extract` ruan rezultatin e eksportit OSM (Parquet) dhe nuk e përsërit pa `--force`.
4. Llogaritjet e tempove: një Dijkstra i vetëm i kundërt për çdo (mënyrë, grup destinacioni) në vend
   të një Dijkstra për heksagon (≈ 6 ekzekutime në vend të dhjetëra mijërave).
5. `staging.smooth_profile` përdor shumën kumulative (O(n) për rrugë) në vend të një cikli të
   brendshëm O(n·w).

**Matja**: `scripts/benchmark.py` ekzekuton 6 pyetje përfaqësuese (medianën e 15 matjeve) dhe
shkruan `build/reports/performance.md`, duke përfshirë krahasimin tabelë me indeks vs kopje pa
indeks dhe kohët e hapave nga `ref.step_timings` (të regjistruara nga `run_pipeline.py`).

**Pengesat e identifikuara**: (a) mostrimi i DEM në Python për qindra mijëra kulme — O(n) por me
kosto konstante të lartë; (b) Dijkstra në Python të pastër — O(E log V) për 6 ekzekutime, i
pranueshëm për qytetin, do të kërkonte një motor grafi për një vend të tërë; (c) DuckDB lejon një
shkrimtar të vetëm — paneli/API përdorin lidhje të shkurtra, pipeline-i ndalon klientët para
rigjenerimit.

**Kufijtë e shkallëzimit**: një nyje, një skedar DuckDB, pa replikim. Rritja në disa qytete ose
në të dhëna ditore do të kërkonte: ndarje të skedarit (partitioning sipas qytetit), një shërbim
baze si PostgreSQL/PostGIS për shkrim të njëkohshëm, dhe mbajtjen e pipeline-it si punë periodike
(orkestrim). API-ja është pa gjendje dhe mund të shkallëzohet horizontalisht për lexim.

---

## 8. Testimi dhe verifikimi i rezultateve (2.8)

Testet automatizohen me `pytest` (`uv run pytest tests` ose `pip install -e ".[dev]" && pytest`).
Workflow-i `.github/workflows/ci.yml` i ekzekuton në çdo push; të gjitha testet punojnë mbi qytetin
sintetik (asnjë shkarkim real i nevojshëm).

| Kategoria | Rasti (hyrje → pritshmëri) | Testi |
|---|---|---|
| Njësi — modeli i shpejtësisë | 100 m, −5 % → 1.0 min; 0 % → 1.15–1.25 min; +10 % më i ngadalshëm; shkallët ×2 | `test_walk_speed_follows_tobler` |
| Njësi — biçikleta | rrotull pingul 15 km/h; lart më i ngadalshëm; poshtë më i shpejtë; pjerrësi ekstreme mbetet > 0 | `test_bike_*`, `test_extreme_grades_stay_bounded` |
| Njësi — Dijkstra | varg linear 0–1–2–3 → `[3.5, 2.5, 1.5, 0.5]`; dy destinacione → më i shpejti; nyje e palidhur → `inf` | `test_time_to_nearest_*`, `test_unreachable_node_stays_infinite` |
| Njësi — grafi | komponenta më e madhe izolon ishullin; `snap` kthen −1/inf përtej pragut | `test_largest_component_*`, `test_snap_*` |
| Njësi — terreni | pjerrësi konstante ruhet pas lëmimit; era-proxy ∈ [0,1] | `test_smooth_profile_*`, `test_era_score_*` |
| Njësi — klasifikim | shkollë/dyqan/transport pranohen; `driving_school` dhe `cafe` përjashtohen | `test_classify_places_with_exclusions` |
| Raste kufitare — I/O | GeoParquet pa metadata `geo` lexohet (fallback WKB); tagjet OSM parsohen | `test_read_geoparquet_falls_back_*`, `test_parse_tags` |
| Integrim — pipeline | 1 200 ndërtesa, 7 destinacione, rakordim konsistent (`rows_in − rows_out = dropped ≥ 0`), pjerrësi më e madhe në veri, kohë në shkollë rritet me distancën, pikët 0–100, tipologjia ⊆ 4 lloje, skedarët dalës ekzistojnë, 2 CV, eksperimentet ndryshojnë rezultatin | `tests/test_pipeline.py` |
| Integrim — DB (CRUD + integritet) | Krijim/lexim/ndryshim/fshirje; heksagon i panjohur → `ValueError`; kosto negative/jo-e-numër → gabim; FK dhe CHECK zbatohen edhe me SQL të drejtpërdrejtë; teksti me `'` ruhet fjalë për fjalë | `tests/test_interventions.py` |
| Integrim — API | `/health`, `/summary`, `/ranking`, filtrat dhe 422 për parametra të pavlefshëm, 404, 401 pa/i gabuar çelës, 503 kur çelësi s'është konfiguruar, cikli CRUD 201→200→200→204→404, SQL injection si tekst | `tests/test_api.py` |
| Integrim — panel | skripti i plotë i `app.py` ekzekutohet mbi depon e ndërtuar pa gabime (Streamlit `AppTest`) dhe pa bazë shfaqet mesazhi i qartë | `tests/test_dashboard.py` |

**Gabime të identifikuara gjatë zhvillimit dhe trajtimi i tyre**

1. **Çatitë në DEM krijonin pjerrësi të rreme** → lëmim 3×3 i rasterit + lëmim i profilit ±25 m +
   kufizim ±25 %; pjerrësia raportohet si p90, jo si e vërtetë e saktë.
2. **`NaN` në përgjigjet JSON** (Starlette refuzon `NaN`) → `records()` i konverton vlerat e
   munguara në `null`.
3. **DuckDB: një shkrimtar i vetëm** → lidhje të shkurtra për çdo kërkesë, `read_only=True` për
   lexim, 503 i qartë kur baza është e zënë.
4. **Segmente paralele rrugore** (të njëjtat `u`,`v`) → mbahet harku më i shpejtë; pa këtë, Dijkstra
   mund të zgjidhte një segment gabim.
5. **Nyje të shkëputura (ujë/hendek)** → përjashtohen nga komponenta më e madhe para `sjoin_nearest`.
6. **Hyrja e geodata-ve me radhitje jo të garantuar** nga `sjoin_nearest` → rirenditje sipas indeksit
   të hyrjes dhe një përputhje për pikë.

---

## 9. Analitika, raportimi, vizualizimi, ML (2.9)

- **Raporte**: `build/reports/data_quality.md` (kontrolle + rakordim), `build/reports/performance.md`
  (matje), `build/tables/*.csv`.
- **Filtra dhe agregate**: panel-i ka filtra për lloj investimi, pikë minimale ecjeje dhe kohë
  maksimale drejt shkollës; agregimet (histogrami i pikëve, kurba e kohës drejt shkollës, pjerrësia)
  llogariten me SQL `GROUP BY` mbi `res.hex_scores`.
- **Vizualizim**: 4 harta H3 (pydeck: ecja, tipologjia, shkolla, terreni) me legjendë; grafikë
  altair; tabela me formate (ProgressColumn për pikët); tregues KPI.
- **Interpretimi i rezultateve**: pikë e ulët = "vështirë për t'u arritur me këmbë/biçikletë për
  shkak të terrenit dhe rrjetit", jo "e rrezikshme" ose "e papëlqyer". Sistemi është mjet skanimi,
  jo zëvendësim i vizitës në terren.
- **Kufizimet e analizës**: pa trafik, siguri, gjendje trotuare/trase, mbipopullim autobusësh,
  preferenca banorësh; censusi është i nivelit të komunës; era-proxy është supozim i shënuar në
  `config.yaml`.
- **Machine Learning**: `modeling.py` parashikon `walk_score` nga struktura (pjerrësi, dendësi,
  mbulim, kate) me Ridge dhe HistGradientBoosting, duke krahasuar R² me `KFold` të rastësishëm dhe
  `GroupKFold` hapësinor (qelizë prind H3). Dallimi mes tyre tregon pseudokorrelacion hapësinor;
  mbetjet flasin për heksagonët "më të këqinj se sa shpjegon struktura". Tipologjia mbetet me rregulla,
  sepse mungon një kolonë e pavarur e "përgjigjes së saktë".

---

## 10. Vendosja, konfigurimi, automatizimi (2.10)

### 10.1 Struktura e kodit

```
config.yaml              të gjitha rrugët, pragjet, supozimet (ASSUMPTION)
run_pipeline.py          orkestrimi i hapave (extract → … → validate, experiments, all)
app.py                   panel Streamlit
api.py                   API FastAPI
sql/10_*, 2?_*, 3?_*     SQL i numëruar: staging, features, scores, app schema, indexes
src/pristina_active_travel/
    config.py db.py geo.py extract.py staging.py features.py scoring.py
    modeling.py maps.py validate.py experiments.py interventions.py
scripts/                 check_data.py save_boundary.py build_demo_db.py benchmark.py interventions_demo.py
tests/                   make_synthetic_data.py conftest.py test_core.py test_pipeline.py test_interventions.py test_api.py test_dashboard.py
docs/                    DOKUMENTACIONI.md (ky dokument), PREZANTIMI.md
Dockerfile docker-compose.yml .env.example .github/workflows/ci.yml
```

### 10.2 Teknologjitë dhe versionet

| Teknologji | Versioni minimal | Roli |
|---|---|---|
| Python | 3.11+ (3.12 në Docker/CI) | gjuhë |
| DuckDB | ≥ 1.1 | depo analitike + SQL |
| pandas | ≥ 2.0 | tabela në kufirin Python ↔ DuckDB |
| geopandas / shapely / pyproj / pyogrio | ≥ 1.0 / 2.0 / 3.6 / 0.9 | vektor, projeksion, I/O |
| rasterio | ≥ 1.3 | GeoTIFF (DEM) |
| h3 | ≥ 4.0 | indeksim heksagonal |
| pyarrow | ≥ 15 | Parquet |
| scikit-learn | ≥ 1.4 | modele + CV |
| Streamlit / altair / pydeck | ≥ 1.50 / 5 / 0.9 | panel, grafikë, harta |
| FastAPI / uvicorn | ≥ 0.115 / 0.30 | API REST |
| pytest / httpx | ≥ 8 / 0.27 | testim |
| Docker, GitHub Actions | — | mjedis + CI |

(U hoqën `numpy` dhe `scipy`: llogaritjet bëhen në DuckDB SQL, pandas/geopandas dhe Python të pastër.)

### 10.3 Ekzekutimi

```bash
uv sync                                   # ose: pip install -e ".[dev]"
uv run python scripts/check_data.py
uv run python scripts/save_boundary.py
uv run python run_pipeline.py all
uv run streamlit run app.py               # http://localhost:8501
uv run uvicorn api:app --port 8000        # http://localhost:8000/docs
uv run pytest tests
uv run python scripts/benchmark.py
uv run python scripts/build_demo_db.py    # depo demo nga qyteti sintetik, pa të dhëna reale
```

Docker: `docker compose up` ndërton imazhin (gjatë ndërtimit ekzekutohet `pytest tests` dhe krijohet depo
demo nga qyteti sintetik), pastaj ngre panelin (8501) + API-në (8000) me `PRISTINA_API_KEY` nga
mjedisi. Të dhënat reale: ekzekuto pipeline-in në host dhe monto `build/` mbi `/app/build`.

Git: `main` është dega kryesore; CI (`.github/workflows/ci.yml`) instalon paketën dhe ekzekuton
`pytest tests` në çdo push/PR.

---

## 11. Kufizimet dhe puna e mëtejshme

- Era-proxy është supozim (OSM i Kosovës nuk ka `building:age`); pjesa e censusit vihet në
  `config.yaml` kur përgatitet `tab_4_13_pristina.csv`.
- Koha e udhëtimit mat ecje/biçikletë mbi rrjetin e OSM — trotuaret dhe kalimet nuk modelohen.
- Përbërja e dyqaneve/shkollave varet nga mbulimi i Overture/OSM (fallback OSM `amenity=school`).
- Hapësira e zgjerimit: isochrone reale (jo vetëm H3 centroid), përdorim i popullsisë sipas
  ndërtesave, panele krahasuese mes eksperimenteve.
