# holewatch for Unraid

This directory contains the Unraid Community Applications template
for holewatch. Unraid users can install holewatch through the
CA plugin with one click.

## Install via Community Applications

1. Open your Unraid webUI
2. Go to **Apps** → **Settings** (the gear icon at top right)
3. Paste this URL under "Template Repositories":
   ```
   https://raw.githubusercontent.com/wesmagyar/holewatch/main/unraid/holewatch.xml
   ```
4. Click **Save**
5. Go back to **Apps** → search for "holewatch"
6. Click **Install** on the holewatch app
7. Adjust settings if needed (the defaults are sane)
8. Click **Apply**

That's it. The container will start and serve the dashboard on the
host port you chose (default 8765).

## First run

After the container starts:

1. Open a terminal on your Unraid server (or use the Unraid web terminal plugin)
2. Run the init wizard to set up your EVE SSO credentials:
   ```bash
   docker exec -it holewatch holewatch init
   ```
3. Open the dashboard at `http://<your-unraid-ip>:8765/`

The wizard asks for:
- Your EVE character name
- Your EVE SSO app client_id (register at https://developers.eveonline.com/)
- A system you want to watch for wormhole intel

## Where data lives

By default, holewatch stores everything in:

```
/mnt/user/appdata/holewatch/
├── config.toml           your settings
├── holewatch.db        the SQLite database
├── dashboard/            generated HTML files
└── logs/                 cron output
```

This is the standard Unraid appdata path. If you change it, make
sure the new path is on a drive that's always on (cache preferred,
array is fine).

## Files in this directory

| File | Purpose |
|---|---|
| `holewatch.xml` | The Community Applications template |
| `holewatch.png` | 1024x1024 app icon |
| `holewatch-banner.png` | 1280x320 banner image |
| `README.md` | This file |

## Why use this instead of docker-compose?

Both work. The Unraid template gives you:

- A real "App" entry in the Unraid webUI (with icon, category, version)
- One-click install, update, uninstall
- Settings managed through the Unraid UI instead of editing YAML
- The community applications plugin handles dependencies

If you prefer editing YAML by hand, you can also use the
`docker-compose.yml` from the project root — Unraid is just Linux
with Docker, and `docker compose up -d` works fine.

## How to update the template

When you push a new version to the GitHub repo:

1. Update the `Changes` section in `holewatch.xml` with a new
   entry (date + version + bullet list)
2. Commit and push to `main`
3. The Unraid webUI will detect the change on next refresh
4. Users get an "Update available" badge on the app tile

## Submitting to Community Applications

If you want holewatch to show up in the public Community Applications
listing (visible to all Unraid users, not just people who add our
template URL):

1. Create an account at the Unraid forums
2. Go to the Community Applications section
3. Submit the template URL
4. Wait for review

That's a separate process from hosting the template in our own repo.
We can submit later — for now, this template is enough for our
alliance-mates.
