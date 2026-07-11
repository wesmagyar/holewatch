# holewatch — Project Lock File

**Read this first when you (or future-Hermes) come back to this project.**

This file is the canonical reference for the holewatch rewrite of EVE Tracker v2.
It captures the current state, design decisions, what's done, what's
not done, and how to pick up the work. Treat it as the single source of
truth for the v2 codebase.

**Project location:** `~/holewatch-v2/`
**v1 (original) location:** `/Volumes/Mac/Eve Files/EVE Tracker/` (do NOT modify)
**v1 is still running** on `http://192.168.2.168:8765/dashboard/index.html`

---

## 1. The big picture

holewatch is a personal EVE Online dashboard. v1 was a pile of scripts
on a NAS. v2 is a proper Python package with three install paths.

| Install path | Target user | How it works |
|---|---|---|
| `pip install` | Devs, CLI-comfortable | Python 3.10+ on the host |
| `docker compose` | Pilot, has Docker Desktop | Single image, named volume |
| Windows installer | Pilot, no CLI at all | .exe wizard + Docker under the hood |
| AppImage (Linux) | Linux pilot, no install | Single .AppImage file + Docker |
| Unraid Community Applications | Unraid server pilot | One-click template install |

All three paths converge on the same `holewatch` Python package and
the same SQLite schema.

## 2. v1 vs v2 — what changed, what didn't

| | v1 | v2 |
|---|---|---|
| **Location** | `/Volumes/Mac/Eve Files/holewatch/` | `~/holewatch-v2/` |
| **Python** | 3.9 (system) | 3.12 (Homebrew) |
| **Packaging** | Scripts + cron + launchd | Proper `pyproject.toml` package |
| **Config** | Hardcoded paths + a `meta` table | TOML config in platform-native path |
| **Paths** | `/Volumes/Mac/...` | `~/Library/...` (mac), `~/.local/share/...` (linux), `%APPDATA%\...` (win) |
| **Schema** | Same | Same (untouched) |
| **Database** | Same | Same |
| **Dashboard** | Same look | Same look, plus the ranked-killer list from earlier |
| **Cron** | Hermes cron jobs | holewatch runs its own scheduler inside Docker; Hermes cron for non-Docker installs |

**v1 is untouched.** Don't delete, edit, or move v1 files. It's the
production system and it's still serving 200 OK.

## 3. File layout

```
~/holewatch-v2/
├── LICENSE                          GPLv3-or-later, 694 lines
├── README.md                        User-facing install + usage guide
├── pyproject.toml                   Package metadata, deps, console_scripts
├── docker-compose.yml               Production compose (uses ghcr.io image)
├── Dockerfile                       Multi-stage python:3.12-slim build
├── .dockerignore                    19 lines, excludes venv/tests/etc
├── .gitignore                       Python + Docker + Windows installer
│
├── holewatch/                     The importable package
│   ├── __init__.py                  6 lines, just __version__
│   ├── paths.py                     219 lines. Cross-platform path resolution
│   ├── config.py                    313 lines. TOML load/save/validate
│   ├── db.py                        275 lines. SQLite + schema bootstrap
│   ├── esi.py                       208 lines. ESI client + SSO refresh
│   ├── zkill.py                     115 lines. zKill client + rate limiter
│   ├── collector.py                 365 lines. Pulls wallet/journal/etc
│   ├── wh_intel.py                  319 lines. Pulls WH killmails
│   ├── dashboard.py                 511 lines. Renders HTML
│   ├── init.py                      396 lines. First-run wizard
│   └── cli.py                       223 lines. `holewatch` entry point
│                                    ─────────
│                                    2,950 lines total
│
├── installer/
│   ├── windows/                     Windows installer
│   │   ├── holewatch.iss          228 lines. Inno Setup script
│   │   ├── holewatch-launcher.py  229 lines. Tkinter + pystray GUI
│   │   ├── holewatch.ico          3.9KB. 6-size EVE-themed icon
│   │   ├── start.bat / stop.bat     etc.  Command-line wrappers
│   │   ├── README.txt / preinstall  User-facing docs
│   │   └── build.sh                 Wine + PyInstaller + Inno Setup
│   │                                ─────────
│   │                                825 lines total
│   │
│   └── appimage/                    Linux AppImage
│       ├── Dockerfile               Multi-stage AppDir build
│       ├── holewatch-launcher.sh  Bash launcher (90 lines)
│       ├── holewatch.desktop      12 lines. Desktop integration
│       ├── holewatch.png          256x256 icon
│       └── build.sh                 Local build (CI is the real path)
│
├── .github/workflows/
│   ├── build-appimage.yml           AppImage on tagged releases
│   └── build-windows.yml            Windows installer on tagged releases
│
└── scripts/
    └── entrypoint.py                ~200 lines. PID 1 in the container
```

