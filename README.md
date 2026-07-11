# holewatch

> **⚠️ Alpha software.** This is a personal project under active
> development. Expect bugs, breaking changes, and missing features.
> The init wizard has not yet been tested with a real EVE SSO
> client_id. The Windows installer and AppImage builds have not
> yet been exercised in CI. Use at your own risk. Reports welcome.

**EVE wormhole intel + personal dashboard.**

A self-hosted EVE Online tracker. Pulls your character data (wallet, journal, market, skills) from the ESI API, plus wormhole killmails from zKillboard, and renders a single-page dashboard with charts, tables, and a WH intel blurb with friendly/hostile color coding.

Five install paths, all based on the same Docker image:

1. **`pip install`** — `pip install -e .` then `holewatch init`
2. **`docker compose`** — single image, named volume
3. **Windows installer** — `.exe` wizard, no terminal
4. **AppImage** — Linux single-file, no install
5. **Unraid Community Applications** — one-click template install

Pure Python + SQLite. No AI. No cloud account. The base app works offline.

Built for one character. Multiple characters per user is on the roadmap but not implemented.

## What it does

- **Character data from ESI** — wallet, journal, market transactions, skills, skill queue, market orders (personal + corp), industry jobs, contracts, assets, mail
- **Wormhole intel from zKillboard** — every 10 minutes for each system you've added
- **Single-page dashboard** — Chart.js graphs for wallet over time, daily P&L, top income/expenses, top buys/sales; tables for skills, skill queue, market orders, industry jobs; the WH blurb with friendly/hostile color coding
- **Local-only** — everything runs on your machine. No external services, no cloud.

## What it doesn't do (yet)

