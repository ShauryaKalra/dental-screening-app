# Deploying

This is a **test deployment** guide: enough to put the app on a small server and try it with real devices. It notes where a real launch would need more. Nothing here has been run on a live host yet, and the Dockerfile has not been built (no Docker on the development machine).

## What runs

One container: the API, the CPU model, and the built web app, all on one origin. A second small container deletes expired photos once a day. Data lives in one volume (`/data`): the database, kept photos (with local storage), and the model registry.

```
browser --https--> reverse proxy (TLS) --http--> app :8000 (127.0.0.1 only) --> /data volume
```

## Steps

1. Copy `.env.example` to `.env`. In production mode the app **refuses to start** until these are right:
   - `ALLOWED_ORIGINS=https://your.domain` (never `*`, never localhost) and `ALLOWED_HOSTS=your.domain` (the names the server answers to).
   - If the reviewer page is on: `REVIEWER_PASSWORD` (12+ characters), `SESSION_SECRET` (32+ random characters, `openssl rand -hex 32`), `COOKIE_SECURE=true`.
   - `TRUST_PROXY=true` only when the reverse proxy you run sets `X-Forwarded-For`. Otherwise leave it false, or visitors can forge their address to dodge rate limits.
2. `docker compose up -d --build`. The app answers on `127.0.0.1:8000` only.
3. Put a TLS reverse proxy in front. With Caddy, which handles certificates itself:
   ```
   your.domain {
       reverse_proxy 127.0.0.1:8000
   }
   ```
   The app sends the security headers itself (CSP, nosniff, no-referrer, frame-ancestors none, and HSTS in production), so the proxy only needs to terminate TLS and pass the real client address. Limit the request body there too (the app caps uploads at 8 MB).
4. Check it: `curl -sI https://your.domain/` should show the headers above, `https://your.domain/api/health` should answer `{"status":"ok",...}`, and the reviewer page should be unreachable until you set the password.

## Data, backups and retention

- **Back up the `/data` volume.** It holds the database (consent records, kept-photo records, reviews, model versions, anonymous counters) and the photos. For SQLite, back up while the app is idle or use `sqlite3 .backup`. A backup copy also holds photos users later delete, so apply the same retention to backups, or the deletion promise is weaker than it sounds.
- **Retention must run.** The `retention` service in the compose file runs `python -m backend.app.retention` daily. The privacy policy promises automatic deletion after `RETENTION_MONTHS`, which only happens if this job runs. Check its logs.
- **Postgres:** set `DATABASE_URL=postgresql+psycopg://user:pass@host/db` and add the driver to `backend/requirements.txt`. Alembic migrations run at startup.
- **S3-compatible storage:** `STORAGE_BACKEND=s3` with `S3_BUCKET` (and `S3_KMS_KEY_ID` if you use KMS). Turn on default bucket encryption and block public access on the bucket. Prefer a bucket in India if you can.

## Models, promotion and rollback

The image contains the original model. Retrained models are written to `/data/registry` (set by `MODEL_REGISTRY_DIR`), so they survive restarts.

- Which model is served: `ACTIVE_MODEL` (a version id), then `/data/registry/active_model.json`, then the original.
- **Roll back** with one change and a restart: `docker compose exec app python -m ml.registry rollback`, or set `ACTIVE_MODEL=<older version>` and restart. A wrong id stops the app at startup rather than silently serving something else.
- Promotion is always a person running `python -m ml.registry promote <version>`. See [learning-loop.md](learning-loop.md).
- Training itself is not run in the container; run it where the dataset is and copy the version folder into `/data/registry/versions/`.

## Limits to know about

- **One worker.** The model is loaded once, and the rate limiter and clinic cache live in the process. Do not raise `--workers`; run more containers behind a shared limiter (for example Redis) if you ever need more capacity.
- **Memory:** plan for roughly 1 GB per container (PyTorch CPU plus the model).
- **Logs** go to stdout as JSON with a fixed set of fields and no personal data. Your host or proxy may still log visitor IP addresses. Decide that, and say so in the privacy policy (a placeholder is already there).
- **Public Overpass servers** are often slow or unreachable. The clinic finder then retries on Nominatim, and only if that also fails falls back to a Google Maps link. For something steadier, run your own Overpass or set a Google key.
- **CORS:** with the single-origin setup no cross-origin access is needed. If you host the frontend elsewhere, list its origin in `ALLOWED_ORIGINS`; the reviewer cookie is not sent cross-origin by design.

## What a test deployment can skip, and a launch cannot

| Skipped for a test | Needed before real users |
|---|---|
| Legal review of the privacy policy (it is DRAFT) | A lawyer's sign-off, and every `[[PLACEHOLDER]]` filled (see [PLACEHOLDERS.md](PLACEHOLDERS.md)) |
| Dentist review of the advice and labels | A named dentist reviewer |
| Dev golden set | A real golden set of dentist-labelled phone photos (100+ for the gate to pass anything) |
| One container, SQLite, local files | Postgres, S3-compatible storage with encryption, backups |
| One shared reviewer password | Real accounts and two-factor for reviewers |
| No uptime or breach plan | A breach response plan (the policy mentions one) and monitoring on the retention job |
| Hosting region not chosen | Hosting in India if possible |
