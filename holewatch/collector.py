"""
holewatch.collector
---------------------
The "collect" command. Pulls wallet, journal, market transactions,
skills, skill queue, market orders (personal+corp), industry jobs,
contracts, and assets from ESI. Writes to the local SQLite DB.

One run = one row in the ``run`` table. Each run captures a "snapshot"
of the player's current state and appends to the time-series tables.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from typing import Any

from . import db, esi
from .config import Config
from .paths import Paths


log = logging.getLogger("holewatch.collector")


# ---------------------------------------------------------------------------
# Pull helpers
# ---------------------------------------------------------------------------

def _refresh_token_if_needed(cfg: Config) -> esi.ESIToken:
    """Make sure we have a fresh access token. Updates the stored refresh
    token if ESI rotated it. Returns a valid ESIToken."""
    # In a real implementation we'd persist the access token and reuse it
    # until it's about to expire. For simplicity, we refresh on every run.
    token = esi.refresh_access_token(
        client_id=cfg.character.client_id,
        refresh_token=cfg.character.refresh_token,
    )
    if token.refresh_token and token.refresh_token != cfg.character.refresh_token:
        cfg.character.refresh_token = token.refresh_token
        # Note: caller is responsible for saving cfg if they want this persisted
    return token


def _pull_journal(conn: sqlite3.Connection, token: esi.ESIToken,
                  char_id: int, run_id: int, since_days: int = 30) -> int:
    """Pull wallet journal entries. Returns the number of new rows."""
    rows = esi.esi_get_pages(
        f"{esi.ESI_BASE}/characters/{char_id}/wallet/journal/",
        access_token=token.access_token,
    )
    n = 0
    cutoff = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()
    with db.transaction(conn) as c:
        for r in rows:
            date = r.get("date", "")
            if date < cutoff:
                continue
            try:
                c.execute("""
                    INSERT OR IGNORE INTO journal
                        (journal_id, date, ref_type, amount, balance, reason,
                         first_party_id, first_party_name,
                         second_party_id, second_party_name, run_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    r.get("id"),
                    date,
                    r.get("ref_type", ""),
                    r.get("amount", 0),
                    r.get("balance"),
                    r.get("reason", ""),
                    r.get("first_party", {}).get("id") if r.get("first_party") else None,
                    r.get("first_party", {}).get("name", "") if r.get("first_party") else "",
                    r.get("second_party", {}).get("id") if r.get("second_party") else None,
                    r.get("second_party", {}).get("name", "") if r.get("second_party") else "",
                    run_id,
                ))
                n += 1
            except sqlite3.IntegrityError:
                # duplicate journal_id (already inserted)
                pass
    return n


