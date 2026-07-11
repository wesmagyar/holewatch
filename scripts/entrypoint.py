"""
holewatch Docker entrypoint.

This script runs as PID 1 in the container. Its job is to:

  1. Set the default data dir to /data (a bind-mounted volume)
  2. If no config exists, run `holewatch init` interactively (or fail
     with a helpful message if stdin isn't a TTY)
  3. Otherwise, run the scheduler loop:
       - collector twice a day
       - watch every 10 minutes
       - serve the dashboard in the foreground

Override the entrypoint to skip the scheduler: e.g.
  docker run ... holewatch status
  docker run ... holewatch dashboard
  docker run ... bash
"""

import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


DATA_DIR = Path(os.environ.get("HOLEWATCH_DATA_DIR", "/data"))
LOG_DIR = DATA_DIR / "logs"
COLLECTOR_HOURS = [int(h) for h in os.environ.get("HOLEWATCH_COLLECTOR_HOURS", "4,16").split(",")]
WATCH_INTERVAL_MIN = int(os.environ.get("HOLEWATCH_WATCH_INTERVAL_MIN", "10"))
WATCH_MIN_INTERVAL_MIN = int(os.environ.get("HOLEWATCH_WATCH_MIN_INTERVAL_MIN", "8"))
DASHBOARD_PORT = os.environ.get("HOLEWATCH_DASHBOARD_PORT", "8765")
DASHBOARD_HOST = os.environ.get("HOLEWATCH_DASHBOARD_HOST", "0.0.0.0")


def log(msg: str) -> None:
    """Print to stdout (Docker captures this as container logs)."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{ts}] {msg}", flush=True)


def run_subprocess(cmd: list[str], *, timeout: int | None = None) -> int:
    """Run a command, log output, return exit code."""
    log(f"$ {' '.join(cmd)}")
    try:
        result = subprocess.run(cmd, timeout=timeout, check=False)
        return result.returncode
    except subprocess.TimeoutExpired:
        log(f"  TIMEOUT after {timeout}s")
        return 124


def already_initialized() -> bool:
    """True if the data dir has a config and a DB."""
    config = DATA_DIR / "config.toml"
    db_file = DATA_DIR / "holewatch.db"
    return config.exists() and db_file.exists()


def ensure_dirs() -> None:
    """Create the data dirs and fix permissions.

    The bind-mounted /data may be owned by a different user (the host
    user) when the container starts. We chown it to evetracker so we
    can write to it. This is a no-op if it's already owned.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Chown the data dir to the current user. Safe to do every start.
    try:
        import os as _os
        uid = _os.getuid()
        gid = _os.getgid()
        for p in [DATA_DIR,
                  DATA_DIR / "logs",
                  DATA_DIR / "dashboard",
                  DATA_DIR / "cache",
                  DATA_DIR / "backups"]:
            p.mkdir(parents=True, exist_ok=True)
            _os.chown(p, uid, gid)
    except PermissionError:
        log(f"  (could not chown {DATA_DIR}; check bind-mount perms)")


def run_init_if_needed() -> int:
    """If the user hasn't initialized, run the wizard."""
    if already_initialized():
        log("Already initialized.")
        return 0
    if not sys.stdin.isatty():
        log("=" * 60)
        log("NOT INITIALIZED")
        log("=" * 60)
        log(f"No config found at {DATA_DIR}/config.toml")
        log("To set up holewatch, run the init wizard on the host:")
        log(f"  docker compose run --rm holewatch init")
        log("Or set the data dir to one that's already been initialized.")
        log("Exiting; container will keep restarting until you initialize.")
        return 0  # don't crash-loop
    log("First run — starting init wizard.")
    return run_subprocess(["holewatch", "init"])


