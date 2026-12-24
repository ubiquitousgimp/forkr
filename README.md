# Forkr

A recipe app for a household, to run on your own server.

- **Swipe.** Each person swipes through the recipe library. When two people like the same recipe, it is a match.
- **Plan.** Put matches (or anything else) on a week view: breakfast, lunch, dinner.
- **Shop.** One merged grocery list for the days you are shopping for, ordered the way you walk your store,
  with pantry staples left out. It works offline in the shop and syncs when the phone has signal again.
- **Collect.** Add recipes by link (most recipe sites), by pasting text, or by typing them in. Photos are
  downloaded and stored with the recipe. Cook mode keeps the screen on and steps large.

It is a FastAPI server with a SQLite database and a no-build web app (Preact) that installs to a phone's
home screen. One process, one database file, one folder of photos. There is no account system to run, no
telemetry, and nothing is sent anywhere except the recipe pages you ask it to import.

## Quick start (Docker)

```bash
git clone <this repository> forkr && cd forkr
cp compose.example.yaml compose.yaml        # set TZ; leave the rest for a first try
docker compose up -d
docker compose logs -f                       # first start builds a virtualenv in ./data/venv: 2 to 4 minutes
```

Nobody can sign in yet. That is on purpose. Make a login for yourself:

```bash
docker compose exec forkr /data/venv/bin/python scripts/manage_logins.py add alex
```

It asks for a password (10 characters or more), twice. Open <http://localhost:8000>, sign in, and create your
profile. To have something to swipe on straight away, load six made-up sample recipes:

```bash
docker compose exec forkr /data/venv/bin/python scripts/load_samples.py
```

Add a second login for the other person in the house. The first two profiles decide matches.

## Quick start (without Docker)

