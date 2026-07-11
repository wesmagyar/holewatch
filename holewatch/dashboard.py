"""
holewatch.dashboard
---------------------
Render a single self-contained HTML file with all charts, tables, and
the WH intel blurb. Vendors (chart.js, luxon) are loaded from disk,
not a CDN, so this works offline.

The generated file is at ``paths.dashboard_dir / "index.html"``.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from . import db
from .config import Config
from .paths import Paths


log = logging.getLogger("holewatch.dashboard")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fmt_isk(n: float | int | None) -> str:
    if n is None: return "0"
    n = float(n)
    if abs(n) >= 1e9: return f"{n/1e9:.2f}B ISK"
    if abs(n) >= 1e6: return f"{n/1e6:.1f}M ISK"
    if abs(n) >= 1e3: return f"{n/1e3:.0f}K ISK"
    return f"{n:.0f} ISK"


def _fmt_date(s: str | None) -> str:
    if not s: return ""
    return s[:16].replace("T", " ")


# ---------------------------------------------------------------------------
# Data fetch
# ---------------------------------------------------------------------------

def _fetch_all(conn: sqlite3.Connection, cfg: Config) -> dict[str, Any]:
    """Pull everything the dashboard needs in one big batch."""
    out: dict[str, Any] = {}

    # 1) Meta — single batched query
    rows = conn.execute(
        "SELECT key, value FROM meta WHERE key IN "
        "('user_char_id','user_corp_id','user_alliance_id',"
        " 'user_char_name','user_corp_name','user_alliance_name')"
    ).fetchall()
    meta = {r["key"]: r["value"] for r in rows}
    out["user_char_id"] = int(meta.get("user_char_id", 0) or 0)
    out["user_corp_id"] = int(meta.get("user_corp_id", 0) or 0)
    out["user_alliance_id"] = int(meta.get("user_alliance_id", 0) or 0)
    out["user_char_name"] = meta.get("user_char_name", "")
    out["user_corp_name"] = meta.get("user_corp_name", "")
    out["user_alliance_name"] = meta.get("user_alliance_name", "")

    # 2) Snapshots
    out["snapshots"] = [dict(r) for r in conn.execute(
        "SELECT run_ts, wallet, sp_total, ship_type FROM snapshot ORDER BY run_ts"
    )]

    # 3) Daily P&L (last 60 days)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()[:10]
    pnl = [dict(r) for r in conn.execute("""
        SELECT date(date) AS day,
               SUM(CASE WHEN amount > 0 THEN amount ELSE 0 END) AS income,
               SUM(CASE WHEN amount < 0 THEN amount ELSE 0 END) AS expenses
        FROM journal
        WHERE date >= ?
        GROUP BY day
        ORDER BY day
    """, (cutoff,))]
    out["daily_pnl"] = pnl

    # 4) Top income/expense sources
    out["top_income"] = [dict(r) for r in conn.execute("""
        SELECT ref_type, SUM(amount) AS total, COUNT(*) AS n
        FROM journal WHERE amount > 0 AND date >= ?
        GROUP BY ref_type ORDER BY total DESC LIMIT 8
    """, (cutoff,))]
    out["top_expenses"] = [dict(r) for r in conn.execute("""
        SELECT ref_type, -SUM(amount) AS total, COUNT(*) AS n
        FROM journal WHERE amount < 0 AND date >= ?
        GROUP BY ref_type ORDER BY total DESC LIMIT 8
    """, (cutoff,))]

    # 5) Top sales / buys
    out["top_sales"] = [dict(r) for r in conn.execute("""
        SELECT type_name, SUM(total) AS total, SUM(quantity) AS qty, COUNT(*) AS n
        FROM tx WHERE is_buy=0 AND date >= ? GROUP BY type_name ORDER BY total DESC LIMIT 10
    """, (cutoff,))]
    out["top_buys"] = [dict(r) for r in conn.execute("""
        SELECT type_name, SUM(total) AS total, SUM(quantity) AS qty, COUNT(*) AS n
        FROM tx WHERE is_buy=1 AND date >= ? GROUP BY type_name ORDER BY total DESC LIMIT 10
    """, (cutoff,))]

    # 6) Skills
    out["skills"] = [dict(r) for r in conn.execute("""
        SELECT name, level, trained_sp, rank FROM skill
        WHERE run_id=(SELECT MAX(run_id) FROM run) ORDER BY trained_sp DESC LIMIT 15
    """)]
    out["skill_queue"] = [dict(r) for r in conn.execute("""
        SELECT position, name, level, end_ts FROM skill_queue
        WHERE run_id=(SELECT MAX(run_id) FROM run) ORDER BY position
    """)]

    # 7) Market orders
    out["orders"] = [dict(r) for r in conn.execute("""
        SELECT type_name, is_buy, price, volume_remain, issued, source FROM market_order
        WHERE run_id=(SELECT MAX(run_id) FROM run) ORDER BY source, is_buy DESC, type_name
    """)]

    # 8) Industry, contracts, assets
    out["industry"] = [dict(r) for r in conn.execute("""
        SELECT product_name, activity, runs, end_ts, status FROM industry_job
        WHERE run_id=(SELECT MAX(run_id) FROM run) ORDER BY end_ts
    """)]
    out["contracts"] = [dict(r) for r in conn.execute("""
        SELECT title, type, status, price, reward, date_issued FROM contract
        WHERE run_id=(SELECT MAX(run_id) FROM run)
        AND status IN ('outstanding','in_progress') ORDER BY date_issued DESC
    """)]
    out["assets"] = [dict(r) for r in conn.execute("""
        SELECT type_name, quantity, estimated_value FROM asset_item
        WHERE run_id=(SELECT MAX(run_id) FROM run) ORDER BY estimated_value DESC LIMIT 10
    """)]

    # 9) WH intel (per watched system)
    wh_sections = []
    for ws in cfg.watched_systems:
        wh_sections.append(_fetch_wh(conn, ws.id, ws.name, out))
    out["wh_sections"] = wh_sections

    return out


def _fetch_wh(conn: sqlite3.Connection, system_id: int, system_name: str,
              user_ctx: dict[str, Any]) -> dict[str, Any]:
    """Pull WH data for one system."""
    out: dict[str, Any] = {
        "system_id": system_id, "system_name": system_name,
        "kills": [], "stats": None, "attackers": [],
    }
    # Stats
    row = conn.execute("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN kill_time > datetime('now','-1 day') THEN 1 ELSE 0 END) AS last_24h,
               SUM(CASE WHEN kill_time > datetime('now','-7 day') THEN 1 ELSE 0 END) AS last_7d,
               SUM(CASE WHEN is_solo=1 THEN 1 ELSE 0 END) AS solo,
               MAX(total_value) AS biggest
        FROM wh_kill WHERE system_id=?
    """, (system_id,)).fetchone()
    if row and row["total"]:
        out["stats"] = dict(row)

    # Recent kills
    out["kills"] = [dict(r) for r in conn.execute("""
        SELECT kill_id, kill_time,
               victim_char_id, victim_corp_id, victim_alliance_id, victim_ship_name,
               final_blow_char_id, final_blow_corp_id, final_blow_alliance_id, final_blow_ship_name,
               attacker_count, is_solo, is_awox, total_value
        FROM wh_kill WHERE system_id=?
        ORDER BY kill_time DESC LIMIT 15
    """, (system_id,))]

    # Top attackers
    out["attackers"] = [dict(r) for r in conn.execute("""
        SELECT final_blow_char_id, final_blow_corp_id, final_blow_alliance_id,
               COUNT(*) AS n, MAX(kill_time) AS last_kill
        FROM wh_kill WHERE system_id=? AND final_blow_char_id IS NOT NULL
        GROUP BY final_blow_char_id
        ORDER BY n DESC, last_kill DESC LIMIT 5
    """, (system_id,))]

    # Resolve names
    ids: set[tuple[int, str]] = set()
    for k in out["kills"]:
        for f, kind in (("victim_char_id", "character"),
                        ("victim_corp_id", "corporation"),
                        ("victim_alliance_id", "alliance"),
                        ("final_blow_char_id", "character"),
                        ("final_blow_corp_id", "corporation"),
                        ("final_blow_alliance_id", "alliance")):
            if k.get(f): ids.add((k[f], kind))
    for a in out["attackers"]:
        if a.get("final_blow_char_id"): ids.add((a["final_blow_char_id"], "character"))
        if a.get("final_blow_corp_id"): ids.add((a["final_blow_corp_id"], "corporation"))
        if a.get("final_blow_alliance_id"): ids.add((a["final_blow_alliance_id"], "alliance"))
    name_map: dict[tuple[int, str], str] = {}
    if ids:
        qm = ",".join(["(?,?)"] * len(ids))
        params = []
        for eid, kind in ids: params.extend([eid, kind])
        for r in conn.execute(
            f"SELECT entity_id, entity_kind, name FROM entity_cache "
            f"WHERE (entity_id, entity_kind) IN ({qm})", params,
        ):
            name_map[(r["entity_id"], r["entity_kind"])] = r["name"]
    out["names"] = {f"{k[0]}:{k[1]}": v for k, v in name_map.items()}
    return out


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------