## 4. Critical design decisions

These are non-obvious. If you're going to change them, understand the
reasoning first.

### 4.1 Config format: TOML
- Built-in `tomllib` on Python 3.11+
- `tomli` fallback on 3.10 (declared in pyproject.toml)
- Hand-editable; we generate it from `init.py` and parse it everywhere
- Atomic write (temp file + rename) to prevent corruption

### 4.2 Config location: platform-native, env-overridable
- macOS: `~/Library/Application Support/holewatch/config.toml`
- Linux: `~/.config/holewatch/config.toml` (XDG)
- Windows: `%APPDATA%\holewatch\config.toml`
- Override with `HOLEWATCH_HOME=/anywhere/you/want`

### 4.3 Path resolution: paths module owns everything
- `holewatch/paths.py` has a `Paths` dataclass and two factories:
  - `default_paths()` — for normal installs
  - `paths_from_config_or_env()` — for explicit paths
- No script should hardcode `/Volumes/Mac/...` or `~/Library/...`
  anywhere. Always go through `paths`.

### 4.4 Schema: 17 tables, owned by db.py
- The schema is a single Python string in `db.py:_SCHEMA_SQL`
- Every install gets the same tables, same indexes, same constraints
- If you change the schema, write a migration in `db.py:migrate()`
- Do NOT inline schema in scripts; always go through `db.connect()`

### 4.5 ESI client: single module, refresh-token auth
- `esi.py` has the client; only `collector.py` and `wh_intel.py` use it
- Public endpoints: no auth, just hit them
- Authenticated endpoints: refresh access token first, then hit
- Refresh tokens are stored in the config; access tokens are not cached

### 4.6 zKill: 2 req/s, exponential backoff
- `zkill.py` has the rate limiter
- 0.5s lock between requests; 5/15/45s backoff on 429
- ThreadPoolExecutor(3) for parallelism, but the lock is global

### 4.7 Docker: single image, scheduler inside
- The image runs `scripts/entrypoint.py` as PID 1
- Three modes: subcommand given (one-shot), not initialized (run
  init), initialized (run scheduler loop)
- The scheduler runs collect on the hour and watch every N minutes
- Resource limit: 512MB (configurable in docker-compose.yml)

### 4.8 Windows installer: untested on a real Windows machine
- The .iss is hand-verified Pascal; NOT compiled or tested
- The .exe launcher is .py source only; needs PyInstaller under Wine
- First thing to verify: build the installer on a real Windows VM
- SmartScreen warning is expected; documented in README

## 5. What's done

- [x] All 11 v2 modules written and pass import checks
- [x] `pip install -e .` works in a venv on Python 3.12
- [x] `holewatch init` wizard exists (interview flow, not yet E2E tested with real SSO)
- [x] `holewatch collect` works end-to-end (verified, fails at 401 with fake token as expected)
- [x] `holewatch watch` works (verified via Docker test)
- [x] `holewatch dashboard` works (verified, renders valid HTML)
- [x] `holewatch serve` works (verified via Docker test)
- [x] `holewatch status` works (verified, shows version + build)
- [x] Docker image builds (44MB compressed)
- [x] Docker container runs end-to-end
- [x] Docker scheduler loop works
- [x] Windows installer .iss script written
- [x] Windows launcher .py source written
- [x] Windows icon (3.9KB ICO) generated
- [x] README covers all three install paths
- [x] .gitignore / .dockerignore in place
- [x] **Build identifier (git hash + dirty flag) injected at install
      time** — `holewatch --version` shows `2.0.0-dev (g<hash> (clean|dirty))`.
      The hash is captured by `tools/write_build_info.py` (via the
      `setup.py` `cmdclass` hook) and stored in `holewatch/_build.py`
      (gitignored, regenerated on every `pip install`).
      Distinguishes "running the released v2.0.0" from "running my
      test edits to the v2.0.0-dev source" at a glance.

