# Running {{APP}} on your own server (instructions for Claude)

You are helping someone move **{{APP}}**, a private household recipe app, from a friend's server
(https://{{HOST}}) to a machine they control. They are not rebuilding it: the running app hands over its
own source code and all of their data. Your job is to stand it up, restore the data, and check it works.
{{#RENAMED}}
A note on names: the project is called **Forkr**, which is what file names and settings use (`forkr.db`, `FORKR_*`). This copy shows itself as **{{APP}}** because of one setting, `FORKR_APP_NAME`, and the icons in `data/brand/`. Keep both and it stays {{APP}} after the move.
{{/RENAMED}}
{{APP}} in one paragraph: two people swipe on recipes (both like it = a match), plan meals on a week view, and
get a merged grocery list for the days they are shopping for. Recipes are imported from URLs. It is a
FastAPI + SQLite server with a small no-build web app (Preact, installable as a PWA). One process, one
database file, one folder of photos.

## Step 0: get the two downloads

Both sit behind the person's login, so **they** download them in their signed-in browser:
{{APP}} → Settings → **Run {{APP}} on your own server**.

- **Download the app** → `forkr-app.tar.gz` (small, well under 1 MB): source, tests, an example compose file, this README.
- **Download your data** → `forkr-data-YYYY-MM-DD.tar`: `data/forkr.db` (a consistent snapshot of
  recipes, likes, plans, grocery lists, notes, profiles), `data/images/` (recipe photos) and, if this copy
  has its own icon, `data/brand/`.

The data download is a snapshot of that moment. Take it last, right before switching over, and treat it
as private: it is their household's data.

## Step 1: unpack

```bash
mkdir -p ~/forkr && cd ~/forkr
tar -xzf ~/Downloads/forkr-app.tar.gz --strip-components=1     # app/ web/ tests/ deploy/ scripts/ …
tar -xf  ~/Downloads/forkr-data-*.tar                           # data/forkr.db, data/images/, data/brand/
git init && git add -A && git commit -m "Forkr as received"     # .gitignore already excludes data/
```

Restore the data **before the first start**. If you ever restore over an existing database, stop the app
and delete `data/forkr.db`, `data/forkr.db-wal` and `data/forkr.db-shm` first; a leftover write-ahead log
would be replayed onto the restored file.

## Step 2: decide who can reach it

Ask the person; do not choose for them. `FORKR_AUTH` sets how people sign in. Nothing is open by default:
until one of these is set up, nobody gets in.

**A. The app's own sign-in (`FORKR_AUTH=password`, the default).** Each person gets a name and a password,
made on the server (there is no sign-up page):

```bash
docker compose exec forkr /data/venv/bin/python scripts/manage_logins.py add alex     # asks for the password
```

Passwords are stored as scrypt hashes; a few wrong tries pause that name for 15 minutes. Use HTTPS in front
of it for anything beyond your own machine: phones need HTTPS to install the app and use it offline, and a
password should not cross a network in the clear. `tailscale serve --bg 8000` gives
`https://<machine>.<tailnet>.ts.net` to their own devices only; a reverse proxy with a certificate (Caddy,
nginx) does it for a public name. Set `FORKR_PUBLIC_HOST` to the name people type in the browser.

**B. Public hostname with Cloudflare Access (`FORKR_AUTH=access`).** A Cloudflare Tunnel forwards a
hostname to `http://localhost:8000`; a Cloudflare Access application in front of that hostname makes
people sign in (Google or an emailed code) and only lets the listed email addresses through. The app
verifies Cloudflare's signed token on **every** request and maps the email to a profile, so it refuses
anything that did not come through Access. Needs a domain on Cloudflare; the free plan is enough. Settings:

- `FORKR_ACCESS_TEAM`: the team name, from `https://<team>.cloudflareaccess.com`
- `FORKR_ACCESS_AUD`: the Access application's "Application Audience (AUD) Tag"
- `FORKR_PUBLIC_HOST`: the hostname, e.g. `forkr.example.com`
- Keep the port on loopback (or bound so only the tunnel can reach it). With `access` and no AUD set, the
  app answers 503 to everything except `/healthz`.
- Never make one path public at Access (a "bypass" for a single file): Access treats it as a prefix.

With a reverse proxy, pass the original `Host` header and set `X-Forwarded-Proto` (Caddy and Tailscale
Serve do; nginx needs `proxy_set_header Host $host;` and `proxy_set_header X-Forwarded-Proto $scheme;`).

**Not a way to run it for people: `FORKR_AUTH=off`.** No sign-in at all, for trying the app on the machine
it runs on. It turns away requests not addressed to `localhost` or that came through a proxy, but whoever
can reach the port can get around that. The container refuses to start this way unless
`FORKR_NO_SIGNIN_OK=yes` is set too.

## Step 3: run it

**Docker (simplest):**

```bash
cp compose.example.yaml compose.yaml     # then edit: timezone, FORKR_NAME, FORKR_PUBLIC_HOST, sign-in block
docker compose up -d
docker compose logs -f                   # first start builds a virtualenv in ./data/venv: 2 to 4 minutes
curl http://127.0.0.1:8000/healthz       # {"ok": true, "recipes": N}  N should match their library
```

**Without Docker** (Python 3.12):

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
FORKR_DATA=./data .venv/bin/python scripts/manage_logins.py add alex
TZ=America/New_York FORKR_DATA=./data \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 5
```

Database migrations run by themselves at every start. Keep it running with whatever the machine uses
(systemd unit, launchd, the NAS's app manager).

All settings (environment variables):

| Variable | Meaning |
|---|---|
| `FORKR_DATA` | folder for `forkr.db`, `images/`, backups (default `./data`) |
| `TZ` | timezone; decides what "today" is for the plan and the shopping window |
| `FORKR_AUTH` | `password` (default), `access` or `off` (see step 2) |
| `FORKR_PUBLIC_HOST` | the host name people type in the browser (default `localhost`); other names are refused |
| `FORKR_INTERNAL_HOSTS` | optional extra host names to answer to, comma-separated |
| `FORKR_SESSION_DAYS` | how long a password sign-in lasts (default 30) |
| `FORKR_ACCESS_TEAM`, `FORKR_ACCESS_AUD` | Cloudflare Access settings for mode B |
| `FORKR_OPEN_PROFILES` | how many people may create a profile at first login: a number (default 2), `0`, or `any`. The first two decide matches; later ones join as family (each can change that in Settings) |
| `FORKR_HOUSEHOLD` | optional JSON list of profiles to pre-create: `[{"name": "...", "emoji": "🍳", "emails": ["..."]}]` |
| `FORKR_NAME` | the household's display name |
| `FORKR_APP_NAME` | what the app calls itself: page title, home-screen name, texts (default `Forkr`{{#RENAMED}}; here it is `{{APP}}`{{/RENAMED}}) |
| `FORKR_FLARESOLVERR` | optional FlareSolverr URL, a fallback for recipe sites that block plain fetches. Leave it unset unless FlareSolverr is on a network with nothing else to reach: it runs the imported page's scripts in a real browser |
| `FORKR_PASS_EXPIRY_DAYS` | days until a passed recipe returns to the swipe deck (default 90) |

## Step 4: profiles after the move

The restored database already contains their profiles. Sign-in details never travel in the download.

- Mode A: make a login for each person (`manage_logins.py add`). At first sign-in each picks their own
  profile from the list, once.
- Mode B with the **same** email addresses in the new Access policy: each person lands in their own
  profile automatically.
- Mode B with **different** addresses: clear the old bindings once, then each person picks their profile at
  first login: `sqlite3 data/forkr.db "DELETE FROM user_emails;"` (app stopped).

## Step 5: check it

- `/healthz` reports the right recipe count.
- In the browser: Library shows recipes **with photos**; open one; Plan and Grocery show their current week;
  Matches lists their matches.
- Add a recipe by URL (Add → paste a link → Fetch → Save) to prove outbound fetching works.
- `pip install pytest && pytest -q` runs the test suite (optional; all tests should pass).
- On a phone: open the HTTPS address, "Add to Home Screen".

Then tell the person to let their friend know they have moved, so the old copy can be switched off.

## Looking after it

- **Backups.** Nightly: `FORKR_DATA=/path/to/data python3 scripts/export_backup.py --db-only --keep-days 30`
  writes a consistent database snapshot to `data/backups/` (standard library only, safe while running).
  A backup is a full copy, password hashes included: keep it as private as the database.
  Photos are plain files in `data/images/`, the app's own icons (optional) in `data/brand/`; include the whole `data/` folder in the machine's backups,
  except `data/venv`.
- **Updates.** This is their own copy now. Changes made to the original later do not arrive by
  themselves. While they still have access to https://{{HOST}} they can download the app again and replace
  `app/`, `web/`, `deploy/`, `scripts/` and `requirements.txt`; `data/` is untouched and migrations apply at
  the next start.
- **Python packages.** `requirements.txt` pins versions. After editing it, restart: the container rebuilds
  its virtualenv when that file changes.
{{#UPSTREAM}}- **Shared recipes.** "Browse {{UPSTREAM_NAME}}'s recipes" does not move: it only works between two
  copies running on the same server. Every recipe they already copied is in their data and moves with them.
{{/UPSTREAM}}- **Importing a saved recipe box.** Add → "🤖 Using Claude?" works the same on the new
  copy; its instructions are served at `/help/import-for-claude.md`.

## Things to know before changing the code

- No build step. `web/` is served as-is; the server stamps every asset URL with a content hash, so a restart
  after an edit is enough (a running server keeps serving the old hash until restarted).
- `app/migrations/NNN_*.sql` are applied in order at start and recorded; add a new numbered file, never
  edit an applied one.
- SQLite in WAL mode, one connection per thread (`app/db.py`). Wrap multi-statement writes in
  `transaction(conn)`.
- `app/auth.py` is the whole login model. Every route that changes data depends on `current_user`.
- The recipe fetcher refuses private and local addresses on every redirect hop (`assert_public_url` in
  `app/services/scrape.py`). Keep that if the app is reachable by anyone but the household.

## Yours to use

Treat this like an open-source project: the code is yours to run, read, change and share. It contains no
keys, passwords or settings from the server it came from; everything specific to an installation lives in
environment variables and in the `data/` folder.
