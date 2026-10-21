# Dental screening

A web app where someone photographs their teeth and gets a screening result: what the model noticed, a heatmap of where it looked, how urgent it seems, and general care tips. It then points to dentists nearby. If the person chooses, their photo helps the model improve, through a reviewed, controlled loop.

**It is a screening aid, not a diagnosis.** It is for the general public, not dentists. Read [Known limits](#known-limits-read-this) before showing it to anyone.

> **Status: a test deployment, not production.** It began as a deep learning course project (the notebook is `dental_cnn_classification.ipynb`, frozen). Legal text is DRAFT, the care advice has not been reviewed by a dentist, and the golden set is a dev set. See [What is still open](#what-is-still-open).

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

## Known limits (read this)

These are the reasons the learning loop exists, and they are real:

- **It cannot say your teeth are healthy.** The model has no healthy class, so it always picks one of five conditions.
- **A non-tooth photo can still get a confident-looking finding.** There is no "this is not teeth" rejection in the current model. The image-quality gate catches blur, darkness, glare and size, not content. In a small check (7 non-tooth images: two charts, a gradient, a flat colour, blurred noise, a checkerboard and a small image), 5 were stopped by the quality gate, but a pie chart got "ulcer, 0.64" and a checkerboard got "discoloration, 0.95". **Remaining risk:** anyone can get a condition claim from a photo that is not teeth until a model with `healthy` and `not_a_teeth_photo` classes is trained and promoted. The code and screens for both classes exist and are tested; the model is not trained on them yet because there are no reviewed photos of either.
- **Calculus is the weakest class.** A real calculus photo was shown as "tooth decay, 100%". Cause: the course notebook's duplicate grouping discarded most calculus and gingivitis photos, leaving 91 distinct calculus pictures, and the dataset files many of the same pictures under both calculus and gingivitis. A better-trained challenger exists (not yet promoted); see [docs/model-comparison.md](docs/model-comparison.md) for the numbers and caveats.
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
- **A decision on the calculus challenger.** `mobilenetv2-imagenet-r20261021-4d5038` is registered, gated (`recommend`, on the dev set) and waiting; promoting it is yours: `python -m ml.registry promote <version> --override-gate "reason"`, undo with `python -m ml.registry rollback`.
- The care advice (`backend/app/content/advice.json`) and the locale wording are DRAFT until a dentist reviews them.

## Tests

`cd backend && python -m pytest` (about 2 minutes: the retraining tests really train a small model), `cd frontend && npm test`, `make e2e`, `make e2e-csp`. Together they cover: notebook parity (1e-4), the quality gate, every upload failure, nothing stored without opt-in, EXIF and GPS stripping, deletion codes, retention, every clinic provider against mocked responses, the manifest and gate rules, rollback, drift flags, security headers on every route and error, a rate limit on every route, a Content-Security-Policy that holds in a real browser, accessibility (axe) on every page at 360px and 1280px, and the copy rules.

## Test deployment

For a real deployment, follow [docs/deploy.md](docs/deploy.md): one Docker image (CPU-only), `docker compose up`, a TLS reverse proxy in front, and a daily retention job. Docker is not installed on the development machine, so the Dockerfile and compose file have been checked by tests of their key properties but **not built yet**.