Needs Python 3.12.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/manage_logins.py add alex
.venv/bin/python scripts/load_samples.py     # optional
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 5
```

Data goes to `./data` unless `FORKR_DATA` says otherwise. Database migrations run at every start.

## Who can get in

`FORKR_AUTH` decides. There is no open default.

| `FORKR_AUTH` | What it is | Use it for |
|---|---|---|
| `password` (default) | The app's own sign-in page. Logins are made on the server with `scripts/manage_logins.py`. There is no sign-up page and no default account. | Most installs |
| `access` | [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/policies/access/) in front of a Cloudflare Tunnel. The app checks Cloudflare's signed token on every request. | A public hostname without running your own TLS |
| `off` | No sign-in at all. | Development on your own machine, never a server |

### Password sign-in

```bash
python scripts/manage_logins.py add NAME        # new login, or a new password for an existing one
python scripts/manage_logins.py list
python scripts/manage_logins.py signout NAME    # end all of NAME's sessions
python scripts/manage_logins.py remove NAME     # the profile and its likes stay
```

- Passwords are stored as salted scrypt hashes. A session is a signed, HttpOnly cookie that lasts
  `FORKR_SESSION_DAYS` (default 30). Changing a password ends that person's sessions, including a sign-in
  with the old password that was under way at that moment.
- Five wrong passwords for one name pause that name for 15 minutes. A browser that has signed in as that
  name before keeps its own count, and one of the few sign-in checks that run at a time is kept free for
  such browsers. So a stranger guessing at a name, or flooding the sign-in page, cannot lock the household's
  phones out. A browser that has never signed in can be kept waiting by such a flood.
- "Sign out" in Settings forgets the session on that device, and what the app had saved there for offline
  use. It does not end a copy of the cookie held elsewhere: for that, and to end every session of a person
  (a lost phone), run `manage_logins.py signout NAME` or change the password. That device then gets nothing
  more from the server, and drops what it had saved the next time it reaches the server. Until then
  (offline) it can still show the recipes and lists it had saved.
- The signing key is `data/session.key`. Delete it to sign everyone out at once; a new one is made.
- **Put HTTPS in front of it** for anything beyond your own machine. A password should not cross a network in
  the clear, and phones only install the app and work offline over HTTPS. Options:
  [Tailscale Serve](https://tailscale.com/kb/1312/serve) (`tailscale serve --bg 8000`, reachable by your own
  devices only), or a reverse proxy with a certificate such as [Caddy](https://caddyserver.com/).
- Set `FORKR_PUBLIC_HOST` to the name people type in the browser. Requests for other host names are refused.
- The proxy must pass the original `Host` header and set `X-Forwarded-Proto`. Caddy and Tailscale Serve do
  both by themselves. nginx needs `proxy_set_header Host $host;` and
  `proxy_set_header X-Forwarded-Proto $scheme;`. Without the first, sign-in is refused. Without the second
  it still works, and the cookie is still marked for HTTPS only, but set it anyway.
- Over HTTPS the app sends `Strict-Transport-Security` for a year. Browsers apply that to the whole host
  name, so other things served over plain http on the same name (on other ports) stop opening in a browser
  that has visited Forkr. Give Forkr a host name of its own if that matters to you.
- Keep the app's own port reachable only by the proxy (the example compose file binds it to loopback). The
  app trusts `X-Forwarded-Proto` from whatever connects to that port.

**What has been tested.** Password sign-in has been tested in a browser over plain http on the machine the
app runs on, and together with offline mode in Chrome over HTTPS through a bare local test proxy (one that
sets no `X-Forwarded-Proto`). It has not been tested behind Caddy, nginx or Tailscale Serve, or installed on
a phone. If either gives you trouble, please open an issue.

### No sign-in (`off`)

For trying the app or working on it, on the machine it runs on. It refuses requests that are not addressed
to `localhost` or that carry a proxy's headers, which catches most ways of publishing it by accident. That
is a guard, not a lock: a proxy that adds no headers of its own looks like a local browser, and whoever can
reach the port can get in. The app will not start in this mode unless `FORKR_NO_SIGNIN_OK=yes` is also set.

### Cloudflare Access

Create a tunnel that forwards your hostname to `http://localhost:8000`, and an Access application for that
hostname with a policy listing the e-mail addresses allowed in. Then set `FORKR_AUTH=access`,
`FORKR_ACCESS_TEAM`, `FORKR_ACCESS_AUD` (the application's audience tag) and `FORKR_PUBLIC_HOST`. Until the
audience tag is set, the app answers 503 to everything.

Do not make a single path public at Access ("bypass" for one file). Access matches it as a prefix, and
encoded path tricks can then reach every other file. `tests/public_surface_check.sh` checks an installation
for this from the outside.

## Settings

All by environment variable.

| Variable | Meaning |
|---|---|
| `FORKR_DATA` | folder for `forkr.db`, `images/`, backups (default `./data`) |
| `TZ` | timezone; decides what "today" is for the plan and the shopping window |
| `FORKR_AUTH` | `password` (default), `access` or `off` |
| `FORKR_NO_SIGNIN_OK` | must be `yes` for `FORKR_AUTH=off` to start |
| `FORKR_PUBLIC_HOST` | host name people type in the browser (default `localhost`) |
| `FORKR_INTERNAL_HOSTS` | extra host names to answer to, comma-separated |
| `FORKR_SESSION_DAYS` | how long a password sign-in lasts (default 30) |
| `FORKR_ACCESS_TEAM`, `FORKR_ACCESS_AUD` | Cloudflare Access team name and audience tag |
| `FORKR_OPEN_PROFILES` | how many people may create a profile at first sign-in: a number (default 2), `0`, or `any` |
| `FORKR_HOUSEHOLD` | optional JSON list of profiles to create at start: `[{"name": "...", "emoji": "🍳", "emails": ["..."]}]` |
| `FORKR_NAME` | the household's display name |
| `FORKR_APP_NAME` | what the app calls itself (default `Forkr`); your own icons go in `data/brand/` |
| `FORKR_PASS_EXPIRY_DAYS` | days until a passed recipe returns to the swipe deck (default 90) |
| `FORKR_MIGRATION` | `1` shows "Run Forkr on your own server" in Settings: downloads of the source and of the household's data (default off) |
| `FORKR_FLARESOLVERR` | optional [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr) address, a fallback for sites that block plain fetches. Read the warning below first. |

## Security notes

- **Importing a recipe makes the server fetch a web page.** The fetcher refuses private, loopback and
  link-local addresses on every redirect hop and checks the address it actually connected to. Keep that
  (`assert_public_url`, `assert_public_peer` in `app/services/scrape.py`) if you change the importer.
- **FlareSolverr is off by default, and should usually stay off.** It opens the page being imported in a
  real browser, which runs that page's scripts from wherever FlareSolverr sits. Only use one that is on a
  network with nothing else to reach.
- Everything that changes data must come from the app's own pages: requests from other sites are refused.
  Pages are served with a strict content security policy, so no inline scripts.
- Everyone with a login is trusted equally. There are no roles: any signed-in person can edit or delete
  recipes and download the household's data. Give logins to people you would give a house key.
- The data download in Settings (offered only with `FORKR_MIGRATION=1`) leaves out logins and the session key. Backups made with
  `scripts/export_backup.py` are full copies and do contain the password hashes: store them like the
  database itself. The database, key and backups are created readable by their owner only.
- A copy of the whole `data/` folder holds the database and `session.key` together. Whoever has both can
  make a valid session cookie without knowing any password, so treat such a copy as a key to the app. If one
  gets out, delete `data/session.key` and change the passwords.
- Whether a login name exists is not a secret the app can keep perfectly: wrong tries are counted the same
  for real and made-up names, but someone sending very many requests may still tell them apart. A password
  is what keeps people out, so pick long ones.
- `/healthz` needs no sign-in (for container health checks) and reports the number of recipes.

How to report a security problem: use **Report a vulnerability** under this repository's **Security and
quality** tab on GitHub, which sends a private report to the maintainers. Please do not open a public issue for it.

## Backups

```bash
FORKR_DATA=/path/to/data python3 scripts/export_backup.py --db-only --keep-days 30
```

writes a consistent snapshot of the database to `data/backups/` and is safe while the app runs (standard
library only, so it can run from cron on the host). Photos are plain files in `data/images/`. Back up the
whole `data/` folder except `data/venv`.

## Two households, shared recipes

Two copies on one server can be linked so one household can browse and copy the other's recipes (never
their likes, notes, plan or grocery list). See `scripts/link_households.py`.

