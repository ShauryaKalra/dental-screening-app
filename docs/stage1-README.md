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

Configuration (environment variables): `MODEL_PATH`, `MODEL_VERSION`, `MIN_CONFIDENCE` (0.60), `MIN_MARGIN` (0.15), `QUALITY_MIN_SIDE` (224), `QUALITY_BLUR_MIN` (40), `QUALITY_DARK_MAX` (50), `QUALITY_BRIGHT_MIN` (215), `ALLOWED_ORIGINS` (`http://localhost:5173`), `MAX_UPLOAD_BYTES` (8 MB), `RATE_LIMIT_PER_MIN` (20). Frontend: `VITE_API_BASE`.

## Privacy
Uploads are decoded from memory and discarded. Starlette's in-memory upload limit is raised above the 8 MB cap, oversized bodies are rejected on `Content-Length` before parsing, and a test fails if any upload rolls over to a temp file. Logs contain only request id, status, latency and model version.

## Nearby clinics
`GET /api/nearby-clinics?lat=&lng=&radius_m=` (radius 500-20000, default 5000, `CLINIC_RADIUS_M`) queries OpenStreetMap's Overpass API for `amenity=dentist` / `healthcare=dentist` and returns names, addresses, distance, coordinates, phone/website where mapped, plus a Google Maps search link. If Overpass is down the response is still 200 with `source: "fallback"`, no clinics, and the link. Google Places is not implemented.
- The frontend asks for the browser location only when the user taps the button, and handles denied, unavailable, timeout and unsupported cases.
- Privacy: coordinates are rounded to about 110 m before being sent to Overpass, are not stored, and are kept out of the app's logs. uvicorn's access log would print the query string, so `run.sh` starts it with `--no-access-log`; do the same in any deployment.
- The map loads tiles from tile.openstreetmap.org, so the user's browser contacts OpenStreetMap when results are shown. The UI says so.
- OpenStreetMap coverage is uneven (7 clinics within 5 km of central Delhi in a live check), so the Google Maps link is always offered too.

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