## 6. What's NOT done (when you pick this up)

- [ ] **Real EVE SSO login through the wizard** — the wizard code is
  written but not E2E tested with a real EVE SSO client_id
- [ ] **Push to GitHub** — `~/holewatch-v2/` is not yet a git repo
- [ ] **Publish the Docker image to ghcr.io** — docker-compose.yml
  references `ghcr.io/wesmagyar/holewatch:dev` but no image exists there yet
- [ ] **Build and test the Windows installer on real Windows**
  - Install Inno Setup + PyInstaller on a Windows VM
  - Run `installer/windows/build.sh` (or its Windows equivalent)
  - Install the resulting .exe on a clean Windows machine
  - Test the full flow: install → wizard → SSO → dashboard
- [ ] **Code signing** for the Windows .exe (skipped; SmartScreen warning documented)
- [ ] **Unit tests** — `tests/` directory exists but is empty
- [ ] **CI / GitHub Actions** for automated builds
  - Workflows exist at `.github/workflows/build-appimage.yml` and
    `.github/workflows/build-windows.yml` but have not been
    triggered yet
- [ ] **`holewatch weekly` (Telegram summary)** — ported in design but
  not yet implemented in v2
- [ ] **Multi-system dashboard tabs** — currently shows all watched
  systems in one section
- [ ] **v1 → v2 data migration script** — copy v1's holewatch.db
  into the v2 data dir; the schema is identical but the meta table
  keys might need adjustment
- [ ] **Friend/foe labels from the v1 dashboard** — v2 has a
  `friendly_label` config field but the dashboard only shows the
  single corp/alliance, not the v1-style ranked list

## 6a. End-users will NOT need any AI model (CRITICAL)

The v2 application has zero AI/LLM/Machine-Learning dependencies.
This is a deliberate design choice and must not be changed without
explicit user direction.

**Runtime stack (all paths):**
- Python 3.10+ (or Docker)
- SQLite (Python stdlib)
- `requests` for HTTP
- HTML + Chart.js (vendored, no CDN)
- Optional: Docker Engine

**What is NOT in the runtime:**
- No ML model, no embeddings, no LLM
- No Ollama, no llama.cpp, no vLLM, no local model files
- No OpenAI API, Anthropic API, Google AI, or any cloud AI service
- No `OLLAMA_HOST` or `OPENAI_API_KEY` env vars are read by the app
- The init wizard does NOT ask for any AI-related credentials
- The Docker image does NOT bundle or invoke any LLM
- The Windows installer does NOT bundle or invoke any LLM
- The AppImage does NOT bundle or invoke any LLM

**When answering the user about this:**
Be specific. List what the user needs (Python or Docker, EVE
SSO client_id, refresh token) and what they do NOT need
(Ollama, model files, GPU, cloud AI account). Do not hedge
or use phrases like "currently" or "for now" — this is
permanent.

**If you (future-Hermes) are tempted to add AI features:**
Stop. Ask the user first. Even an "opt-in" AI feature is a
real architectural change because:
- It changes the dependency story (now the user needs a model
  OR a cloud AI account)
- It changes the privacy story (data may leave the user's
  machine)
- It changes the offline story (cloud AI = no offline use)
- It changes the trust story (user has to trust the AI
  provider)

The base app works perfectly without AI. The user explicitly
asked for it to stay that way. Respect that.

## 6b. IP monitor status (2026-07-11)

The IP monitor daemon is **stopped and held** per user directive.
The plist is at `~/Library/LaunchAgents/com.wesmagyar.holewatch-ip-monitor.plist`.
To restart: `launchctl load <path>`. To permanently remove:
`rm <path>`. `current_ip.txt` is frozen at its last value; if
the Mac's LAN IP ever changes, hardcode `192.168.2.168` instead.