## Hosting for someone else, and letting them leave

If you run a copy for another household, set `FORKR_MIGRATION=1` on it. Settings then shows "Run Forkr on
your own server", which hands them the app's source and all of their data, with instructions
(`web/help/self-host-for-claude.md`) written for an AI assistant to follow.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q                    # backend; uses temporary folders
node tests/api_reauth_test.mjs         # what the page does when a sign-in ends
node tests/paste_test.mjs              # the pasted-recipe parser
FORKR_DATA=$(mktemp -d) FORKR_AUTH=off FORKR_NO_SIGNIN_OK=yes FORKR_OPEN_PROFILES=any python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- No build step. `web/` is served as it is; the server stamps asset addresses with a content hash, so
  restart after an edit.
- `app/migrations/NNN_*.sql` run in order at start and are recorded. Add a new numbered file; never edit one
  that has been applied.
- `app/auth.py` is the gate every request passes; `app/logins.py` is the password sign-in.
- `tests/public_surface_check.sh --password https://your.host` asks a running installation for everything
  it should not hand to a signed-out stranger.

```
app/            FastAPI server: routers/, services/, migrations/
web/            the web app (Preact, no build), service worker, help pages
scripts/        manage_logins.py, load_samples.py, export_backup.py, link_households.py
samples/        made-up sample recipes
deploy/         container start script
tests/
```

## License

MIT: see `LICENSE`. The one bundled third-party file keeps its own licences: see `THIRD_PARTY_NOTICES.md`
and `LICENSE-APACHE-2.0.txt`.
