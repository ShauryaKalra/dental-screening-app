# Dental Screening, Stage 1 (API + web frontend)

A screening aid, not a diagnosis. Wraps `ml/artifacts/mobilenetv2_dental.pt` (the fine-tuned MobileNetV2 from the course notebook).

```
ml/         model.py  preprocess.py  gradcam.py  artifacts/      architecture, preprocessing and Grad-CAM, shared by the API and tests
backend/    app/main.py  app/quality.py  app/content/advice.json  tests/    FastAPI service
frontend/   Vite + React + TypeScript + Tailwind + react-i18next
```

## Run

One command (API on :8000, web app on :5173, Ctrl+C stops both): `./run.sh` or `make dev`. Other targets: `make setup`, `make test`, `make lint`.

```
# backend (from the repo root)
pip install -r backend/requirements-dev.txt
python -m uvicorn backend.app.main:app --port 8000
cd backend && python -m pytest

# frontend (needs Node 20+)
cd frontend && npm install && npm run dev      # http://localhost:5173, /api is proxied to :8000
npm test && npm run build
```

To open it on a phone on the same Wi-Fi: `npm run dev -- --host`, then use `http://<computer-ip>:5173`. Note that some phone browsers only allow camera capture on HTTPS pages; gallery upload always works.

Configuration (environment variables): `MODEL_PATH`, `MODEL_VERSION`, `MIN_CONFIDENCE` (0.60), `MIN_MARGIN` (0.15), `QUALITY_MIN_SIDE` (128), `QUALITY_BLUR_MIN` (40), `QUALITY_DARK_MAX` (50), `QUALITY_BRIGHT_MIN` (215), `ALLOWED_ORIGINS` (`http://localhost:5173`), `MAX_UPLOAD_BYTES` (8 MB), `RATE_LIMIT_PER_MIN` (20). Frontend: `VITE_API_BASE`.

## Privacy, consent and kept photos (phase 4)
By default nothing about a visit is stored. A photo is decoded from memory and discarded, starlette's upload spool is raised above the size cap so nothing rolls to a temp file, and logs hold only request id, status, latency and model version.

A photo is kept only when **both** are true: the request has `contribute=true`, and `consent_id` points to a live consent record (not withdrawn) that includes the `model_improvement` purpose. Anything else stores nothing, and a storage failure never breaks the result.
- `POST /api/consent` `{policy_version, purposes}` records the policy version, purposes and a timestamp (purposes must include `analysis`; `model_improvement` is the optional opt-in). No name, email, IP or account. Returns `consent_id`.
- Kept photos are re-encoded from decoded pixels, so EXIF and GPS are gone, and are saved under a random id with the prediction, model version, quality flags and consent id. No IP, location or user agent. Kept for `ok`, `inconclusive` and `poor_quality` outcomes alike, so the deletion code is shown on the result and on the retake screens.
- The response carries `deletion_code` (16 characters, 80 bits) only when a photo was kept. Only its SHA-256 is stored.
- `POST /api/data/delete` `{code}` deletes the photo and its row, leaves a tombstone (id and reason only, so a retrain can exclude it), and withdraws the consent. Every other photo given under that consent is removed too and the consent cannot be reused. Limited to 5 attempts a minute (`DELETE_RATE_LIMIT_PER_MIN`).
- Retention: `python -m backend.app.retention` deletes photos older than `RETENTION_MONTHS` (24 until confirmed). It must be scheduled (cron or similar); the policy promises automatic deletion.
- Storage is behind an interface: `STORAGE_BACKEND=local` (folder under `DATA_DIR`, owner-only files) or `s3` (`S3_BUCKET`, optional `S3_ENDPOINT_URL`, `S3_REGION`, `S3_KMS_KEY_ID`; objects are written with server-side encryption). The database is SQLite in dev (`DATABASE_URL` for Postgres), with the schema managed by Alembic (`backend/app/migrations`). The app runs `alembic upgrade head` at startup.
- Policy text is in `frontend/src/content/privacy.en.json`, marked `DRAFT, needs legal review`, with `[[PLACEHOLDER: ...]]` for each blank. The list of everything you must supply is `docs/PLACEHOLDERS.md` (regenerate with `python scripts/placeholders.py`).
- Pages: `/privacy`, `/about`, `/delete-my-data`. A production host must serve `index.html` for these paths (single-page app fallback).

