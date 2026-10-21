# CLAUDE.md

Dental screening app. Source of truth for scope is `MASTER_PROMPT.md`; where this file and that one differ, the master prompt wins.

## What it is
A screening aid for the general public, not a diagnosis tool. User photographs their teeth, gets a result (possible signs, model confidence, heatmap, urgency, general care tips), then a list of nearby dentists. Optionally they opt in to let reviewed photos improve the model.

## Rules that never bend
- Copy never says "diagnosis" or "you have". Use "possible signs of ...". Confidence is "model confidence", never "chance you have x".
- `urgent` comes only from the red flag answer, never from the model alone.
- No photo is stored unless `contribute` is true. Otherwise it lives in memory for the request only.
- Never log or store images or coordinates. Run uvicorn with `--no-access-log`.
- Read class names from the checkpoint. Never hardcode them.
- No analytics, trackers, or third party fonts or scripts.
- Never train on unreviewed photos or on the model's own predictions. Never auto-promote a model.
- Legal text is DRAFT until reviewed. Mark it `DRAFT, needs legal review` and use `[[PLACEHOLDER]]` for anything the owner must supply.
- The notebook `dental_cnn_classification.ipynb` is frozen. Do not edit it.
- No em dashes anywhere (code comments, docs, UI copy, commits, replies).

## Changed since Stage 1
Stage 1 said "no stored images" and "no location features". Both are outdated:
- Photos can be stored with explicit, separate, unticked-by-default opt-in, with a deletion code and a retention limit.
- Location is supported (browser geolocation or typed city/pincode) through a `ClinicProvider` interface, asked at the moment of use.
- Consent is recorded (policy version, purposes, timestamp), no names, emails or accounts.
- A controlled learning loop (review, manifest, retrain, golden set, gate, manual promote) replaces "model is fixed".

## Layout
- `ml/` model, preprocess, gradcam, artifacts (shared by API and tests); later retrain, manifest, gate
- `backend/` FastAPI app and tests
- `frontend/` Vite + React + TypeScript, tailwind as utility layer only, react-i18next, tanstack query
- `docs/` specs and notes

## Environment
macOS, apple silicon, conda env `venv`, python 3.13. Torch uses mps locally; deployment is cpu only. Load checkpoints with `map_location="cpu"` and `pretrained=False`.

## Commands
`make setup`, `make dev` (API :8000, web :5173), `make test`, `make lint`.

## Working style
Lead with the answer, plain English, no filler. Ask before big structural changes (renames, framework swaps, model changes). Small reversible edits: just do them and say what changed. Stop at the end of each phase with a 5 line summary and green tests, then wait.

## Hardening rules (phase 6)
- Every route is rate limited (global ceiling plus stricter per-route limits). Client address comes from `client_ip`, which trusts `X-Forwarded-For` only when `TRUST_PROXY=true`.
- Security headers and a strict CSP go on every response, including errors (the unhandled-error handler adds them itself). The app CSP allows only our own origin; never loosen it for a third party.
- CORS never uses `*`. `ENVIRONMENT=production` turns weak settings into startup errors.
- Log only through the fields in `backend/app/logs.py` (`ALLOWED_FIELDS`). Never log a request body, image, place name, coordinate, address or user agent.
- `.env.example` must list every setting (a test enforces it). Dependencies stay pinned.
- This project is a test deployment, not production: some production steps are deliberately relaxed (see docs/deploy.md), but the privacy and honesty rules above do not relax.
