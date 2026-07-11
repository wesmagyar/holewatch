"""
holewatch.cli
---------------
The ``holewatch`` console-script entry point. Subcommands:

  init       First-run setup wizard
  collect    Pull character data from ESI
  watch      Pull WH killmail data from zKillboard
  dashboard  Render the HTML dashboard
  serve      Start the dashboard web server
  status     Show install state + recent activity
  all        Run collect + watch + dashboard in sequence

Usage:
  holewatch init
  holewatch collect --since 7
  holewatch watch --system 31001097
  holewatch serve --port 8765
"""

from __future__ import annotations

import argparse
import http.server
import os
import socketserver
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .config import load as load_config
from . import paths as paths_mod
from . import __version__, build_info


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------

class _SilentHandler(http.server.SimpleHTTPRequestHandler):
    """A quieter http.server that only logs errors."""
    def log_message(self, format: str, *args) -> None:
        # Send to stderr only on errors (4xx, 5xx)
        if args and isinstance(args[0], str) and (args[0].startswith("4") or args[0].startswith("5")):
            super().log_message(format, *args)


def cmd_serve(args: argparse.Namespace) -> int:
    from . import paths as paths_mod
    p = paths_mod.paths_from_config_or_env(args.config)
    p.ensure()
    if not p.config_file.exists():
        print("Not initialized — run `holewatch init` first.", file=sys.stderr)
        return 1
    cfg = load_config(p.config_file)
    host = args.host or cfg.ui.host
    port = args.port or cfg.ui.port
    # Always serve from the data dir's dashboard_dir so the user sees
    # the right HTML.
    os.chdir(p.dashboard_dir)
    print(f"Serving {p.dashboard_dir} on http://{host}:{port}/")
    print(f"  Dashboard: http://{host}:{port}/")
    print("  Press Ctrl-C to stop.")
    try:
        with socketserver.TCPServer((host, port), _SilentHandler) as httpd:
            httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    except OSError as e:
        print(f"Failed to bind {host}:{port}: {e}", file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------

def cmd_status(args: argparse.Namespace) -> int:
    p = paths_mod.paths_from_config_or_env(args.config)
    print("holewatch status")
    print("=" * 40)
    print(f"  Version:        {__version__}")
    print(f"  Build:          {build_info()}")
    print(f"  Config file:    {p.config_file}")
    print(f"  Data dir:       {p.data_dir}")
    print(f"  Database:       {p.db_path}")
    print(f"  Dashboard:      {p.dashboard_dir}")
    print(f"  Logs:           {p.log_dir}")
    print()

    if not p.config_file.exists():
        print("  NOT INITIALIZED — run `holewatch init`")
        return 0

    cfg = load_config(p.config_file)
    print(f"  Character:      {cfg.character.name} (id={cfg.character.id})")
    print(f"  Corp:           id={cfg.character.corp_id}")
    print(f"  Alliance:       id={cfg.character.alliance_id}")
    print(f"  SSO client:     {'set' if cfg.character.client_id else 'NOT SET'}")
    print(f"  Refresh token:  {'set' if cfg.character.refresh_token else 'NOT SET'}")
    print(f"  Web bind:       {cfg.ui.host}:{cfg.ui.port}")
    print(f"  Watched sys:    {len(cfg.watched_systems)} configured")
    for ws in cfg.watched_systems:
        print(f"    - {ws.name} (id={ws.id})  {ws.label}")
    print()

    if not p.db_path.exists():
        print("  Database file does not exist yet.")
        return 0
    try:
        conn = db.connect(p.db_path)
        runs = conn.execute("SELECT COUNT(*) AS c FROM run").fetchone()["c"]
        last_run = conn.execute(
            "SELECT run_ts, kind FROM run ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        wh_kills = conn.execute("SELECT COUNT(*) AS c FROM wh_kill").fetchone()["c"]
        wh_last = db.get_meta(conn, "wh_intel_last_run")
        print(f"  Collector runs: {runs}")
        if last_run:
            print(f"  Last run:       {last_run['run_ts']} ({last_run['kind']})")
        print(f"  WH kills:       {wh_kills}")
        print(f"  WH last fetch:  {wh_last or 'never'}")
        conn.close()
    except Exception as e:
        print(f"  Database error: {e}")
    return 0


# ---------------------------------------------------------------------------
# all
# ---------------------------------------------------------------------------

def cmd_all(args: argparse.Namespace) -> int:
    """Run collect + watch + dashboard in sequence."""
    from . import collector, wh_intel, dashboard
    p = paths_mod.paths_from_config_or_env(args.config)
    if not p.config_file.exists():
        print("Not initialized — run `holewatch init` first.", file=sys.stderr)
        return 1
    cfg = load_config(p.config_file)

    print("[1/3] collect")
    rc = collector.run(cfg, p, since_days=args.since)
    if rc == 0:
        print("  collect failed", file=sys.stderr)
        return 1
    print("[2/3] watch")
    n = wh_intel.run(cfg, p, min_interval=0)  # no skip guard in 'all' mode
    print(f"  fetched {n} new kills")
    print("[3/3] dashboard")
    out = dashboard.render(cfg, p)
    print(f"  {out}")
    return 0


# ---------------------------------------------------------------------------
# Main dispatch
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """Entry point. Reads from sys.argv if argv is None."""
    if argv is None:
        argv = sys.argv[1:]
    parser = argparse.ArgumentParser(
        prog="holewatch",
        description="EVE wormhole intel + personal dashboard",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{__version__} ({build_info()})",
    )
    parser.add_argument("--config", type=str, default=None,
                        help="Path to config.toml (overrides default location)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="First-run setup wizard")
    sub.add_parser("collect", help="Pull character data from ESI")
    sub.add_parser("watch", help="Pull WH killmails from zKillboard")
    sub.add_parser("dashboard", help="Render the HTML dashboard")

    serve = sub.add_parser("serve", help="Start the dashboard web server")
    serve.add_argument("--host", type=str, default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--config", type=str, default=None)

    sub.add_parser("status", help="Show install state + recent activity")

    all_p = sub.add_parser("all", help="collect + watch + dashboard")
    all_p.add_argument("--since", type=int, default=30)
    all_p.add_argument("--config", type=str, default=None)

    # argv looks like ['dashboard'] or ['collect', '--since', '7'].
    # parse_known_args lets the parent parser consume the subcommand
    # and pass any unknown args through to the subcommand.
    args, sub_argv = parser.parse_known_args(argv)

    if args.command == "init":
        from . import init as init_mod
        return init_mod.main(sub_argv)
    if args.command == "collect":
        from . import collector
        return collector.main(sub_argv)
    if args.command == "watch":
        from . import wh_intel
        return wh_intel.main(sub_argv)
    if args.command == "dashboard":
        from . import dashboard as dash_mod
        return dash_mod.main(sub_argv)
    if args.command == "serve":
        # The serve parser is unique; re-parse for it
        serve_parser = sub.choices["serve"]
        serve_args = serve_parser.parse_args(sub_argv)
        return cmd_serve(serve_args)
    if args.command == "status":
        return cmd_status(args)
    if args.command == "all":
        all_parser = sub.choices["all"]
        all_args = all_parser.parse_args(sub_argv)
        return cmd_all(all_args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
