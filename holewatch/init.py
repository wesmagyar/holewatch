"""
holewatch.init
----------------
First-run wizard. Asks the user for:
  - their EVE character
  - their EVE SSO app client_id
  - what directory to store data in
  - what system(s) to watch

And then:
  - saves config.toml
  - creates the data directories
  - bootstraps the SQLite schema
  - writes the user_* keys to the meta table

This is the only command a new user needs to run.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import sqlite3
import sys
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from . import db, esi, paths as paths_mod
from .config import Config, PathConfig, CharacterConfig, UIConfig, CollectionConfig, WatchedSystem, save, load


log = logging.getLogger("holewatch.init")


# EVE SSO scopes we need. This is the minimum to get character wallet,
# journal, skills, orders, etc. We do NOT request scopes we don't use.
REQUIRED_SCOPES = [
    "esi-wallet.read_character_wallet.v1",
    "esi-wallet.read_corporation_wallet.v1",
    "esi-characters.read_assets.v1",
    "esi-characters.read_orders.v1",
    "esi-characters.read_skillqueue.v1",
    "esi-characters.read_skills.v1",
    "esi-characters.read_contacts.v1",
    "esi-characters.read_industry_jobs.v1",
    "esi-characters.read_mail.v1",
    "esi-characters.read_contracts.v1",
    "esi-characters.read_chat_channels.v1",
    "esi-characters.read_notifications.v1",
    "esi-corporations.read_orders.v1",
    "esi-corporations.read_industry_jobs.v1",
    "esi-universe.read_structures.v1",
    "esi-search.v1",
]


# ---------------------------------------------------------------------------
# Prompts (with --yes / non-interactive fallback)
# ---------------------------------------------------------------------------

def _prompt(question: str, default: str = "", *, password: bool = False) -> str:
    suffix = f" [{default}]" if default else ""
    try:
        if password:
            import getpass
            val = getpass.getpass(f"{question}{suffix}: ").strip()
        else:
            val = input(f"{question}{suffix}: ").strip()
    except EOFError:
        val = ""
    return val or default


def _confirm(question: str, default_yes: bool = True) -> bool:
    suffix = "[Y/n]" if default_yes else "[y/N]"
    val = input(f"{question} {suffix}: ").strip().lower()
    if not val:
        return default_yes
    return val.startswith("y")


def _choose(items: list[str], prompt: str = "Choose:") -> int:
    for i, it in enumerate(items, 1):
        print(f"  {i}. {it}")
    while True:
        val = input(f"{prompt} [1]: ").strip() or "1"
        try:
            n = int(val)
            if 1 <= n <= len(items):
                return n - 1
        except ValueError:
            pass


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

def _default_data_dir() -> Path:
    p = paths_mod._platform_default_root()
    return p


def _ask_data_dir() -> Path:
    default = str(_default_data_dir())
    print()
    print(f"Where do you want to store holewatch data?")
    print(f"  Default: {default}")
    print(f"  (Pick a path that's stable — moving the data dir later is annoying.)")
    val = _prompt("Data directory", default)
    path = Path(val).expanduser().resolve()
    return path


def _ask_client_id() -> str:
    print()
    print("EVE SSO setup")
    print("-------------")
    print("You need an 'Application' registered with EVE Developers.")
    print("  1. Go to https://developers.eveonline.com/applications")
    print("  2. Click 'Create New Application'")
    print("  3. Connection Type: Authentication & API Access")
    print("  4. Scopes: select all the ones we listed above (or use a wildcard)")
    print("  5. Callback URL: http://localhost:8765/callback (we don't use it; the user pastes the code manually)")
    print("  6. Rights: pick any character")
    print()
    return _prompt("Client ID")


def _sso_exchange(cfg: Config) -> str:
    """Run the SSO flow, return the new refresh_token."""
    url = esi.build_authorization_url(cfg.character.client_id, REQUIRED_SCOPES)
    print()
    print("Open this URL in your browser, log in, and click 'Allow':")
    print(f"  {url}")
    print()
    if _confirm("Open in browser now?", default_yes=True):
        try:
            webbrowser.open(url)
        except Exception as e:
            print(f"  (Could not open browser: {e})")
    print("After you click 'Allow' your browser will redirect to a URL like:")
    print("  http://localhost:8765/callback?code=ABCDEF...")
    print("Paste the part after 'code=' here:")
    code = _prompt("Authorization code")
    if not code:
        raise RuntimeError("No code provided")
    # Exchange code for token
    try:
        token = esi.exchange_code_for_token(cfg.character.client_id, code.strip())
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"SSO exchange failed: {e.code} {body[:300]}")
    return token.refresh_token


def _ask_character_info(token: str, client_id: str) -> tuple[int, int, int, str, str, str]:
    """Use the access token to look up char, corp, alliance names + IDs.
    Returns (char_id, corp_id, alliance_id, char_name, corp_name, alliance_name)."""
    # First, decode the access token to get char_id and check it's valid.
    # The /verify/ endpoint tells us who we are.
    req = urllib.request.Request(
        f"{esi.SSO_BASE}/verify",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        verify = json.load(r)
    char_id = int(verify.get("CharacterID", 0))
    char_name = verify.get("CharacterName", "")
    if not char_id:
        raise RuntimeError(f"SSO verify did not return a character ID: {verify}")
    # Public ESI endpoints to get corp and alliance
    char = esi.esi_get(f"{esi.ESI_BASE}/characters/{char_id}/")
    if not char:
        raise RuntimeError(f"ESI /characters/{char_id}/ returned no data")
    corp_id = int(char.get("corporation_id", 0))
    alli_id = int(char.get("alliance_id") or 0)
    # Names
    corp_name = ""
    alli_name = ""
    if corp_id:
        d = esi.esi_get(f"{esi.ESI_BASE}/corporations/{corp_id}/")
        if d: corp_name = d.get("name", "")
    if alli_id:
        d = esi.esi_get(f"{esi.ESI_BASE}/alliances/{alli_id}/")
        if d: alli_name = d.get("name", "")
    return char_id, corp_id, alli_id, char_name, corp_name, alli_name


def _ask_watched_systems() -> list[WatchedSystem]:
    """Interactive loop: ask the user for system names until they say done."""
    print()
    print("Which system(s) do you want to watch for WH intel?")
    print("  (Type a system name like 'J132737' or a space name like 'Jita')")
    print("  (Just press Enter when done.)")
    systems: list[WatchedSystem] = []
    while True:
        name = _prompt("System name (Enter to finish)")
        if not name:
            break
        # Resolve name -> system_id
        try:
            qs = urllib.parse.urlencode({"search": name, "strict": "true"})
            data = esi.esi_get(f"{esi.ESI_BASE}/universe/ids/?{qs}")
            # /universe/ids returns {"systems": [{"id": x, "name": "y"}], ...}
            systems_list = (data or {}).get("systems", [])
            if not systems_list:
                print(f"  No system matching '{name}'. Try again.")
                continue
            # If exact match, take it. Otherwise let user pick.
            exact = [s for s in systems_list if s["name"].lower() == name.lower()]
            if exact:
                picked = exact[0]
            else:
                print(f"  Found {len(systems_list)} matches:")
                idx = _choose([f'{s["name"]} (id={s["id"]})' for s in systems_list])
                picked = systems_list[idx]
            label = _prompt("Label (e.g. 'Home C3')", picked["name"])
            notes = _prompt("Notes (optional)", "")
            systems.append(WatchedSystem(
                id=int(picked["id"]),
                name=picked["name"],
                label=label,
                notes=notes,
            ))
            print(f"  Added {picked['name']} (id={picked['id']})")
        except Exception as e:
            print(f"  Lookup failed: {e}")
    return systems


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run(args: argparse.Namespace) -> int:
    """Run the wizard."""
    print("holewatch — first-run setup")
    print("=============================")

    # 1) Where to put data
    if args.data_dir:
        data_dir = Path(args.data_dir).expanduser().resolve()
    else:
        data_dir = _ask_data_dir()

    paths = paths_mod.paths_from_config(data_dir, config_dir=data_dir, log_dir=data_dir / "logs")
    paths.ensure()
    print(f"\n  data_dir:    {paths.data_dir}")
    print(f"  config:      {paths.config_file}")
    print(f"  log_dir:     {paths.log_dir}")
    print(f"  db:          {paths.db_path}")
    print(f"  dashboard:   {paths.dashboard_dir}")

    # 2) Check for existing config
    cfg: Config | None = None
    if paths.config_file.exists() and not args.force:
        if not _confirm("Config already exists. Overwrite?", default_yes=False):
            print("Aborted. Use --force to overwrite.")
            return 1
    cfg = Config()

    # 3) Client ID
    if args.client_id:
        cfg.character.client_id = args.client_id
    else:
        cfg.character.client_id = _ask_client_id()
    if not cfg.character.client_id:
        print("No client_id — aborted.")
        return 1

    # 4) SSO flow
    if args.code:
        # Non-interactive: provide code via --code
        try:
            token = esi.exchange_code_for_token(cfg.character.client_id, args.code)
            cfg.character.refresh_token = token.refresh_token
        except Exception as e:
            print(f"Token exchange failed: {e}")
            return 1
    else:
        cfg.character.refresh_token = _sso_exchange(cfg)

    # 5) Get character info
    print("\nVerifying character...")
    # We need a fresh access token, not just the refresh token
    fresh = esi.refresh_access_token(cfg.character.client_id, cfg.character.refresh_token)
    if fresh.refresh_token and fresh.refresh_token != cfg.character.refresh_token:
        cfg.character.refresh_token = fresh.refresh_token
    char_id, corp_id, alli_id, char_name, corp_name, alli_name = \
        _ask_character_info(fresh.access_token, cfg.character.client_id)
    cfg.character.id = char_id
    cfg.character.corp_id = corp_id
    cfg.character.alliance_id = alli_id
    cfg.character.name = char_name
    cfg.ui.friendly_label = alli_name or corp_name

    print(f"\n  Character: {char_name} (id={char_id})")
    print(f"  Corp:      {corp_name} (id={corp_id})")
    print(f"  Alliance:  {alli_name or '(none)'} (id={alli_id or 0})")

    # 6) Watched systems
    if args.system_name:
        # Non-interactive: add one system by name
        try:
            qs = urllib.parse.urlencode({"search": args.system_name, "strict": "true"})
            data = esi.esi_get(f"{esi.ESI_BASE}/universe/ids/?{qs}")
            match = (data or {}).get("systems", [{}])[0]
            if match:
                cfg.watched_systems.append(WatchedSystem(id=match["id"], name=match["name"]))
                print(f"  Added system: {match['name']} (id={match['id']})")
        except Exception as e:
            print(f"  System lookup failed: {e}")
    else:
        cfg.watched_systems = _ask_watched_systems()

    if not cfg.watched_systems:
        print("\nYou didn't add any systems. You can add them later by editing config.toml.")

    # 7) Paths config + UI defaults
    cfg.paths = PathConfig(data_dir=str(paths.data_dir), log_dir=str(paths.log_dir))
    # UI defaults are already fine; we set host=0.0.0.0 only if user says so
    if not args.non_interactive and _confirm(
        "Bind dashboard to all interfaces (so other devices on your network can view it)?",
        default_yes=False,
    ):
        cfg.ui.host = "0.0.0.0"

    # 8) Save
    save(cfg, paths.config_file)
    print(f"\n  Config written: {paths.config_file}")

    # 9) Bootstrap DB and write meta
    conn = db.connect(paths.db_path)
    db.set_meta(conn, "user_char_id", str(char_id))
    db.set_meta(conn, "user_corp_id", str(corp_id))
    if alli_id:
        db.set_meta(conn, "user_alliance_id", str(alli_id))
    if char_name:
        db.set_meta(conn, "user_char_name", char_name)
    if corp_name:
        db.set_meta(conn, "user_corp_name", corp_name)
    if alli_name:
        db.set_meta(conn, "user_alliance_name", alli_name)
    # Copy system info
    for ws in cfg.watched_systems:
        db.set_meta(conn, "wh_system_id", str(ws.id))
        db.set_meta(conn, "wh_system_name", ws.name)
    conn.close()
    print(f"  DB initialized: {paths.db_path}")

    # 10) Final instructions
    print()
    print("Setup complete!")
    print()
    print("Next steps:")
    print("  holewatch collect     # pull your character data from ESI")
    print("  holewatch watch       # pull WH killmails for watched systems")
    print("  holewatch dashboard   # render the HTML dashboard")
    print("  holewatch serve       # start the web server")
    print("  holewatch all         # do all of the above once")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="holewatch init",
                                     description="First-run setup wizard")
    parser.add_argument("--data-dir", type=str, default=None,
                        help="Where to store the SQLite DB and dashboard")
    parser.add_argument("--client-id", type=str, default=None,
                        help="EVE SSO application client ID (skip the prompt)")
    parser.add_argument("--code", type=str, default=None,
                        help="SSO authorization code (skip the prompt + browser)")
    parser.add_argument("--system-name", type=str, default=None,
                        help="Add this system as watched (skip the prompt)")
    parser.add_argument("--non-interactive", action="store_true",
                        help="Don't ask questions; require --client-id, --code, --system-name")
    parser.add_argument("--force", action="store_true",
                        help="Overwrite existing config")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(message)s",
    )
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