HTML_TEMPLATE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<title>holewatch — {char_name}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root {{ --bg:#0e1116; --text:#e6e6e6; --muted:#9aa4b2; --green:#56d364;
           --red:#ff6b6b; --blue:#5eb3ff; --gold:#d2a679; --card:#161b22; --border:#262c36; }}
  * {{ box-sizing: border-box; }}
  body {{ font: 14px/1.4 -apple-system, sans-serif; background: var(--bg); color: var(--text);
          margin: 0; padding: 0; }}
  header {{ background: var(--card); border-bottom: 1px solid var(--border);
            padding: 14px 20px; }}
  h1 {{ margin: 0; font-size: 18px; }}
  h2 {{ font-size: 14px; text-transform: uppercase; letter-spacing: .5px;
        color: var(--muted); margin: 0 0 8px 0; }}
  main {{ max-width: 1100px; margin: 0 auto; padding: 16px; display: grid;
          grid-template-columns: 1fr 1fr; gap: 16px; }}
  section {{ background: var(--card); border: 1px solid var(--border);
             border-radius: 8px; padding: 14px; }}
  section.full {{ grid-column: 1 / -1; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th, td {{ text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 500; text-transform: uppercase;
        font-size: 10px; letter-spacing: .5px; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .green {{ color: var(--green); }} .red {{ color: var(--red); }}
  .chart-wrap {{ position: relative; height: 220px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }}
  .kpi {{ background: var(--bg); padding: 8px; border-radius: 6px; }}
  .kpi .l {{ font-size: 10px; color: var(--muted); text-transform: uppercase; }}
  .kpi .v {{ font-size: 18px; font-weight: 600; margin-top: 3px; }}
  .actor.friendly .char {{ color: var(--green); }}
  .actor.hostile .char {{ color: var(--red); }}
  .actor .corp {{ color: var(--muted); font-size: 11px; }}
  .wh-killers {{ margin: 10px 0; }}
  .wh-killers-h {{ font-size: 11px; color: var(--muted); text-transform: uppercase; margin-bottom: 6px; }}
  .killer-list {{ list-style: none; padding: 0; margin: 0; }}
  .killer {{ display: grid; grid-template-columns: 60px 60px 1fr auto; gap: 8px;
             align-items: center; padding: 4px 6px; border-left: 3px solid transparent;
             font-size: 12px; }}
  .killer.friendly {{ border-left-color: var(--green); background: rgba(86,211,100,0.05); }}
  .killer .kbar {{ background: rgba(255,255,255,0.06); height: 6px; border-radius: 2px; overflow: hidden; }}
  .killer .kfill {{ display: block; height: 100%; background: linear-gradient(90deg, #d2a679, #e89c4f); }}
  .killer.friendly .kfill {{ background: linear-gradient(90deg, #56d364, #8ee99d); }}
  .killer .kcount {{ text-align: right; font-weight: 600; }}
  .killer .kname .char {{ font-weight: 500; }}
  .killer .kname .corp {{ color: var(--muted); font-size: 10px; }}
  .killer .kwhen {{ color: var(--muted); font-size: 10px; }}
</style>
</head><body>
<header><h1>holewatch — {char_name}</h1></header>
<main>
{wh_blurbs}
<section><h2>Wallet over time</h2><div class="chart-wrap"><canvas id="ch-wallet"></canvas></div></section>
<section><h2>Daily P&L (60d)</h2><div class="chart-wrap"><canvas id="ch-pnl"></canvas></div></section>
<section><h2>Top income (60d)</h2><div class="chart-wrap"><canvas id="ch-income"></canvas></div></section>
<section><h2>Top expenses (60d)</h2><div class="chart-wrap"><canvas id="ch-exp"></canvas></div></section>
<section class="full"><h2>Top sales (60d)</h2>
  <table>{top_sales_rows}</table></section>
<section class="full"><h2>Top buys (60d)</h2>
  <table>{top_buys_rows}</table></section>
<section><h2>Top skills (by SP)</h2>
  <table>{skill_rows}</table></section>
<section><h2>Skill queue</h2>
  <table>{queue_rows}</table></section>
</main>
<script src="vendor/chart.umd.js"></script>
<script>
const DATA = {data_json};
// Chart.js setup
const ch = (id, type, labels, datasets, opts={{}}) => new Chart(
  document.getElementById(id), {{ type, data: {{ labels, datasets }}, options: {{ responsive:true, maintainAspectRatio:false, ...opts }} }}
);
ch('ch-wallet', 'line', DATA.snapshots.map(s=>s.run_ts.slice(0,10)),
  [{{ label:'Wallet', data: DATA.snapshots.map(s=>s.wallet||0),
       borderColor: '#5eb3ff', backgroundColor: 'rgba(94,179,255,0.1)', fill: true, tension: 0.2 }}],
  {{ scales: {{ y: {{ ticks: {{ callback: v => (v/1e9).toFixed(1)+'B' }} }} }} }});
const days = DATA.daily_pnl.map(d=>d.day);
ch('ch-pnl', 'bar', days,
  [
    {{ label:'Income',  data: DATA.daily_pnl.map(d=>d.income||0),  backgroundColor:'#56d364' }},
    {{ label:'Expense', data: DATA.daily_pnl.map(d=>-d.expenses||0), backgroundColor:'#ff6b6b' }},
  ]);
ch('ch-income', 'bar', DATA.top_income.map(r=>r.ref_type),
  [{{ label:'Income', data: DATA.top_income.map(r=>r.total||0), backgroundColor:'#56d364' }}]);
ch('ch-exp', 'bar', DATA.top_expenses.map(r=>r.ref_type),
  [{{ label:'Expenses', data: DATA.top_expenses.map(r=>r.total||0), backgroundColor:'#ff6b6b' }}]);
</script>
</body></html>
"""


def _render_wh(wh: dict[str, Any], user: dict[str, Any], cfg: Config) -> str:
    """Render one WH blurb block."""
    if not wh.get("kills") and not wh.get("stats"):
        return f'<section class="full"><h2>🏠 {wh["system_name"]}</h2><p>No data yet.</p></section>'
    name_map = wh.get("names", {})
    def n(eid, kind):
        if not eid: return None
        return name_map.get(f"{eid}:{kind}")
    def is_friendly(k, role):
        a_id = k.get(f"{role}_alliance_id")
        c_id = k.get(f"{role}_corp_id")
        ch_id = k.get(f"{role}_char_id")
        if a_id and user["user_alliance_id"] and a_id == user["user_alliance_id"]:
            return True
        if not user["user_alliance_id"] and c_id and user["user_corp_id"] and c_id == user["user_corp_id"]:
            return True
        return ch_id == user["user_char_id"] and ch_id != 0
    def actor_html(k, role):
        cid = k.get(f"{role}_char_id")
        coid = k.get(f"{role}_corp_id")
        aid = k.get(f"{role}_alliance_id")
        cname = n(cid, "character")
        coname = n(coid, "corporation")
        aname = n(aid, "alliance")
        friendly = is_friendly(k, role)
        cls = "friendly" if friendly else "hostile"
        text = html.escape(cname or f"#{cid}" if cid else "?")
        if coname: text += f' <span class="corp">({html.escape(coname)})</span>'
        if aname: text += f' <span class="corp">{html.escape(aname)}</span>'
        return f'<span class="actor {cls}">{text}</span>'

    # KPIs
    s = wh.get("stats") or {}
    kpis = (
        f'<div class="kpis">'
        f'<div class="kpi"><div class="l">Last 24h</div><div class="v">{s.get("last_24h", 0) or 0}</div></div>'
        f'<div class="kpi"><div class="l">Last 7d</div><div class="v">{s.get("last_7d", 0) or 0}</div></div>'
        f'<div class="kpi"><div class="l">Total</div><div class="v">{s.get("total", 0) or 0}</div></div>'
        f'<div class="kpi"><div class="l">Biggest</div><div class="v">{_fmt_isk(s.get("biggest", 0))}</div></div>'
        f'</div>'
    )

    # Active killers
    attackers = wh.get("attackers", [])
    if attackers:
        max_n = max(a["n"] for a in attackers)
        rows = []
        for a in attackers:
            cid = a.get("final_blow_char_id")
            coid = a.get("final_blow_corp_id")
            aid = a.get("final_blow_alliance_id")
            cname = n(cid, "character")
            coname = n(coid, "corporation")
            aname = n(aid, "alliance")
            friendly = is_friendly({"final_blow_char_id": cid, "final_blow_corp_id": coid, "final_blow_alliance_id": aid}, "final_blow")
            cls = "friendly" if friendly else "hostile"
            bar = int(round(a["n"] / max_n * 100))
            name = html.escape(cname or f"#{cid}")
            if coname: name += f' <span class="corp">({html.escape(coname)})</span>'
            rows.append(
                f'<li class="killer {cls}">'
                f'<span class="kbar"><span class="kfill" style="width:{bar}%"></span></span>'
                f'<span class="kcount">{a["n"]} kill{"s" if a["n"] != 1 else ""}</span>'
                f'<span class="kname"><span class="char">{name}</span></span>'
                f'<span class="kwhen">{(a.get("last_kill") or "")[:10]}</span>'
                f'</li>'
            )
        killers_html = (
            '<div class="wh-killers">'
            '<div class="wh-killers-h">Most active in this system</div>'
            f'<ol class="killer-list">{"".join(rows)}</ol>'
            '</div>'
        )
    else:
        killers_html = ""

    # Recent kills table
    rows = []
    for k in wh["kills"][:10]:
        ts = _fmt_date(k.get("kill_time"))
        v = actor_html(k, "victim")
        f = actor_html(k, "final_blow")
        n_atk = k.get("attacker_count") or 0
        solo = " (solo)" if k.get("is_solo") else ""
        val = _fmt_isk(k.get("total_value"))
        rows.append(f'<tr><td>{ts}</td><td>{v}</td><td>{f}</td>'
                    f'<td class="num">{n_atk}</td><td class="num">{val}</td></tr>')
    kills_table = f'<table><thead><tr><th>TIME</th><th>VICTIM</th><th>FINAL BLOW</th><th>#</th><th>VALUE</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'

    return f'''<section class="full">
  <h2>🏠 {wh["system_name"]} — Wormhole Intel</h2>
  {kpis}
  {killers_html}
  {kills_table}
</section>'''


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------

def render(cfg: Config, paths: Paths) -> Path:
    """Render the dashboard, write to disk, return the output path."""
    conn = db.connect(paths.db_path)
    try:
        data = _fetch_all(conn, cfg)
    finally:
        conn.close()

    # If meta didn't have user_*_name, fill from config
    if not data.get("user_char_name"):
        data["user_char_name"] = cfg.character.name or "you"

    char_name = data["user_char_name"]
    wh_blurbs = "\n".join(_render_wh(wh, data, cfg) for wh in data["wh_sections"])

    # Skill rows
    skill_rows = "\n".join(
        f'<tr><td>{html.escape(s["name"])}</td><td class="num">L{s["level"]}</td>'
        f'<td class="num">{s["trained_sp"]:,}</td></tr>'
        for s in data["skills"]
    )
    if not skill_rows:
        skill_rows = '<tr><td colspan="3">No skill data yet</td></tr>'

    queue_rows = "\n".join(
        f'<tr><td>{html.escape(q["name"])}</td><td>L{q["level"]}</td>'
        f'<td>{_fmt_date(q.get("end_ts"))}</td></tr>'
        for q in data["skill_queue"]
    )
    if not queue_rows:
        queue_rows = '<tr><td colspan="3">Queue empty</td></tr>'

    def tx_table(rows):
        if not rows:
            return '<tr><td colspan="3">None</td></tr>'
        return "\n".join(
            f'<tr><td>{html.escape(r["type_name"])}</td>'
            f'<td class="num">{r["qty"]:,}</td>'
            f'<td class="num">{_fmt_isk(r["total"])}</td></tr>'
            for r in rows
        )

    data_json = json.dumps({
        "snapshots": data["snapshots"],
        "daily_pnl": data["daily_pnl"],
        "top_income": data["top_income"],
        "top_expenses": data["top_expenses"],
    }, default=str)

    html_str = HTML_TEMPLATE.format(
        char_name=html.escape(char_name),
        wh_blurbs=wh_blurbs,
        skill_rows=skill_rows,
        queue_rows=queue_rows,
        top_sales_rows=tx_table(data["top_sales"]),
        top_buys_rows=tx_table(data["top_buys"]),
        data_json=data_json,
    )

    out_path = paths.dashboard_dir / "index.html"
    out_path.write_text(html_str, encoding="utf-8")
    log.info(f"Wrote {out_path} ({len(html_str):,} bytes)")
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="holewatch dashboard",
                                     description="Render the HTML dashboard")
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
            logging.FileHandler(p.dashboard_log),
            logging.StreamHandler(sys.stderr),
        ],
    )
    out = render(cfg, p)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