- Multi-character support (you + alts in one install)
- Mobile-friendly dashboard (it's desktop-first)
- A web installer (you need Python)
- Notifications (no Telegram/Slack/Discord integration in v2)

## Current status

- **Package version:** 2.0.0-dev (alpha)
- **License:** GPLv3-or-later
- **First tagged release:** not yet cut
- **Real-world test:** the v1 EVE Tracker (`/Volumes/Mac/Eve Files/EVE Tracker/`) has been running since 2026-07-10 with daily ESI pulls and every-10-minute WH intel pulls on Wes Magyar's main character in J132737 (a C3 wormhole). That data and schema are what this v2 was ported from.

**What works (verified):**
- `holewatch status` (CLI + Docker)
- `holewatch dashboard` (renders HTML)
- `holewatch collect` (with a real refresh token; fake token returns 401 as expected)
- `holewatch watch` (zKill pulls)
- `holewatch serve` (HTTP server)
- `holewatch init` (wizard code written, not yet E2E tested with a real EVE SSO client_id)
- Docker build + run (the `holewatch:dev` image)
- The Unraid Community Applications template (XML written, not yet tested in a real Unraid server)

**What hasn't been built yet:**
- A real Windows .exe (the Inno Setup script is hand-verified; no Windows machine to compile on)
- A real AppImage (the build recipe is in place; blocked on arm64 Mac QEMU)
- A real GitHub Container Registry image (the docker-compose.yml references it; no image pushed)

## Install

Two install paths. Pick whichever fits your situation.

### Option A: `pip install` (lightweight)

You need Python 3.10 or newer. (The default system Python on macOS is 3.9, which is too old — install 3.10+ via Homebrew, pyenv, or the python.org installer.)

```bash
# Pick one:
brew install python@3.12          # macOS via Homebrew
pyenv install 3.12 && pyenv local 3.12    # pyenv
# Or download from https://www.python.org/downloads/

# Then:
git clone https://github.com/wesmagyar/holewatch.git
cd holewatch
pip install -e .
```

The `pip install -e .` installs holewatch in "editable" mode — you can edit the code and your changes take effect immediately. Use `pip install .` (without `-e`) for a regular install.

### Option B: Docker (zero Python install)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (4GB+ install but it's a one-time hit). All the Python and dependencies are bundled in the image.

**On macOS / Linux:**

```bash
git clone https://github.com/wesmagyar/holewatch.git
cd holewatch
docker compose up -d
```

**On Windows:** Use the [installer](installer/windows/) (see Option C below), or:

```bash
git clone https://github.com/wesmagyar/holewatch.git
cd holewatch
docker compose up -d
```

If this is your first run, the wizard will walk you through SSO setup the first time. After that, the scheduler runs collect twice a day and watch every 10 minutes.

**Common Docker commands:**

```bash
docker compose logs -f            # follow the logs
docker compose stop               # stop without removing
docker compose down               # stop and remove
docker compose run --rm holewatch bash     # shell inside the container
docker compose run --rm holewatch init     # one-shot init wizard
docker compose run --rm holewatch status   # one-shot status
docker compose run --rm holewatch dashboard   # one-shot dashboard render
```

**Reaching the dashboard:** by default the dashboard binds to `127.0.0.1:8765` inside the container, and `docker-compose.yml` maps it to the same on the host. To make it reachable from your LAN, edit the `ports:` line in `docker-compose.yml`:

```yaml
ports:
  - "8765:8765"      # bind to all interfaces
  # - "127.0.0.1:8765:8765"   # localhost only
```

**Data location:** lives in a Docker named volume called `holewatch-data`. To find it on the host:

```bash
docker volume inspect holewatch-data
```

To migrate to a different host: `docker run --rm -v holewatch-data:/data -v $(pwd):/backup alpine tar czf /backup/eve-data.tar.gz -C /data .`

### Option C: Windows installer (zero CLI)

For Windows users who'd rather not touch a terminal. Download `holewatch-Setup-2.0.0.exe` from the [Releases page](https://github.com/wesmagyar/holewatch/releases), double-click it, follow the wizard.
What the installer does:
1. Checks if Docker Desktop is installed; offers to open the download page if not
2. Pulls the holewatch image
3. Installs to `C:\Program Files\holewatch\`
4. Creates Start Menu entries (Open Dashboard, Refresh Now, View Logs, Uninstall)
5. Optionally creates a desktop shortcut
6. Sets up auto-start at login (when you log in, the container starts)

After install, you have:
- A Start Menu entry "holewatch" that opens a small launcher window
- A desktop icon (if you chose that)
- The dashboard always available at `http://127.0.0.1:8765/`

The launcher window has four buttons: **Open Dashboard**, **Refresh Now**, **View Logs**, **Stop Container**.

> **Note:** the .exe is unsigned, so Windows SmartScreen will show "Windows protected your PC" the first time. Click **More info → Run anyway**. This is normal for open-source software that doesn't pay for code-signing certs.

**To build the installer from source** (developers):

```bash
cd installer/windows
./build.sh
# Produces installer/windows/output/holewatch-Setup-2.0.0.exe
```

This requires `wine` and Inno Setup installed under Wine on macOS/Linux, or a Windows machine with Inno Setup and PyInstaller.

### Option D: AppImage (Linux, no install)

For Linux users who want a single-file portable app — no Flatpak, no system mods, just download and run. The AppImage bundles Python + the launcher; Docker is still required (same as the Windows installer).
Download `holewatch-2.0.0-x86_64.AppImage` from the [Releases page](https://github.com/wesmagyar/holewatch/releases), then:

```bash
chmod +x holewatch-2.0.0-x86_64.AppImage
./holewatch-2.0.0-x86_64.AppImage
```

Your file manager can also right-click → Properties → "Allow executing" → double-click.

**How it works:** The AppImage contains a Python runtime + a launcher script. When you double-click it, the launcher checks for Docker, brings up the container, and opens the dashboard. Data lives in `~/.local/share/holewatch/` on your Linux machine.

> **Build note:** the AppImage is built in CI on a real x86_64 runner. Building it locally on arm64 Mac requires QEMU user-mode emulation and is genuinely fiddly. The `.github/workflows/build-appimage.yml` workflow handles this automatically.

### Option E: Unraid (one-click via Community Applications)

For Unraid users. The template at [`unraid/holewatch.xml`](unraid/) shows up in the Apps tab as a one-click install.

In the Unraid webUI:
1. **Apps** → **Settings** (gear icon) → add this URL to Template Repositories:
   ```
   https://raw.githubusercontent.com/wesmagyar/holewatch/main/unraid/holewatch.xml
   ```
2. **Apps** → search "holewatch" → **Install**
3. After install, run the init wizard via SSH:
   ```bash
   docker exec -it holewatch holewatch init
   ```
4. Open the dashboard at `http://<your-unraid-ip>:8765/`

Data lives at `/mnt/user/appdata/holewatch/` by default. See [`unraid/README.md`](unraid/) for details and the full Unraid-specific docs.

## First run

```bash
holewatch init
```

This walks you through:

1. **Where to store data** — defaults to `~/Library/Application Support/holewatch` on macOS, `~/.local/share/holewatch` on Linux, `%APPDATA%\holewatch` on Windows. Override to put it on a USB stick, NAS, anywhere.
2. **EVE SSO client_id** — you register a free app at https://developers.eveonline.com/applications. Take a screenshot of the wizard output for instructions.
3. **SSO login** — the wizard opens EVE's login page in your browser, you click Allow, then paste the redirect code back. holewatch exchanges it for a refresh token and stores it in your config.
4. **What system(s) to watch** — type a system name (J-space, k-space, whatever) and the wizard looks it up via ESI.

When the wizard finishes, your config and database are ready. You can re-run the wizard at any time with `holewatch init --force` to start over.

## Daily use

```bash
holewatch collect     # pull your character data from ESI
holewatch watch       # pull WH killmails for your watched systems
holewatch dashboard   # render the HTML dashboard
holewatch serve       # start the web server (default http://127.0.0.1:8765)
holewatch all         # do all of the above once
holewatch status      # show install state + recent activity
```

The `serve` command is a long-running process that hosts the dashboard. Press Ctrl-C to stop it.

## Setting up the schedule

holewatch doesn't start a scheduler for you. You pick one of:

### macOS / Linux — cron

```bash
crontab -e
```

Add:

```cron
# Pull character data twice a day (4 AM and 4 PM, your local time)
0 4,16 * * * /usr/local/bin/holewatch collect >> /dev/null 2>&1
# Refresh WH intel every 10 minutes
*/10 * * * * /usr/local/bin/holewatch watch >> /dev/null 2>&1
# Weekly summary to your logs
0 4 * * 0 /usr/local/bin/holewatch weekly >> /dev/null 2>&1
```

Replace `/usr/local/bin/holewatch` with `which holewatch` to get the right path on your system.

### Windows — Task Scheduler

Open Task Scheduler, "Create Basic Task..." with these triggers:

- Daily at 04:00 — `holewatch collect`
- Daily at 16:00 — `holewatch collect`
- Every 10 minutes — `holewatch watch`
- Weekly Sunday 04:00 — `holewatch weekly`

The "Program/script" is the output of `where holewatch` from a Command Prompt.

### Or just run it manually

If you don't want a scheduler, run `holewatch all` whenever you want fresh data. Many users find this works fine if they're in front of the computer regularly.

## Configuration

Your config lives at `config.toml` in the data dir. The full layout:

```toml
[paths]
data_dir = "/Users/wes/Library/Application Support/holewatch"
log_dir  = "/Users/wes/Library/Logs/holewatch"

[character]
id = 984144341
name = "Wes Magyar"
corp_id = 1505483809
alliance_id = 99014712
client_id = "abc...xyz"
refresh_token = "abc...xyz"

[ui]
host = "127.0.0.1"            # use 0.0.0.0 to expose on your LAN
port = 8765
friendly_label = "Congregation of Magiks"

[collection]
collector_times = "04:00,16:00"
wh_intel_interval_min = 10
wh_intel_min_interval_min = 8
weekly_day = 6                # 0=Mon, 6=Sun
weekly_time = "04:00"

[[watched_systems]]
id = 31001097
name = "J132737"
label = "Home C3"
notes = "C3 with C5 static"
```

Edit and save — changes take effect on the next run. Don't edit the file while a `watch` or `collect` is running.

## Where things live

| Platform | Data dir | Config | Logs |
|---|---|---|---|
| macOS | `~/Library/Application Support/holewatch` | same | `~/Library/Logs/holewatch` |
| Linux | `~/.local/share/holewatch` (XDG_DATA_HOME override) | `~/.config/holewatch` | `~/.local/state/holewatch` |
| Windows | `%APPDATA%\holewatch` | same | `%APPDATA%\holewatch\logs` |

Set `HOLEWATCH_HOME` to override everything at once — useful for running multiple isolated installs or for putting the data on a USB stick.

## Troubleshooting

### "Not initialized — run `holewatch init` first."

Your config doesn't exist or `is_initialized` is false. Run `holewatch init` and complete all the prompts.

### "ESI HTTP 401" or "ESI HTTP 403"

Your refresh token has expired or been revoked. Re-run `holewatch init` to get a new one.

### "ESI HTTP 429"

You hit ESI's rate limit. The collector's backoff handles this automatically. If it keeps happening, you're probably running more than one collector at once.

### "zKill gave up after 3 retries"

zKill was throttling you. The script will retry on the next run (10 minutes later, if cron is set up). Run `holewatch watch` manually to test.

### "sqlite3.OperationalError: database is locked"

Two processes tried to write to the DB at the same time. holewatch is single-writer; if you have a stale `holewatch serve` from a previous test, kill it.

### "Address already in use" when starting `serve`

Port 8765 is taken. Either stop the other service or pass `--port 9000` to `holewatch serve`.

### Dashboard shows a chart but no data

The collector hasn't run yet, or the journal table is empty. Run `holewatch collect` and wait for it to finish.

## Development

```bash
git clone https://github.com/wesmagyar/holewatch.git
cd holewatch
python3.12 -m venv venv
. venv/bin/activate
pip install -e ".[dev]"
pytest
```

The package layout is:

```
holewatch/           # the importable package
  __init__.py
  paths.py             # cross-platform path resolution
  config.py            # TOML config load/save/validate
  db.py                # SQLite + schema
  esi.py               # ESI client + SSO
  zkill.py             # zKill client + rate limiter
  collector.py         # pulls character data
  wh_intel.py          # pulls WH killmails
  dashboard.py         # renders HTML
  init.py              # first-run wizard
  cli.py               # console_scripts entry
tests/
pyproject.toml         # build + dependency metadata
README.md
LICENSE
```

To add a feature: edit the relevant module, restart the running process if any, re-render the dashboard, see your changes.

## License

GPLv3-or-later. See [LICENSE](LICENSE). You can use it, modify it, and distribute modified versions — as long as you also share your changes under the same license.