def seconds_until_next_collect() -> int:
    """How long until the next collector HH:MM (in UTC, since the container
    clock is UTC)."""
    now = datetime.now(timezone.utc)
    for hour in sorted(COLLECTOR_HOURS):
        target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        if target > now:
            return int((target - now).total_seconds())
    # Past the last hour today — tomorrow at the first hour
    tomorrow = now.replace(hour=COLLECTOR_HOURS[0], minute=0, second=0, microsecond=0)
    tomorrow = tomorrow.replace(day=tomorrow.day + 1)
    return int((tomorrow - now).total_seconds())


def scheduler_loop() -> int:
    """The main loop. Runs collect/watch on schedule, then serves the dashboard."""
    # Catch SIGTERM for graceful shutdown
    stop = {"flag": False}
    def _term(*_):
        log("Got SIGTERM, shutting down...")
        stop["flag"] = True
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGINT, _term)

    # If the user wants the dashboard on a custom port, set the env var so
    # the dashboard command picks it up.
    os.environ["HOLEWATCH_DASHBOARD_PORT"] = DASHBOARD_PORT
    os.environ["HOLEWATCH_DASHBOARD_HOST"] = DASHBOARD_HOST

    # First, do an immediate collect + watch so the user has data right away
    log("Initial run: collect + watch + dashboard")
    run_subprocess(["holewatch", "collect"])
    run_subprocess(["holewatch", "watch", "--min-interval", "0"])
    run_subprocess(["holewatch", "dashboard"])

    next_collect_in = seconds_until_next_collect()
    next_watch_at = time.time() + WATCH_INTERVAL_MIN * 60
    log(f"Next collect in {next_collect_in//3600}h{(next_collect_in%3600)//60}m; "
        f"next watch in {WATCH_INTERVAL_MIN}m")

    while not stop["flag"]:
        # Sleep in 30s chunks so SIGTERM is responsive
        sleep_for = min(30, next_collect_in, max(0, next_watch_at - time.time()))
        if sleep_for > 0:
            time.sleep(sleep_for)
        if stop["flag"]:
            break

        # Watch on its schedule
        if time.time() >= next_watch_at:
            run_subprocess(["holewatch", "watch", "--min-interval", str(WATCH_MIN_INTERVAL_MIN)])
            next_watch_at = time.time() + WATCH_INTERVAL_MIN * 60

        # Collect on its schedule
        if time.time() >= time.time() - next_collect_in + next_collect_in:
            # Simpler: check if the next scheduled time has passed
            pass
        now = datetime.now(timezone.utc)
        if now.hour in COLLECTOR_HOURS and now.minute < 2 and not stop["flag"]:
            # Only run once per scheduled hour
            stamp = now.strftime("%Y-%m-%d-%H")
            marker = LOG_DIR / f"collect_{stamp}.done"
            if not marker.exists():
                run_subprocess(["holewatch", "collect"])
                marker.touch()
                next_collect_in = seconds_until_next_collect()

    return 0


def main() -> int:
    log("holewatch container starting")
    log(f"  data_dir: {DATA_DIR}")
    log(f"  collector hours (UTC): {COLLECTOR_HOURS}")
    log(f"  watch interval: {WATCH_INTERVAL_MIN}m (min {WATCH_MIN_INTERVAL_MIN}m)")
    log(f"  dashboard: {DASHBOARD_HOST}:{DASHBOARD_PORT}")

    ensure_dirs()

    # If the user passed a subcommand, just exec it (one-shot mode).
    # Prepend "holewatch" because that's what's in PATH.
    if len(sys.argv) > 1:
        sub = sys.argv[1:]
        # If the user already typed "holewatch <subcommand>" we don't
        # need to add it again.
        if sub[0] != "holewatch":
            sub = ["holewatch", *sub]
        log(f"One-shot mode: {' '.join(sub)}")
        return run_subprocess(sub)

    # Otherwise, init (if needed) and run the scheduler
    rc = run_init_if_needed()
    if rc != 0:
        return rc
    return scheduler_loop()


if __name__ == "__main__":
    sys.exit(main())