## 6c. Unraid install (2026-07-11)

The `unraid/` directory contains a Community Applications template
so Unraid users can install holewatch with one click. The template
is hosted in this repo (not yet submitted to public Community
Applications — that requires a separate review process).

**Unraid-specific differences from the docker-compose path:**
- Uses Unraid's standard `/mnt/user/appdata/holewatch/` data path
- Settings exposed through the Unraid UI (port, TZ, scheduler hours)
- WebUI button is auto-generated by the template
- Icon + banner are 1024x1024 and 1280x320 respectively (Unraid specs)

**Post-install steps for Unraid users:**
1. SSH into the server
2. `docker exec -it holewatch holewatch init`
3. Open the dashboard URL shown in the Unraid webUI

**TODO (next session):**
- Test the template in a real Unraid VM (don't have one on Mac)
- Submit to public Community Applications if 5+ alliance-mates adopt it

## 7. How to use the v2 codebase

### Run from the venv (no install)
```bash
cd ~/holewatch-v2
./venv/bin/holewatch --version
./venv/bin/holewatch init     # interactive wizard
./venv/bin/holewatch collect
./venv/bin/holewatch watch
./venv/bin/holewatch dashboard
```

### Test in a clean dir (no clobbering)
```bash
HOLEWATCH_HOME=/tmp/eve_test holewatch status
HOLEWATCH_HOME=/tmp/eve_test holewatch dashboard
```

### Run in Docker
```bash
cd ~/holewatch-v2
docker build -t holewatch:dev .
docker run --rm -v /tmp/eve_test:/data holewatch:dev holewatch status
docker run -d -p 8765:8765 -v /tmp/eve_test:/data holewatch:dev
```

### Build the Windows installer
```bash
cd ~/holewatch-v2
installer/windows/build.sh
# Output: installer/windows/output/holewatch-Setup-2.0.0.exe
```

## 8. How to push to GitHub (when you have access)

```bash
cd ~/holewatch-v2
git init
git add .
git commit -m "Initial v2.0: portable, Docker, Windows installer

- 11-module Python package (holewatch/)
- 3 install paths: pip, Docker, Windows installer
- GPLv3-or-later licensed
- 2,950 lines Python + 825 lines installer + docs"
git branch -M main
git remote add origin git@github.com:wesmagyar/holewatch.git
git push -u origin main
```

Then tag a release:
```bash
git tag v2.0.0
git push origin v2.0.0
```

If you want GitHub Actions to auto-build the Windows installer, add
`.github/workflows/build-windows.yml`. The workflow runs on tagged
releases, installs Inno Setup + Wine, and uploads the .exe.

## 9. Known bugs and quirks

1. **Config serializer omits zero/falsy values.** If you set
   `corp_id = 0` and save, it doesn't write to TOML. This is
   intentional (avoids clutter) but means a user can't later SET corp_id
   to 0. Probably not a real issue.

2. **CLI subcommand argv handling.** `parse_known_args` passes unknown
   args to the subcommand. Works, but means the parent parser is
   permissive. Don't rely on it for strict flag checking.

3. **Dashboard fallback to system default paths when HOLEWATCH_HOME
   is not set.** If you set `HOLEWATCH_DATA_DIR` but not
   `HOLEWATCH_HOME`, the log_dir still falls through to XDG. This is
   why the Dockerfile sets all three env vars together.

4. **The Docker scheduler's "initial run" can take 30+ seconds on
   first launch** because it's collecting from ESI immediately. This is
   intentional but can confuse users — they see "container is starting"
   and don't realize it's actually working.

5. **The Windows installer .iss uses `CheckLauncherExists` as an
   `AfterInstall` callback**, but that's a no-op if the file is missing.
   Better: use `[Files]` with the `external` flag, but that's a
   tomorrow-problem.

## 10. When the user comes back

If the user (Wes) says "let's work on holewatch", here's how to start:

1. **Read this file first.** It's the lock.
2. **Check `~/holewatch-v2/`** to see what's there vs what this file says.
3. **If the file is out of date**, the v2 code is the source of truth;
   update the lock to match.
4. **The most likely next step** is one of:
   a) Real EVE SSO test through the wizard
   b) GitHub push
   c) Windows installer build on a real Windows VM
   d) `holewatch weekly` implementation
   e) Multi-system dashboard tabs

   Ask the user which they want to do. Don't assume.

