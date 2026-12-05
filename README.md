# SWGOH Raid Hub

## Easiest way
Install Docker Desktop and Python, then run: `python start.py`.

## Manual steps
1. Start Comlink:
   `docker run --name swgoh-comlink -d -p 3000:3000 --restart unless-stopped -e APP_NAME=raidhub ghcr.io/swgoh-utils/swgoh-comlink:latest`
2. Start the site: `python app.py`
3. Open `http://localhost:8000`.

## Strategy interface (WIP)
Each raid team card keeps **Alternative Teams** as its first action and has **Strategy** directly below it. Strategy opens as an overlay without shifting the raid page; the background remains visible with a light blur. The selected-team box contains raid tier information and the character composition, with **Alternative Teams** vertically centered at the right edge and the close control at the top-right; all sit inside one uninterrupted box. It does not show team names or next-score-gate explanations. Opening **Alternative Teams** animates the full-size Strategy window left without shrinking it and animates the six-faction composition selector in on the right; closing it animates both panels back out; using the × while the selector is open makes both panels descend from their current positions without recentering Strategy first. The Strategy content area is implemented for Carson's first alternative composition (Adelphi). It shows the opening sequence, per-turn priorities, the composition-specific kill order, and a reserved modifiers area. Ability and persistent-effect icons are built from the SWGOH game-data catalogue through `/api/strategy/assets`. Available ability icons (Basic, Special, Leader and Unique) and status-effect icons are served from Neon PostgreSQL. The app checks Neon by the stable icon filename and serves the stored PNG through `/raid/icons/<filename>`. Missing icons are downloaded in the background after the web server starts and written directly to Neon; the homepage remains available during catalogue preparation and downloads. Remote URLs remain as a temporary fallback for icons that have not downloaded yet. Other teams and Carson alternatives retain the default kill order and blank strategy content until their guides are configured. The Strategy header displays the clean droid artwork with six coordinated lock-on markers.

## Account cache and Neon
Hosted deployments use Neon PostgreSQL for persistent player and raid cache records. Set `DATABASE_URL` in the hosting provider's environment variables to the connection string from Neon (keep it secret). The application creates its `account_cache` table automatically. Local development continues to use `cache/accounts/<ally-code>/` when `DATABASE_URL` is not configured.

To import the existing local account cache into Neon before deployment, install the requirements, set `DATABASE_URL` locally, then run `python migrate_cache_to_neon.py`. In Windows PowerShell, use `$env:DATABASE_URL="your-Neon-connection-string"` before running the script. This copies player and raid JSON records into Neon and does not delete the originals. Do not commit `.env` or `cache/accounts/` to a public repository.

Main/Alt assignments and the active account remain in browser `localStorage`; they are not stored in Neon. Use the circular refresh button in the profile panel to fetch fresh profile and raid data and replace the saved server-side cache.

## Neon icon storage and background startup
The GitHub deployment package intentionally excludes `raid/icons/`. Before deployment, extract the private setup package, set `DATABASE_URL`, and run `python import_icons_to_neon.py`. This imports all existing PNGs into Neon table `game_icons` without changing the source files. The app then checks Neon rather than the local icon directory. On the first Strategy startup, any catalogue icons not present in Neon are downloaded in a background thread and stored directly in Neon. The homepage is not blocked by that work.

Icons stored in Neon survive Render restarts and spin-downs. If you add more downloaded PNGs to `raid/icons/` later, run the import script again to update Neon.

## Render deployment
The included `render.yaml` defines the Flask web service. Connect the repository to Render and deploy the Blueprint. Set these environment variables in the Render service:

- `DATABASE_URL`: Neon PostgreSQL connection string.
- `COMLINK_URL`: the reachable URL of your SWGOH Comlink instance (for example `https://your-comlink-host`).

The Flask service does not bundle Comlink; it connects to the separate Comlink service through `COMLINK_URL`. Render's free allowance is 750 instance-hours per workspace per month, enough for one service running all month, so two separate free Render services in the same workspace will exceed that allowance. The Comlink service therefore needs to run elsewhere or the Render plan/usage arrangement must change. The free Flask service sleeps after 15 minutes without inbound traffic and takes about a minute to wake; background preparation prevents additional startup delays after the web process has started, but cannot remove Render's own cold start.

The start command is `gunicorn app:app --workers 1 --threads 4 --timeout 120`. Render sets `PORT` automatically. `render.yaml` intentionally does not contain credentials; enter them in Render's environment-variable settings.

## Troubleshooting
- If Comlink is unreachable, check `docker ps` and ensure `swgoh-comlink` is running.
- To debug an Ally Code, open `http://localhost:8000/api/raw/<your ally code>` and inspect the returned JSON.