## Nearby clinics (phase 3)
`POST /api/clinics` with a JSON body `{lat, lng, radius_m, limit}` (not GET, so coordinates never sit in a URL or access log). `POST /api/geocode` with `{query}` turns a typed city or pincode into coordinates through Nominatim, called from the server so the visitor's IP is not shared.
- Providers sit behind `ClinicProvider` (`backend/app/clinics/`): `GooglePlacesProvider` (Places API New, `dentist`, field mask in `google.py`), `OverpassProvider` (OpenStreetMap, with `NominatimProvider` as a backup when Overpass fails, see `fallback.py`), `MapsLinkProvider` (a link only). `CLINIC_PROVIDER` is `auto` (Google if `GOOGLE_PLACES_API_KEY` is set, otherwise OpenStreetMap), `google`, `overpass` or `maps_link`. With no keys it works. If the directory is down the answer is still 200 with a maps link and `message: provider_down`.
- Radius starts at 5 km and widens to 10 then 25 km while there are fewer than 3 results. Results are sorted by distance. Messages come back as codes (`none_found`, `provider_down`, `link_only`) that the frontend translates.
- Coordinates are rounded to 3 decimals on the client and again on the server. They are never stored or logged, and httpx request logging is turned down because it prints URLs. Results are cached in memory for 10 minutes (`CLINIC_CACHE_TTL_S`), keyed by the rounded coordinates. Google results are never cached, because Google's terms restrict keeping Places content.
- Google costs: the field mask asks for phone, website, rating and opening hours, which bill at a higher tier than name and address. Trim `FIELD_MASK` to spend less. The rating is labelled "Google rating", and the result footer names the provider and says no clinic is recommended or paid to rank.
- The map was removed: its tiles made the visitor's browser contact OpenStreetMap, which breaks the no-third-party promise. The list and directions links remain.
- Overpass's public servers are often slow or unreachable. The app then retries the search on Nominatim (same OpenStreetMap data, so the coordinates go to that server too). Only if both fail do you get `provider_down` and the maps link. You can also run your own instance and set `OVERPASS_URL`. OpenStreetMap coverage in India is thin.

## API notes (differences from the spec text)
- `advice` also carries `sections` (`about`, `at_home`, `avoid`, `see_dentist`); `tips` is the `at_home` list.
- `quality.issues` is a list of `{code, message}` (the code lets the frontend translate).
- For `poor_quality`, `predictions` is empty because the model is not run.
- If `red_flag` is true, `urgency` is `urgent` and `advice` carries the urgent-care message even when the status is `inconclusive` or `poor_quality`; this follows the safety rule that red flags always trigger the urgent message.
- The heatmap is a transparent RGBA layer (224x224, stretched over the photo by the frontend), so the opacity slider is a plain CSS opacity.

## Known limitations (honest list)
- **Non-tooth photos can still get a confident answer.** There is no healthy class and no out-of-distribution check until Stage 2. In a quick check, a flower photo returned "possible tartar buildup" at 69% confidence (status `ok`) at the default thresholds. The image-quality gate only catches blur, darkness and size, not content.
- Confidence is softmax output from a class-weighted loss, not a calibrated probability. The UI says so.
- The `MIN_CONFIDENCE`, `MIN_MARGIN` and quality thresholds are placeholders. The blur threshold was picked from the training photos (about the 10th percentile), which are web and hospital images, not phone photos; re-tune on real phone photos.
- Metrics from the notebook are optimistic (no patient-level split, mixed web/hospital images).
- `advice.json` and the locale wording are DRAFT until a dental professional reviews them.
- The rate limiter is in-memory and per process; behind a proxy it needs the real client IP.

## Learning loop (phase 5)
See [learning-loop.md](learning-loop.md) for the flow, commands and guards. Added: `/reviewer`, `ml/` (labels, data, golden, build_manifest, retrain, gate, registry), `backend/app/monitor.py`, tables `reviews`, `manifests`, `model_versions`, `monitor_counts`, and settings `REVIEWER_PASSWORD`, `SESSION_SECRET`, `COOKIE_SECURE`, `REVIEWERS_REQUIRED`, `RETRAIN_MIN_NEW`, `RETRAIN_MAX_AGE_DAYS`, `GATE_MAX_RECALL_DROP`, `DRIFT_THRESHOLD`, `ACTIVE_MODEL`, `MODEL_REGISTRY_DIR`.
- Each analysis adds one to an anonymous daily counter (model version, outcome, top class, confidence tenth). No per-request rows. The privacy policy says so.
- scikit-learn is not used anywhere in the app or the loop (it also does not load in the current conda env), so retraining uses small numpy versions of the split and macro-F1.
