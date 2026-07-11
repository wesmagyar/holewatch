"""
holewatch.wh_intel
--------------------
Pull wormhole killmail data from zKillboard for every watched system.

The skip-guard means: if we've run within ``min_interval`` minutes,
do nothing. The 10-min cron should pass ``--min-interval 8`` to
avoid double-runs.

After pulling new data, the dashboard is regenerated so the user
sees fresh intel without waiting for the next 4-hour collector.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from . import db, zkill
from .config import Config
from .paths import Paths


log = logging.getLogger("holewatch.wh_intel")


# ---------------------------------------------------------------------------
# Entity name resolution (char / corp / alliance IDs -> display name)
# ---------------------------------------------------------------------------

def _resolve_entity(conn: sqlite3.Connection, eid: int, kind: str) -> str | None:
    """Return the cached name for an entity, or None if not cached."""
    row = conn.execute(
        "SELECT name FROM entity_cache WHERE entity_id=? AND entity_kind=?",
        (eid, kind),
    ).fetchone()
    return row["name"] if row else None


def _bulk_resolve_entities(conn: sqlite3.Connection,
                            ids: set[tuple[int, str]]) -> dict[tuple[int, str], str]:
    """Resolve a set of (id, kind) tuples. Uses cache, falls back to ESI."""
    if not ids:
        return {}
    out: dict[tuple[int, str], str] = {}
    # Cache hit
    qmarks = ",".join(["(?,?)"] * len(ids))
    params: list[Any] = []
    for i, k in ids: params.extend([i, k])
    for row in conn.execute(
        f"SELECT entity_id, entity_kind, name FROM entity_cache "
        f"WHERE (entity_id, entity_kind) IN ({qmarks})",
        params,
    ):
        out[(row["entity_id"], row["entity_kind"])] = row["name"]
    # Cache miss — fall back to ESI
    missing = ids - set(out.keys())
    for eid, kind in missing:
        url = {
            "character": f"{_ESI()}/characters/{eid}/",
            "corporation": f"{_ESI()}/corporations/{eid}/",
            "alliance": f"{_ESI()}/alliances/{eid}/",
        }.get(kind)
        if not url:
            continue
        try:
            import urllib.request
            with urllib.request.urlopen(url, timeout=10) as r:
                d = json.load(r)
            name = d.get("name")
            if name:
                out[(eid, kind)] = name
                conn.execute(
                    "INSERT OR REPLACE INTO entity_cache(entity_id, entity_kind, name, resolved_ts) "
                    "VALUES (?, ?, ?, ?)",
                    (eid, kind, name, db._now()),
                )
        except Exception as e:
            log.debug(f"  resolve {kind} {eid} failed: {e}")
    conn.commit()
    return out


def _ESI() -> str:
    from . import esi
    return esi.ESI_BASE


# ---------------------------------------------------------------------------
# Kill pulling
# ---------------------------------------------------------------------------

def _insert_kill(conn: sqlite3.Connection, kill: dict[str, Any]) -> bool:
    """Insert one kill. Returns True if it was new (not a duplicate)."""
    zkb = kill.get("zkb", {}) or {}
    victim = kill.get("victim", {}) or {}
    attackers = kill.get("attackers", []) or []
    final_blow = next((a for a in attackers if a.get("final_blow")), attackers[0] if attackers else {})
    try:
        conn.execute("""
            INSERT OR IGNORE INTO wh_kill(
                kill_id, system_id, kill_time,
                victim_char_id, victim_corp_id, victim_alliance_id, victim_ship_name,
                final_blow_char_id, final_blow_corp_id, final_blow_alliance_id, final_blow_ship_name,
                attacker_count, is_solo, is_awox,
                total_value, points, labels)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            kill.get("killmail_id"),
            kill.get("solar_system_id"),
            kill.get("killmail_time", ""),
            victim.get("character_id"), victim.get("corporation_id"), victim.get("alliance_id"),
            victim.get("ship_type_id"),
            final_blow.get("character_id"), final_blow.get("corporation_id"), final_blow.get("alliance_id"),
            final_blow.get("ship_type_id"),
            kill.get("attacker_count"),
            1 if kill.get("is_solo") else 0,
            1 if kill.get("is_awox") else 0,
            zkb.get("totalValue", 0),
            zkb.get("points", 0),
            json.dumps(kill.get("labels", [])),
        ))
        return conn.execute(
            "SELECT changes() AS c"
        ).fetchone()["c"] > 0
    except sqlite3.IntegrityError:
        return False


def _gather_ids_for_resolution(kills: list[dict[str, Any]]) -> set[tuple[int, str]]:
    """Collect all (id, kind) tuples we need names for."""
    ids: set[tuple[int, str]] = set()
    for k in kills:
        v = k.get("victim", {}) or {}
        a = next((x for x in (k.get("attackers") or []) if x.get("final_blow")),
                 (k.get("attackers") or [{}])[0] if k.get("attackers") else {})
        for d, kind in ((v.get("character_id"), "character"),
                        (v.get("corporation_id"), "corporation"),
                        (v.get("alliance_id"), "alliance"),
                        (a.get("character_id"), "character"),
                        (a.get("corporation_id"), "corporation"),
                        (a.get("alliance_id"), "alliance")):
            if d: ids.add((d, kind))
    return ids