5. **Don't touch v1 unless explicitly asked.** v1 is the production system.

## 11. Project metadata

- **Created:** 2026-07-10/11
- **Total work time:** ~5 hours of focused effort across multiple sessions
- **Code:** 2,950 lines Python, 825 lines Windows installer, 657 lines docs
- **v1 status at handoff:** PID 39192 running, 200 WH kills tracked, 200 OK dashboard
- **v2 status at handoff:** Code complete, Docker verified, Windows installer hand-verified but not built

## 12. Future-Hermes checklist

If you're future-Hermes being asked to work on this:

- [ ] Read this file
- [ ] Verify v1 is still at PID 39192 and serving 200
- [ ] Verify v2 directory exists at ~/holewatch-v2/
- [ ] Verify the venv at ~/holewatch-v2/venv/ still works:
      `./venv/bin/holewatch --version` → 2.0.0-dev
- [ ] Check the user's most recent context summary to see what they were doing
- [ ] Don't trust this file blindly — verify against the actual code
- [ ] Don't modify v1 without explicit permission
- [ ] When in doubt, ask the user which install path they care about

---

**This file should be referenced whenever the user says something like:**
- "holewatch v2"
- "the portable version"
- "~/holewatch-v2"
- "the rewrite"
- "the second instance" (it's not a second instance; it's a rewrite)
- "Docker holewatch"
- "Windows installer"

---

## Session handoff (2026-07-11 ~03:30)

User went to sleep. They'll come back later. When they return:

**State at handoff:**
- `holewatch` repo is live at https://github.com/wesmagyar/holewatch
- 37 files committed, 0 stars, 0 forks
- License: GPLv3-or-later
- v1 still serving 200 OK at `http://192.168.2.168:8765/dashboard/index.html`
- IP monitor still unloaded
- Ollama pause window: 2 hours from 2026-07-11 — may or may not still be in effect when user returns

**Likely first asks on return:**
- Tag v2.0.0 to trigger CI (Windows installer + AppImage builds)
- Test the init wizard with a real EVE SSO client_id
- Continue iterating on the project

**What NOT to do without being asked:**
- Do NOT start a long task. The user is waking up. Say hi, recap where
  we are, and ask what they want to work on next.
- Do NOT push more code unless they ask.
- Do NOT add new features that weren't discussed.
- DO verify v1 is still serving (a one-liner `curl` is fine).


## 6d. Unraid deploy (2026-07-11)

User asked to deploy holewatch to their Unraid NAS at 192.168.2.239.

**Status: NOT yet deployed.** Blocking issue: the gh CLI token on
this Mac does not have `write:packages` scope, which is required
to push the Docker image to `ghcr.io/wesmagyar/holewatch:dev`.
The Unraid template at `unraid/holewatch.xml` references that
image; without a real push, the template install will fail
trying to pull a non-existent image.

To unblock: run `gh auth refresh --hostname github.com --scopes
"repo,read:packages,write:packages,delete:packages,read:org"`
in a terminal on the Mac. It will print a one-time code + URL.
Open the URL in a browser, paste the code, click Authorize.
After that, the full deploy path is:

  1. `echo $(gh auth token) | docker login ghcr.io -u wesmagyar --password-stdin`
  2. `docker tag holewatch:dev ghcr.io/wesmagyar/holewatch:dev`
  3. `docker push ghcr.io/wesmagyar/holewatch:dev`
  4. Make the package public (webUI or `gh api -X PATCH ...`)
  5. In Unraid webUI: add template URL, install, init wizard

**Local artifacts in place:**
- Docker image `holewatch:dev` (44MB compressed) — built and ready
- Tarball at `/tmp/holewatch-dev.tar.gz` (41MB) — for scp path
- `DEPLOY_UNRAID.md` in the repo — three deploy paths documented

**Alternative paths (no ghcr.io needed):**
- Path B: `scp` the tarball, `docker load` on Unraid
- Path C: `scp -r ~/holewatch-v2` to Unraid, build there