def _pull_market_tx(conn: sqlite3.Connection, token: esi.ESIToken,
                    char_id: int, run_id: int, since_days: int = 30) -> int:
    """Pull market transactions (your character was one side)."""
    rows = esi.esi_get_pages(
        f"{esi.ESI_BASE}/characters/{char_id}/wallet/transactions/",
        access_token=token.access_token,
    )
    # Cache type_id -> type_name lookups
    type_ids = {r.get("type_id") for r in rows if r.get("type_id")}
    type_names = _resolve_types_bulk(conn, type_ids)
    n = 0
    cutoff = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()
    with db.transaction(conn) as c:
        for r in rows:
            date = r.get("date", "")
            if date < cutoff:
                continue
            type_id = r.get("type_id", 0)
            try:
                c.execute("""
                    INSERT OR IGNORE INTO tx
                        (tx_id, date, type_name, is_buy, unit_price,
                         quantity, total, location, run_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    r.get("transaction_id"),
                    date,
                    type_names.get(type_id, f"#{type_id}"),
                    1 if r.get("is_buy") else 0,
                    r.get("unit_price", 0),
                    r.get("quantity", 0),
                    r.get("unit_price", 0) * r.get("quantity", 0),
                    r.get("location_id", ""),
                    run_id,
                ))
                n += 1
            except sqlite3.IntegrityError:
                pass
    return n


def _resolve_types_bulk(conn: sqlite3.Connection, type_ids: set[int]) -> dict[int, str]:
    """Resolve type_id -> type_name, using the cache first then ESI."""
    type_ids = {t for t in type_ids if t}
    if not type_ids:
        return {}
    cached = {row["type_id"]: row["name"] for row in conn.execute(
        "SELECT type_id, name FROM type_cache WHERE type_id IN ("
        + ",".join("?" * len(type_ids)) + ")",
        list(type_ids),
    )}
    missing = type_ids - set(cached)
    if not missing:
        return cached
    # Resolve missing via ESI
    for tid in missing:
        try:
            data = esi.esi_get(f"{esi.ESI_BASE}/universe/types/{tid}/")
            if data and isinstance(data, dict):
                name = data.get("name", "")
                if name:
                    cached[tid] = name
                    conn.execute(
                        "INSERT OR REPLACE INTO type_cache(type_id, name) VALUES (?,?)",
                        (tid, name),
                    )
        except Exception as e:
            log.debug(f"  type_id {tid} resolution failed: {e}")
    conn.commit()
    return cached


def _pull_skills(conn: sqlite3.Connection, token: esi.ESIToken,
                 char_id: int, run_id: int) -> int:
    """All character skills + the skill queue."""
    skills = esi.esi_get(
        f"{esi.ESI_BASE}/characters/{char_id}/skills/",
        access_token=token.access_token,
    )
    if not skills:
        return 0
    n = 0
    with db.transaction(conn) as c:
        for s in skills.get("skills", []):
            c.execute("""
                INSERT OR REPLACE INTO skill
                    (run_id, skill_id, name, level, trained_sp, rank)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                run_id, s.get("skill_id"), s.get("skill_name", ""),
                s.get("trained_skill_level", 0),
                s.get("skillpoints_in_skill", 0),
                s.get("rank", 0),
            ))
            n += 1
        # Skill queue is separate
        queue = esi.esi_get(
            f"{esi.ESI_BASE}/characters/{char_id}/skillqueue/",
            access_token=token.access_token,
        )
        for i, q in enumerate(queue or []):
            c.execute("""
                INSERT OR REPLACE INTO skill_queue
                    (run_id, position, name, level, start_sp, end_sp,
                     start_ts, end_ts)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                run_id, i, q.get("skill_name", ""), q.get("finished_level", 0),
                q.get("training_start_sp", 0), q.get("level_end_sp", 0),
                q.get("start_date", ""), q.get("finish_date", ""),
            ))
    return n


def _pull_orders(conn: sqlite3.Connection, token: esi.ESIToken,
                 char_id: int, corp_id: int | None, run_id: int) -> int:
    """Personal and (optionally) corp market orders."""
    n = 0
    with db.transaction(conn) as c:
        for source, cid in (("personal", char_id), ("corp", corp_id)):
            if not cid:
                continue
            url = (
                f"{esi.ESI_BASE}/characters/{cid}/orders/"
                if source == "personal"
                else f"{esi.ESI_BASE}/corporations/{cid}/orders/"
            )
            try:
                rows = esi.esi_get(url, access_token=token.access_token) or []
            except esi.ESIError as e:
                log.warning(f"  orders {source} failed: {e}")
                continue
            for r in rows:
                try:
                    c.execute("""
                        INSERT OR REPLACE INTO market_order
                            (order_id, run_id, type_name, is_buy, price,
                             volume_remain, volume_total, issued, duration,
                             location, source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        r.get("order_id"), run_id,
                        r.get("type_name", "") or f"#{r.get('type_id', '?')}",
                        1 if r.get("is_buy_order") else 0,
                        r.get("price", 0),
                        r.get("volume_remain", 0),
                        r.get("volume_total", 0),
                        r.get("issued", ""),
                        r.get("duration", 0),
                        str(r.get("location_id", "")),
                        source,
                    ))
                    n += 1
                except sqlite3.IntegrityError:
                    pass
    return n