def _fetch_kills_for_system(system_id: int, conn: sqlite3.Connection,
                             *, max_kills: int = 200) -> list[dict[str, Any]]:
    """Pull the latest kill list for one system, fetch details for any
    new ones, insert them, and return all kills (new + existing)."""
    try:
        ids = zkill.system_kills(system_id)
    except zkill.ZKillError as e:
        log.error(f"  zKill list failed for {system_id}: {e}")
        return []
    if not ids:
        return []
    # Determine which are already in the DB
    id_values = [r["kill_id"] for r in ids[:max_kills] if r.get("killmail_id")]
    if not id_values:
        return []
    placeholders = ",".join("?" * len(id_values))
    existing = {r["kill_id"] for r in conn.execute(
        f"SELECT kill_id FROM wh_kill WHERE kill_id IN ({placeholders})", id_values,
    )}
    new_ids = [k for k in id_values if k not in existing][:max_kills - len(existing)]
    if not new_ids:
        # Nothing new — return the most recent from DB
        return [dict(r) for r in conn.execute(
            "SELECT * FROM wh_kill WHERE system_id=? ORDER BY kill_time DESC LIMIT 50",
            (system_id,),
        )]
    log.info(f"  {system_id}: {len(new_ids)} new of {len(id_values)} total")

    # Fetch full killmail details in parallel
    new_kills: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(zkill.killmail_details, kid): kid for kid in new_ids}
        for fut in futures:
            kid = futures[fut]
            try:
                d = fut.result()
                if d:
                    d["killmail_id"] = kid
                    new_kills.append(d)
            except Exception as e:
                log.warning(f"  kill {kid} fetch failed: {e}")
    # Insert
    n_inserted = 0
    with db.transaction(conn) as c:
        for k in new_kills:
            if _insert_kill(c, k):
                n_inserted += 1
    log.info(f"  {system_id}: inserted {n_inserted} kills")
    # Resolve names for the new kills
    to_resolve = _gather_ids_for_resolution(new_kills)
    _bulk_resolve_entities(conn, to_resolve)
    # Return recent kills for caller
    return [dict(r) for r in conn.execute(
        "SELECT * FROM wh_kill WHERE system_id=? ORDER BY kill_time DESC LIMIT 50",
        (system_id,),
    )]


# ---------------------------------------------------------------------------
# Skip guard
# ---------------------------------------------------------------------------

def _should_skip(conn: sqlite3.Connection, min_interval_min: int) -> tuple[bool, str]:
    """Return (skip?, reason). Skip if last run was within min_interval minutes."""
    if min_interval_min <= 0:
        return False, ""
    last = db.get_meta(conn, "wh_intel_last_run")
    if not last:
        return False, ""
    try:
        last_dt = datetime.fromisoformat(last)
    except ValueError:
        return False, ""
    age_sec = (datetime.now(timezone.utc) - last_dt).total_seconds()
    if age_sec < min_interval_min * 60:
        return True, (f"last run {int(age_sec)}s ago "
                      f"(min {min_interval_min}m, "
                      f"{int(min_interval_min*60 - age_sec)}s remaining)")
    return False, ""


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------

def run(cfg: Config, paths: Paths, *, system_id: int | None = None,
        min_interval: int | None = None) -> int:
    """Pull fresh WH intel. Returns count of new kills across all systems."""
    conn = db.connect(paths.db_path)
    try:
        if min_interval is None:
            min_interval = cfg.collection.wh_intel_min_interval_min
        skip, reason = _should_skip(conn, min_interval)
        if skip:
            log.info(f"Skipped: {reason}")
            return 0
        if system_id is not None:
            systems = [system_id]
        else:
            systems = [s.id for s in cfg.watched_systems]
        if not systems:
            log.warning("No watched_systems configured — nothing to do")
            return 0
        total_new = 0
        for sid in systems:
            log.info(f"Fetching kills for system {sid}...")
            new = _fetch_kills_for_system(sid, conn)
            total_new += len(new)
        db.set_meta(conn, "wh_intel_last_run", db._now())
        return total_new
    finally:
        conn.close()


def _regen_dashboard(paths: Paths) -> None:
    """Re-render dashboard HTML if new kills came in."""
    try:
        subprocess.run(
            [sys.executable, "-m", "holewatch", "dashboard"],
            cwd=str(Path(__file__).parent.parent),
            timeout=60, check=False,
        )
    except Exception as e:
        log.warning(f"Dashboard regen failed: {e}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="holewatch watch",
                                     description="Pull WH killmail data from zKill")
    parser.add_argument("--system", type=int, default=None,
                        help="Only refresh this system_id (default: all watched_systems)")
    parser.add_argument("--min-interval", type=int, default=None,
                        help="Skip if last run was within N minutes")
    parser.add_argument("--config", type=str, default=None)
    args = parser.parse_args(argv)

    from . import config as cfg_mod
    from . import paths as paths_mod

    p = paths_mod.paths_from_config_or_env(args.config)
    p.ensure()
    if not p.config_file.exists():
        print("Not initialized — run `holewatch init` first.", file=sys.stderr)
        return 1
    cfg = cfg_mod.load(p.config_file)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(message)s",
        handlers=[
            logging.FileHandler(p.wh_intel_log),
            logging.StreamHandler(sys.stderr),
        ],
    )
    n = run(cfg, p, system_id=args.system, min_interval=args.min_interval)
    if n > 0:
        _regen_dashboard(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
