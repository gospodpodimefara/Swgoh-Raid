# Deployment runbook: GitHub + Render + Neon

## Important architecture note

This project has two runtime components:
- Flask Raid Hub (`app.py`), deployed as the Render web service.
- SWGOH Comlink, which is a separate Node/Docker service. The Render Blueprint in this project deploys Flask only; it does not deploy Comlink.

You must have a reachable Comlink URL before the hosted site can fetch live player/raid data. Set that URL as `COMLINK_URL` in Render. Do not use `http://localhost:3000` on Render; localhost would refer to the Flask container itself.

## 1. Create Neon database

1. Create a Neon project at https://neon.com/.
2. In the Neon dashboard choose **Connect** and copy the connection string for the database.
3. Keep the connection string private. It is a password/secret.

## 2. Import the existing account cache and downloaded icons (run locally, before uploading)

Use the private `private_icon_import_setup.zip` copy. It includes the existing `cache/accounts` JSON files and all downloaded `raid/icons` PNGs. Do not upload this private copy, its account-cache folder, or its icon directory to GitHub.

On Windows PowerShell, from the extracted project folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:DATABASE_URL="PASTE_NEON_CONNECTION_STRING_HERE"
python migrate_cache_to_neon.py
python import_icons_to_neon.py
```

The first script copies the existing player and raid cache JSON into Neon. The second imports every valid PNG in `raid/icons` into Neon table `game_icons`, using each original filename as its key. Both scripts leave the source files untouched. Confirm both scripts finish successfully before continuing. You only need to run the icon import once, or again if you add more downloaded icons later.

## 3. Put the GitHub package in a repository

1. Create a repository at https://github.com/new .
2. Prefer **Private** while setting up.
3. Extract `github_source_neon_icons.zip`.
4. Upload the contents of the extracted folder to the repository root (not an extra nested folder).
5. Confirm `app.py`, `index.html`, `requirements.txt`, and `render.yaml` are at the repository root.
6. Do not add `.env`, Neon credentials, or `cache/accounts` to GitHub.

## 4. Deploy Flask on Render

1. Open https://dashboard.render.com/.
2. Choose **New +** -> **Blueprint**.
3. Connect the GitHub repository.
4. Render reads `render.yaml` and creates the `swgoh-raid-hub` free web service.
5. In the service's **Environment** settings, set:
   - `DATABASE_URL` = Neon connection string.
   - `COMLINK_URL` = public reachable URL of your separately hosted SWGOH Comlink service.
6. Save changes and deploy.

The app creates the `account_cache` table in Neon automatically. Main/Alt selection remains in each visitor's browser localStorage; player and raid cache records are stored in Neon.

## 5. Comlink requirement (not included in this Render Blueprint)

The existing local `start.py` runs Comlink through Docker on your own PC. That is for local development and does not run on Render's Python web service. You need to host Comlink separately and put its public URL in Render's `COMLINK_URL` variable. If Comlink is not running/reachable, the website can load but requests that need live SWGOH data will fail.

Do not create a second free Render service assuming it is included in the same 750 free instance-hours: two continuously running free services exceed the monthly free-hours allowance. Choose a separate Comlink host or a paid/otherwise covered runtime.

## 6. Startup and asset behaviour

- Flask begins serving the homepage without waiting for the Strategy catalogue/icon warm-up.
- Strategy catalogue preparation starts in a background thread after the first request.
- The GitHub deployment ZIP does not contain `raid/icons`.
- The app checks Neon table `game_icons` for each known icon filename and serves cached PNG bytes from Neon through `/raid/icons/<filename>`.
- On first Strategy startup, any catalogue icons not already in Neon are downloaded in the background and written directly to Neon. Missing icons temporarily use the upstream game-asset URL while the background download runs.
- Icon PNGs and account/raid cache records persist in Neon; they are not stored on Render's ephemeral filesystem.
- Render free web services sleep after inactivity. Background work removes the app's own startup warm-up delay; it cannot prevent Render's platform cold start.

## Local development

For local development, continue using `python start.py` with Docker Desktop running. Without `DATABASE_URL`, the app uses local `cache/accounts` JSON files. With `DATABASE_URL`, it uses Neon.