def _pull_snapshot(conn: sqlite3.Connection, token: esi.ESIToken,
                   char_id: int, run_id: int) -> dict[str, Any] | None:
    """Capture the current state of the character: wallet, SP, ship, location."""
    wallet = esi.esi_get(
        f"{esi.ESI_BASE}/characters/{char_id}/wallet/",
        access_token=token.access_token,
    )
    skills = esi.esi_get(
        f"{esi.ESI_BASE}/characters/{char_id}/skills/",
        access_token=token.access_token,
    )
    ship = esi.esi_get(
        f"{esi.ESI_BASE}/characters/{char_id}/ship/",
        access_token=token.access_token,
    )
    loc = esi.esi_get(
        f"{esi.ESI_BASE}/characters/{char_id}/location/",
        access_token=token.access_token,
    )
    snap = {
        "wallet": wallet,
        "sp_total": skills.get("total_sp") if skills else None,
        "sp_unalloc": skills.get("unallocated_sp") if skills else None,
        "ship_type": (ship or {}).get("ship_type_id"),
        "location": (loc or {}).get("solar_system_id"),
    }
    conn.execute("""
        INSERT INTO snapshot(run_id, run_ts, wallet, sp_total, sp_unalloc, location, ship_type)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        run_id, db._now(), snap["wallet"], snap["sp_total"], snap["sp_unalloc"],
        str(snap["location"]) if snap["location"] else None,
        str(snap["ship_type"]) if snap["ship_type"] else None,
    ))
    conn.commit()
    return snap


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run(cfg: Config, paths: Paths, *, since_days: int = 30) -> int:
    """One full collector pass. Returns the new run_id, or 0 on failure."""
    conn = db.connect(paths.db_path)
    try:
        # Start a run
        cur = conn.execute(
            "INSERT INTO run(run_ts, kind) VALUES (?, 'collect')",
            (db._now(),),
        )
        run_id = cur.lastrowid or 0
        conn.commit()

        token = _refresh_token_if_needed(cfg)
        char_id = cfg.character.id
        # corp_id might come from char_info lookup
        corp_id = cfg.character.corp_id or 0

        snap = _pull_snapshot(conn, token, char_id, run_id)
        n_journal = _pull_journal(conn, token, char_id, run_id, since_days=since_days)
        n_tx      = _pull_market_tx(conn, token, char_id, run_id, since_days=since_days)
        n_skills  = _pull_skills(conn, token, char_id, run_id)
        n_orders  = _pull_orders(conn, token, char_id, corp_id or None, run_id)

        log.info(f"  wallet: {snap['wallet'] if snap else '?'}")
        log.info(f"  journal: {n_journal} new, market_tx: {n_tx} new, "
                 f"skills: {n_skills}, orders: {n_orders}")
        return run_id
    except Exception as e:
        log.exception(f"Collector run failed: {e}")
        conn.execute(
            "UPDATE run SET success=0, notes=? WHERE run_id=?",
            (str(e), run_id),
        )
        conn.commit()
        return 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="holewatch collect",
                                     description="Pull character data from ESI")
    parser.add_argument("--since", type=int, default=30,
                        help="Pull journal/market transactions from the last N days (default 30)")
    parser.add_argument("--config", type=str, default=None,
                        help="Path to config.toml (default: platform-native location)")
    args = parser.parse_args(argv)

    from . import config as cfg_mod
    from . import paths as paths_mod

    p = paths_mod.paths_from_config_or_env(args.config)
    p.ensure()
    cfg = cfg_mod.load(p.config_file)
    if not cfg.is_initialized:
        print("Not initialized — run `holewatch init` first.", file=sys.stderr)
        return 1

    # Set up logging to the collector.log
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(message)s",
        handlers=[
            logging.FileHandler(p.collector_log),
            logging.StreamHandler(sys.stderr),
        ],
    )
    return 0 if run(cfg, p, since_days=args.since) else 1


if __name__ == "__main__":
    sys.exit(main())
