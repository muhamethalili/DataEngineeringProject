# Prezantimi i projektit — skica e slide-ve

Kohëzgjatja e sugjeruar: 10–12 minuta prezantim + mbrojtje praktike. Çdo slide me *demo* duhet të
shfaqet drejtpërdrejt në ekran (panel + API), jo me pamje të ruajtura.

## 1. Titulli
Pristina Active Travel — Sistem i procesimit të të dhënave për prioritizimin e investimeve në ecje
dhe çiklizëm. Emrat e anëtarëve të grupit, lënda, data.

## 2. Problemi
- Komuna duhet të dijë ku të investojë në trotuare/kalime/rrugë me biçikletë.
- Terreni (kodrat) dhe struktura e rrjetit ndikojnë drejtpërdrejt në arritshmërinë.
- Pa të dhëna, renditja e lagjeve është opinion.

## 3. Objektivi dhe zgjidhja në një fjali
Nga të dhëna të hapura (OSM, Overture, Copernicus DEM, Census 2024) në një listë të bazuar në të
dhëna: pikë arritshmërie për çdo heksagon H3, tipologji investimi, renditje prioriteti, panel + API.

## 4. Arkitektura (diagrami nga `docs/DOKUMENTACIONI.md` §2)
- Shtresa e paraqitjes: Streamlit (vetëm lexim).
- Shtresa e shërbimeve: pipeline-i (extract → staging → features → scoring → modeling → validate),
  FastAPI + `interventions.py`.
- Shtresa e të dhënave: `pristina.duckdb` (ref, stg, feat, res, app) + `data/raw` i pandryshuar.
- Pse DuckDB e jo Spark: vëllimi < 1 GB, batch, një nyje, SQL analitik i plotë; arsyetimi teknik.

## 5. Modeli i të dhënave
- Tabela e entiteteve dhe çelësave (nga §3.2): `stg.buildings/places/road_nodes/road_edges/hexes`
  → `feat.hex_features` (një rresht për heksagon) → `res.hex_scores`.
- Integriteti: PK/FK/CHECK në `app.interventions`, rakordim i çdo rreshti të hedhur.

## 6. Procesimi (rrjedha e të dhënave, me ekran)
- Hapi 1: manifest me SHA-256.
- Hapi 2: prerja, UTM 34N, H3, DEM i lëmuar, pjerrësia ("çati ≠ rrugë" → lëmim ±25 m).
- Hapi 3: shpejtësia sipas pjerrësisë (Tobler për ecje; model i dokumentuar për biçikletë),
  Dijkstra i kundërt, agregimet.
- Hapi 4: pikët 0–100, tipologjia me 4 rregulla, prioritet = nevoja × popullsia × era.
- Hapi 5: modelet (Ridge, Gradient Boosting) me CV të rastësishëm vs hapësinor.

## 7. Demo (drejtpërdrejt)
1. `uv run python run_pipeline.py all` ose depo demo (`scripts/build_demo_db.py`) → hapat dhe kohët.
2. Paneli: KPI, filtra, renditja, harta e tipologjisë, tabi "Model", tabi "Data quality".
3. API: `GET /api/v1/ranking?limit=5`, `POST /api/v1/interventions` me çelës, `GET`, `PUT`,
   `DELETE`, gabimet (401 pa çelës, 422 hyrje e pavlefshme).
4. `uv run pytest tests -q` (ose ekrani i GitHub Actions) dhe `scripts/benchmark.py`.

## 8. Rezultatet
- Numrat nga ekzekutimi i fundit: heksagonë të pikësuar, shpërndarja e 4 tipave, top-20.
- Harta: dallimi mes zonës së sheshtë dhe kodrave.
- Eksperimentet e ndjeshmërisë (`build/tables/experiments.csv`): sa lëviz top-20 kur ndryshon
  rezolucioni, pesha e era-s, mënyra bike, min_buildings.

## 9. Siguria dhe performanca
- Pyetje të parametrizuara, validim Pydantic + biznes + CHECK, sekrete në mjedis, API-Key për
  shkrim, lidhje read-only për panelin.
- Indekse, LIMIT/OFFSET, tabela të para-llogaritura, matjet e `benchmark.py` dhe `ref.step_timings`.

## 10. Testimi
- Raste njësi, integrimi (pipeline sintetik), CRUD + kufizime DB, API (401/404/422/400/503),
  injection si tekst. CI në GitHub Actions në çdo push.

## 11. Kufizimet dhe puna e mëtejme
- Era-proxy është supozim; censusi është në nivel komune.
- Pa trafik/siguri/gjendje trotuare; "vështirë për t'u arritur" ≠ "e rrezikshme".
- Hapi tjetër: isochrone reale, popullsi sipas ndërtesave, më shumë qytete.

## 12. Pyetje të mundshme dhe përgjigje të shkurtra
- **Pse DuckDB?** SQL analitik in-process, lexon Parquet, një skedar, zero administrim; të dhënat
  nuk kërkojnë Spark.
- **Pse H3 dhe jo rrjeta katrore?** qeliza me fqinjë të barabartë në të gjitha drejtimet, nesting
  prindëror për CV hapësinore, funksion i drejtpërdrejtë lat/lng → ID.
- **Pse nuk mjafton censusi?** është agregat në nivel komune — i njëjti numër për çdo heksagon.
- **Si siguroheni nga SQL Injection?** çdo vlerë kalon si parametër `?`; test i veçantë me `' OR 1=1 --`.
- **Kufiri i shkallëzimit?** një shkrimtar DuckDB; për disa qytete/streaming duhet bazë me shkrim të
  njëkohshëm dhe orkestrim periodik.
- **Çfarë do të ndryshonit me një ditë më shumë?** popullsia sipas ndërtesave dhe isochrone reale.
