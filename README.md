<h1 align="center">Dental screening</h1>

<p align="center">
  Photograph your teeth, get a screening result with a heatmap of what the model looked at, an urgency level, general care tips and dentists nearby.
</p>

<p align="center">
  <img alt="python" src="https://img.shields.io/badge/python-3.13-14110F?style=flat-square&labelColor=C8452B">
  <img alt="fastapi" src="https://img.shields.io/badge/backend-FastAPI-14110F?style=flat-square&labelColor=C8452B">
  <img alt="react" src="https://img.shields.io/badge/frontend-React%20%2B%20TS-14110F?style=flat-square&labelColor=C8452B">
  <img alt="pytorch" src="https://img.shields.io/badge/model-MobileNetV2-14110F?style=flat-square&labelColor=C8452B">
  <img alt="status" src="https://img.shields.io/badge/status-test%20deployment-14110F?style=flat-square&labelColor=9C8F78">
</p>

If the person chooses, their photo helps the model improve, through a reviewed, controlled loop.

**It is a screening aid, not a diagnosis.** It is for the general public, not dentists. Read [Known limits](#known-limits-read-this) before showing it to anyone.

> **Status: a test deployment, not production.** It began as a deep learning course project (the original notebook is not part of this repo). Legal text is DRAFT and skipped for now, the care advice wording was approved by a dentist on 2026-10-21 (reviewer name not yet recorded), hosting is on hold, and the golden set is a dev set. See [What is still open](#what-is-still-open).

**Jump to:** [What it does](#what-it-does) · [Quick start](#quick-start) · [How it is put together](#how-it-is-put-together) · [API](#api) · [Known limits](#known-limits-read-this) · [Tests](#tests)

## What it does

1. Landing, then a consent step (18+, screening aid, "analysed and not stored", and one separate optional box to keep the photo).
2. Take or upload a photo. It is downscaled in the browser (1280px, JPEG 0.85) before upload.
3. A red-flag question (swelling, fever, trouble swallowing or breathing, severe pain). A "yes" forces an urgent-care message whatever the model says.
4. Result: "possible signs of ...", model confidence, urgency (`routine`, `soon`, `urgent`), heatmap, other possibilities, general care tips. If the model is unsure or the photo is bad, there is no finding, just why and how to retake.
5. Dentists near you (browser location, or a typed city or pincode, or skip). Results come from OpenStreetMap or Google, never ranked or recommended.
6. Optional: keep the photo to help improve the model. You get a deletion code and can delete any time at `/delete-my-data`.

`urgent` only ever comes from the red-flag answer, never from the model alone. The copy never says "diagnosis" (except to say it is not one) or "you have"; tests enforce that.

## Quick start

Needs Python 3.13, Node 20+, and the checkpoint in `ml/artifacts/` (already in the repo).

```bash
make setup           # backend and frontend dependencies
make dev             # API on :8000, web app on :5173 (open on a phone: http://<computer-ip>:5173)
make test            # backend and frontend tests and the production build
make e2e             # browser tests at 360px and 1280px, with accessibility checks
make e2e-csp         # builds the app, serves it from the API, proves the Content-Security-Policy in a browser
```

Settings are environment variables; every one is listed, with comments, in [.env.example](.env.example). The reviewer page is off until `REVIEWER_PASSWORD` is set.

## Deploying

For a real deployment, follow [docs/deploy.md](docs/deploy.md): one Docker image (CPU-only), `docker compose up`, a TLS reverse proxy in front, and a daily retention job. Docker is not installed on the development machine, so the Dockerfile and compose file have been checked by tests of their key properties but **not built yet**.

## What is in this repo (and what is not)

In: the FastAPI backend, the React frontend, the model code and the trained checkpoint (`ml/artifacts/mobilenetv2_dental.pt`, 8.7 MB), the learning loop, the dev golden set manifest, tests, Docker files and all docs.

Not in: the training dataset (about 12,000 photos from a public Kaggle dental dataset, not redistributed here), any user photos, databases, secrets or `.env` files, other retrained model versions (only the promoted one ships, in `ml/artifacts/versions/`), and screenshots made from dataset photos. To retrain or seed the dev golden set you must download the dataset yourself and point `--data-root` at it, for example `python -m ml.retrain --data-root "ANN data"`.

The five classes (calculus, caries, discoloration, gingivitis, ulcer) are read from the checkpoint, never hardcoded.

## How it is put together

```
frontend/   Vite + React + TypeScript, Tailwind as a utility layer, react-i18next, TanStack Query. Self-hosted fonts, no third parties.
backend/    FastAPI. app/ (routes, consent and storage, clinics, reviewer, monitor, security), tests/
ml/         model, preprocessing, Grad-CAM (shared by API and tests) and the learning loop: golden set, manifest, retrain, gate, registry
docs/       learning-loop.md, deploy.md, PLACEHOLDERS.md, specs and notes
scripts/    placeholders.py (the to-do list), seed_dev_golden.py
```

- **Model:** MobileNetV2, fine-tuned (course notebook). Classes always come from the checkpoint, never hardcoded.
- **Serving:** CPU only. A 1280px phone photo goes to a result in about 0.3 s on a laptop (a test asserts under 5 s).
- **Privacy by default:** nothing is stored unless the user opts in. Kept photos are re-encoded (no EXIF or GPS), stored under a random id with no IP, location or user agent, and deletable with a code. Location and typed places are never stored or logged. Details in [docs/stage1-README.md](docs/stage1-README.md) and the privacy page.
- **Learning loop:** opt-in photos, human review, manifest, retrain, a frozen golden set, a gate, then a manual promotion. The model never updates itself. See [docs/learning-loop.md](docs/learning-loop.md).
- **Hardening:** a rate limit on every route, security headers and a strict Content-Security-Policy on every response, CORS locked to the named origin, trusted hosts, structured logs with no personal data, and startup checks that refuse weak production settings. See [docs/deploy.md](docs/deploy.md).

## API

All routes are rate limited and return the security headers, including errors. The client address comes from `client_ip`, which trusts `X-Forwarded-For` only when `TRUST_PROXY=true`.

| Route | What it does |
|---|---|
| `GET /api/health` | liveness, and which model version is serving |
| `GET /api/policy-version` | current policy version the consent screen records |
| `POST /api/consent` | records consent (policy version, purposes, timestamp). No names, emails or accounts |
| `POST /api/analyze` | the screening call: photo in, finding, model confidence, heatmap, urgency, tips out. Stores the photo only if `contribute` is true |
| `POST /api/clinics` | nearby dentists through the `ClinicProvider` (OpenStreetMap or Google) |
| `POST /api/geocode` | typed city or pincode to coordinates. Never stored or logged |
| `POST /api/data/delete` | deletes everything under a deletion code and leaves only a tombstone |
| `/api/reviewer/*` | login, logout, queue, photo, review and overview for the protected reviewer page. Off until `REVIEWER_PASSWORD` is set |

## Configuration

Every setting is an environment variable and is listed with comments in [.env.example](.env.example); a test fails if one is missing there. Main groups:

- **Model and thresholds:** `MODEL_PATH`, `ACTIVE_MODEL`, `MODEL_REGISTRY_DIR`, `MIN_CONFIDENCE`, `MIN_MARGIN`, the `QUALITY_*` limits.
- **Security:** `ENVIRONMENT`, `ALLOWED_ORIGINS`, `ALLOWED_HOSTS`, `TRUST_PROXY`, the rate limits, `REVIEWER_PASSWORD`, `SESSION_SECRET`, `COOKIE_SECURE`. `ENVIRONMENT=production` turns weak values into startup errors.
- **Storage and privacy:** `DATA_DIR`, `DATABASE_URL`, `STORAGE_BACKEND` (local or S3), `RETENTION_MONTHS`, `POLICY_VERSION`.
- **Clinics:** `CLINIC_PROVIDER`, `CLINIC_RADIUS_M`, `GOOGLE_PLACES_API_KEY`, `OVERPASS_URL`, `GEOCODE_URL`.
- **Learning loop:** `REVIEWERS_REQUIRED`, `RETRAIN_MIN_NEW`, `RETRAIN_MAX_AGE_DAYS`, `GATE_MAX_RECALL_DROP`, `DRIFT_THRESHOLD`, `GOLDEN_DIR`.

The model in use is chosen by `ACTIVE_MODEL`, then the pointer file `ml/artifacts/active_model.json`, then the built-in baseline.

## Rules this project keeps

- No photo is stored unless the separate, unticked-by-default "keep my photo" box is ticked. Otherwise it lives in memory for the one request.
- Images and coordinates are never logged. Logs only use the fields in `backend/app/logs.py`. Run uvicorn with `--no-access-log`.
- No analytics, trackers, or third-party fonts and scripts. The strict CSP allows only our own origin.
- Never train on unreviewed photos or on the model's own predictions. Never auto-promote a model.
- Legal text stays marked `DRAFT, needs legal review`, with `[[PLACEHOLDER]]` for anything the owner must supply.

## Known limits (read this)

These are the reasons the learning loop exists, and they are real:

- **It cannot say your teeth are healthy.** The model in service has no healthy class, so it always picks one of five conditions. A combined eight-class model (with healthy, missing teeth and not-a-tooth-photo) was trained and **not shipped**, because its healthy answer was unreliable: see [docs/multi-dataset.md](docs/multi-dataset.md).
- **A non-tooth photo can still get a confident-looking finding.** There is no "this is not teeth" rejection in the current model. The image-quality gate catches blur, darkness, glare and size, not content. In a small check (7 non-tooth images: two charts, a gradient, a flat colour, blurred noise, a checkerboard and a small image), 5 were stopped by the quality gate, but a pie chart got "ulcer, 0.64" and a checkerboard got "discoloration, 0.95". **Remaining risk:** anyone can get a condition claim from a photo that is not teeth until a model with `healthy` and `not_a_teeth_photo` classes is trained and promoted. The code and screens for both classes exist and are tested; the model is not trained on them yet because there are no reviewed photos of either.
- **Calculus is the weakest class.** A real calculus photo was shown as "tooth decay, 100%". Cause: the course notebook's duplicate grouping discarded most calculus and gingivitis photos, leaving 91 distinct calculus pictures, and the dataset files many of the same pictures under both calculus and gingivitis. A better-trained model, `mobilenetv2-imagenet-r20261021-4d5038`, was promoted by the owner on 2026-10-21 (gate verdict was `recommend` on a dev set, promoted with an override). It still mixes tartar up with gum inflammation, so results for those two carry a "Worth knowing" note. See [docs/model-comparison.md](docs/model-comparison.md) for the numbers and caveats.
- **Trained on web and hospital photos, not phone photos**, so it may do worse on a phone.
- **Surface only.** It cannot see between teeth, bone loss or roots.
- **No patient-level split** in the original training data, so the course notebook's scores are optimistic.
- **Confidence is not probability.** The loss was class weighted. The UI says "model confidence" and never "chance you have".
- **Thresholds are placeholders** (`MIN_CONFIDENCE` 0.60, `MIN_MARGIN` 0.15, the quality limits) and need tuning on real phone photos.

## What is still open

Only the owner can supply these; each is tracked in [docs/PLACEHOLDERS.md](docs/PLACEHOLDERS.md) (regenerate with `python scripts/placeholders.py`):

- Contact and grievance emails, retention period (24 months is a placeholder), hosting region, domain, who the reviewers are, a dentist to review the advice and the labels, an optional Google key, a Hindi translation.
- **Legal review.** Every policy file is marked `DRAFT, needs legal review`. The DPDP Act points listed there come from secondary sources and are unverified.
- **A real golden set.** `ml/golden/` is empty. Until it holds dentist-labelled phone photos, the gate has no real yardstick. `ml/golden-dev/` is a dev set sampled from the dataset (not dentist-labelled, not phone photos, possible overlap with the original training data), kept apart so it can never mix into the real one. Use it with `GOLDEN_DIR=ml/golden-dev`.
- **More training data.** Eight datasets are configured in `ml/datasets.json` (licences, caps and per-dataset scores in the report). The combined model did not beat the current one, so nothing changed in service. To try again: `python -m ml.retrain --datasets --from-imagenet --head-epochs 5 --epochs 12`. Raw data lives in `external-datasets/` (git-ignored; sources and licences are in `docs/multi-dataset.md`).
- **Model in service.** `mobilenetv2-imagenet-r20261021-4d5038` has been promoted (owner decision, gate override on a dev set) and ships in `ml/artifacts/versions/`, with the pointer in `ml/artifacts/active_model.json`. To go back to the original model: `python -m ml.registry rollback`, or set `ACTIVE_MODEL`.
- The care advice (`backend/app/content/advice.json`) was approved by a dentist on 2026-10-21 (the missing-teeth entry on 2026-10-28); the reviewer's name still needs recording. The app shows "Wording reviewed by a dentist" only while the advice text matches what was approved (a hash check). Any edit brings the draft label back until it is re-reviewed and re-stamped with `python -m backend.app.advice_review --stamp`. A future Hindi wording needs its own review.
- **On hold on purpose (test deployment, presented to a teacher):** legal review of the policy text, and hosting (domain, region, TLS, S3).

## Tests

`cd backend && python -m pytest` (about 2 minutes: the retraining tests really train a small model), `cd frontend && npm test`, `make e2e`, `make e2e-csp`. Together they cover: notebook parity (1e-4), the quality gate, every upload failure, nothing stored without opt-in, EXIF and GPS stripping, deletion codes, retention, every clinic provider against mocked responses, the manifest and gate rules, rollback, drift flags, security headers on every route and error, a rate limit on every route, a Content-Security-Policy that holds in a real browser, accessibility (axe) on every page at 360px and 1280px, and the copy rules.

## License

[[PLACEHOLDER]] The owner has not chosen a license. Until one is added, all rights are reserved. The training dataset has its own license and is not part of this repo.
