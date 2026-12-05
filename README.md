# SWGOH Raid Hub (cloud version)

Runs on Render (website + private Comlink service) with Neon Postgres storing saved profiles and game icons.

- `render.yaml` – Render Blueprint (creates both services)
- `DATABASE_URL` – Neon connection string (set in Render). Without it the app uses the local disk instead.
- Saved profiles: a profile is stored in Neon the first time an ally code is searched; the refresh button replaces it (limited to once per 30 s per account).
- Optional env var `ENABLE_DEBUG=1` turns on `/api/raw/<ally code>`.
