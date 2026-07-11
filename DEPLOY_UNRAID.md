# Deploy holewatch to Unraid

Three paths. Pick one. The image is `holewatch:dev`, currently 41MB
compressed as a tarball at `/tmp/holewatch-dev.tar.gz` on the Mac.

## Path A — Push to ghcr.io, install via template (cleanest)

This is what the Unraid Community Applications template at
`unraid/holewatch.xml` is set up for. After this, your Unraid pulls
the image from GitHub (public, no auth needed) and starts the container.

### Step 1: Refresh the gh token with package scopes

This is a one-time setup. Run on the Mac:

```bash
gh auth refresh --hostname github.com --scopes "repo,read:packages,write:packages,delete:packages,read:org"
```

It will print a code and a URL. Open the URL in a browser, paste the
code, click Authorize.

### Step 2: Login to ghcr.io

```bash
echo "$GH_TOKEN" | docker login ghcr.io -u wesmagyar --password-stdin
```

Or use `gh auth token`:

```bash
gh auth token | docker login ghcr.io -u wesmagyar --password-stdin
```

### Step 3: Tag and push

```bash
docker tag holewatch:dev ghcr.io/wesmagyar/holewatch:dev
docker push ghcr.io/wesmagyar/holewatch:dev
```

The push takes 1-2 minutes on a typical connection.

### Step 4: Make the package public (so Unraid can pull without auth)

After the push, by default the package is private. Make it public:

1. Go to https://github.com/users/wesmagyar/packages/container/holewatch/settings
2. Scroll to "Danger Zone" → "Change package visibility" → Public
3. Confirm

OR via API:

```bash
gh api -X PATCH /user/packages/container/holewatch \
    -H "Accept: application/vnd.github+json" \
    -f visibility=public
```

### Step 5: Install via Unraid webUI

1. Log into Unraid webUI (http://192.168.2.239 or whatever your IP is)
2. **Apps** → **Settings** (gear icon) → add this to "Template Repositories":
   ```
   https://raw.githubusercontent.com/wesmagyar/holewatch/main/unraid/holewatch.xml
   ```
3. **Apps** → search "holewatch" → click **Install**
4. Default settings are fine. Click **Apply**.
5. Container starts; you can verify in the **Docker** tab.

### Step 6: Run the init wizard

After install, the container is up but uninitialized. Run the wizard
via SSH or the Unraid web terminal:

```bash
docker exec -it holewatch holewatch init
```

This walks you through:
- Where to store data (default `/data` inside container = `/mnt/user/appdata/holewatch` on Unraid)
- EVE SSO credentials (you'll register an app at https://developers.eveonline.com/ first)
- A system to watch for WH intel (e.g. J132737 for CNG)

### Step 7: Verify

Open the dashboard at `http://192.168.2.239:8765/` (or whatever port you
chose in the template settings). You should see "Not initialized" because
init just finished, but no errors. Run `holewatch collect` and
`holewatch dashboard` once and the dashboard should populate.

## Path B — scp the tarball, import on Unraid

If you don't want to involve ghcr.io (e.g. testing only, don't want a
public package), this path works.

### Step 1: Copy the tarball to Unraid

```bash
# On the Mac
scp /tmp/holewatch-dev.tar.gz wesmagyar@192.168.2.239:/tmp/
```

### Step 2: SSH in and load

```bash
# On the Mac
ssh wesmagyar@192.168.2.239

# Now on the Unraid shell
docker load < /tmp/holewatch-dev.tar.gz
# Verify:
docker images | grep holewatch
```

### Step 3: Start the container

```bash
docker compose -f /path/to/docker-compose.yml up -d
```

(You need a copy of `docker-compose.yml` on Unraid. Either `scp` it
from the Mac, or build directly on Unraid by `scp`-ing the source dir
and running `docker build` there.)

## Path C — Build on Unraid

Skip the pre-built image entirely. Build from source on Unraid.

### Step 1: Copy the source

```bash
# On the Mac
scp -r ~/holewatch-v2 wesmagyar@192.168.2.239:/mnt/user/appdata/
```

### Step 2: SSH in and build

```bash
ssh wesmagyar@192.168.2.239
cd /mnt/user/appdata/holewatch-v2
docker build -t holewatch:dev .
```

### Step 3: Run

```bash
mkdir -p /mnt/user/appdata/holewatch
docker run -d \
    --name holewatch \
    --restart unless-stopped \
    -p 8765:8765 \
    -v /mnt/user/appdata/holewatch:/data \
    holewatch:dev
```

### Step 4: Init

```bash
docker exec -it holewatch holewatch init
```

## What "deployed successfully" looks like

You can verify on the Unraid shell:

```bash
docker ps | grep holewatch
# Should show the container running

docker exec holewatch holewatch status
# Should show:
#   Version:        2.0.0-dev
#   Build:          g<hash> (clean|dirty)
#   Config file:    /data/config.toml
#   Data dir:       /data
#   Database:       /data/holewatch.db
#   ...
#   NOT INITIALIZED — run `holewatch init`

docker logs holewatch
# Should show "holewatch container starting" and the scheduler loop
```

And in a browser on the same LAN:

```
http://<unraid-ip>:8765/
```

If the page loads (even with a "not initialized" message), the deploy
worked.

## Troubleshooting

**Image pull fails (Path A):** "unauthorized" or "pull access denied" means the
package is still private. Repeat Step 4 of Path A.

**Container starts but immediately exits:** `docker logs holewatch` will show
why. Common causes: data dir permissions (Unraid's appdata path needs the
container's user to own it), port already in use.

**Init wizard can't open browser:** Unraid containers don't have a browser.
You need to copy the SSO URL from the wizard output, open it on YOUR
machine (not Unraid), approve, and paste the code back.

**Dashboard port already in use:** In the Unraid template, change the
"Dashboard Port" Config from 8765 to something else (e.g. 8800).
