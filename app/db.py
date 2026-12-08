"""SQLite 连接、建表与仓储函数（垫条摆放工作台）。

数据库文件路径由环境变量 ``DB_PATH`` 指定，默认放在项目根的 ``data/`` 下；
Docker Compose 中挂载到 ``/data/batten_plan.db`` 以持久化。
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from flask import g

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = os.environ.get("DB_PATH", str(PROJECT_ROOT / "data" / "batten_plan.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS workbench (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    name              TEXT    NOT NULL DEFAULT '未命名工作台',
    width_mm          REAL    NOT NULL,
    height_mm         REAL    NOT NULL,
    batten_width_mm   REAL    NOT NULL,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at        TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS hardware (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    workbench_id   INTEGER NOT NULL REFERENCES workbench(id) ON DELETE CASCADE,
    face           TEXT    NOT NULL CHECK (face IN ('front','back')),
    lo_mm          REAL    NOT NULL,
    hi_mm          REAL    NOT NULL,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS hole (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    workbench_id   INTEGER NOT NULL REFERENCES workbench(id) ON DELETE CASCADE,
    face           TEXT    NOT NULL CHECK (face IN ('front','back')),
    seq            INTEGER NOT NULL,
    x_mm           REAL    NOT NULL,
    y_mm           REAL    NOT NULL,
    diameter_mm    REAL    NOT NULL,
    drilled        INTEGER NOT NULL DEFAULT 0,
    drilled_at     TEXT,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (workbench_id, face, seq)
);

-- 实钻登记流水（只增不改），便于追溯哪些孔已从“可钻”清单剔除
CREATE TABLE IF NOT EXISTS drill_audit (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    hole_id        INTEGER NOT NULL REFERENCES hole(id) ON DELETE CASCADE,
    note           TEXT    NOT NULL DEFAULT '',
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

-- 方案版本快照：每次生成 / 数据变更 / 实钻登记后重算都新增一版；旧 active 置 retired
CREATE TABLE IF NOT EXISTS plan (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    workbench_id      INTEGER NOT NULL REFERENCES workbench(id) ON DELETE CASCADE,
    version           INTEGER NOT NULL,
    status            TEXT    NOT NULL CHECK (status IN ('active','retired','infeasible')),
    source            TEXT    NOT NULL DEFAULT 'generate',
    message           TEXT    NOT NULL DEFAULT '',
    result_json       TEXT    NOT NULL DEFAULT '{}',
    max_total         INTEGER,
    fixed_total       INTEGER,
    max_moves         INTEGER,
    retired_reason    TEXT    NOT NULL DEFAULT '',
    created_at        TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (workbench_id, version)
);

CREATE INDEX IF NOT EXISTS idx_hw_wb ON hardware(workbench_id);
CREATE INDEX IF NOT EXISTS idx_hole_wb ON hole(workbench_id);
CREATE INDEX IF NOT EXISTS idx_audit_hole ON drill_audit(hole_id);
CREATE INDEX IF NOT EXISTS idx_plan_wb ON plan(workbench_id, version);
"""


# ---------------------------------------------------------------------------
# 连接管理
# ---------------------------------------------------------------------------
def connect(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(db_path: str | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc: BaseException | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# 序列化
# ---------------------------------------------------------------------------
def _parse_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def parse_plan(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "workbench_id": row["workbench_id"],
        "version": row["version"],
        "status": row["status"],
        "source": row["source"],
        "message": row["message"],
        "result": _parse_json(row["result_json"], {}),
        "max_total": row["max_total"],
        "fixed_total": row["fixed_total"],
        "max_moves": row["max_moves"],
        "retired_reason": row["retired_reason"],
        "created_at": row["created_at"],
    }


def plan_summary(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": plan["id"],
        "version": plan["version"],
        "status": plan["status"],
        "source": plan["source"],
        "message": plan["message"],
        "max_total": plan["max_total"],
        "fixed_total": plan["fixed_total"],
        "max_moves": plan["max_moves"],
        "retired_reason": plan["retired_reason"],
        "created_at": plan["created_at"],
    }


def _hole_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "face": row["face"],
        "seq": row["seq"],
        "x_mm": row["x_mm"],
        "y_mm": row["y_mm"],
        "diameter_mm": row["diameter_mm"],
        "drilled": bool(row["drilled"]),
        "drilled_at": row["drilled_at"],
    }


def _hardware_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "face": row["face"],
        "lo_mm": row["lo_mm"],
        "hi_mm": row["hi_mm"],
    }


def load_workbench(conn: sqlite3.Connection, workbench_id: int) -> dict[str, Any] | None:
    brow = conn.execute("SELECT * FROM workbench WHERE id = ?", (workbench_id,)).fetchone()
    if brow is None:
        return None
    wb = {
        "id": brow["id"],
        "name": brow["name"],
        "width_mm": brow["width_mm"],
        "height_mm": brow["height_mm"],
        "batten_width_mm": brow["batten_width_mm"],
        "created_at": brow["created_at"],
        "updated_at": brow["updated_at"],
        "hardware": [],
        "holes": [],
    }
    for hrow in conn.execute(
        "SELECT * FROM hardware WHERE workbench_id = ? ORDER BY id ASC", (workbench_id,)
    ):
        wb["hardware"].append(_hardware_dict(hrow))
    for hrow in conn.execute(
        "SELECT * FROM hole WHERE workbench_id = ? ORDER BY face ASC, seq ASC, id ASC",
        (workbench_id,),
    ):
        wb["holes"].append(_hole_dict(hrow))
    return wb


def list_workbenches(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT w.*,
               (SELECT COUNT(*) FROM hardware h WHERE h.workbench_id = w.id) AS hardware_count,
               (SELECT COUNT(*) FROM hole h WHERE h.workbench_id = w.id) AS hole_count,
               (SELECT SUM(h.drilled) FROM hole h WHERE h.workbench_id = w.id) AS drilled_count,
               (SELECT p.status FROM plan p WHERE p.workbench_id = w.id
                  ORDER BY version DESC, id DESC LIMIT 1) AS latest_plan_status,
               (SELECT p.max_total FROM plan p WHERE p.workbench_id = w.id
                  ORDER BY version DESC, id DESC LIMIT 1) AS latest_max_total,
               (SELECT p.fixed_total FROM plan p WHERE p.workbench_id = w.id
                  ORDER BY version DESC, id DESC LIMIT 1) AS latest_fixed_total
        FROM workbench w
        ORDER BY w.id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def workbench_detail(conn: sqlite3.Connection, workbench_id: int) -> dict[str, Any] | None:
    wb = load_workbench(conn, workbench_id)
    if wb is None:
        return None
    plan_rows = conn.execute(
        "SELECT * FROM plan WHERE workbench_id = ? ORDER BY version DESC, id DESC",
        (workbench_id,),
    ).fetchall()
    plans = [parse_plan(r) for r in plan_rows]
    wb["plans"] = [plan_summary(p) for p in plans]
    wb["plan"] = plans[0] if plans else None
    audits = conn.execute(
        """
        SELECT a.*, h.face, h.seq AS hole_seq
        FROM drill_audit a
        JOIN hole h ON h.id = a.hole_id
        WHERE h.workbench_id = ?
        ORDER BY a.id DESC
        LIMIT 200
        """,
        (workbench_id,),
    ).fetchall()
    wb["drill_audits"] = [dict(r) for r in audits]
    return wb


# ---------------------------------------------------------------------------
# 引擎输入适配：把数据库记录转成引擎期望的 payload
# ---------------------------------------------------------------------------
def to_engine_payload(wb: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": wb.get("name"),
        "width_mm": wb["width_mm"],
        "height_mm": wb["height_mm"],
        "batten_width_mm": wb["batten_width_mm"],
        "hardware": [
            {"face": hw["face"], "lo_mm": hw["lo_mm"], "hi_mm": hw["hi_mm"]}
            for hw in wb.get("hardware", [])
        ],
        "holes": [
            {
                "id": h.get("id"), "face": h["face"], "seq": h["seq"],
                "x_mm": h["x_mm"], "y_mm": h["y_mm"],
                "diameter_mm": h["diameter_mm"], "drilled": bool(h.get("drilled")),
            }
            for h in wb.get("holes", [])
        ],
    }


# ---------------------------------------------------------------------------
# 写操作
# ---------------------------------------------------------------------------
def create_workbench(conn: sqlite3.Connection, data: dict[str, Any]) -> int:
    cur = conn.execute(
        "INSERT INTO workbench (name, width_mm, height_mm, batten_width_mm) "
        "VALUES (?, ?, ?, ?)",
        (
            str(data.get("name") or "未命名工作台"),
            float(data["width_mm"]),
            float(data["height_mm"]),
            float(data["batten_width_mm"]),
        ),
    )
    wid = int(cur.lastrowid)
    for hw in data.get("hardware", []):
        conn.execute(
            "INSERT INTO hardware (workbench_id, face, lo_mm, hi_mm) VALUES (?, ?, ?, ?)",
            (wid, hw["face"], float(hw["lo_mm"]), float(hw["hi_mm"])),
        )
    for h in data.get("holes", []):
        seq = _next_hole_seq(conn, wid, h["face"], h.get("seq"))
        conn.execute(
            "INSERT INTO hole (workbench_id, face, seq, x_mm, y_mm, diameter_mm) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (wid, h["face"], seq, float(h["x_mm"]), float(h["y_mm"]),
             float(h["diameter_mm"])),
        )
    conn.commit()
    return wid


def _next_hole_seq(conn: sqlite3.Connection, wid: int, face: str,
                   explicit: Any = None) -> int:
    if explicit is not None:
        return int(explicit)
    row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM hole "
        "WHERE workbench_id = ? AND face = ?",
        (wid, face),
    ).fetchone()
    return int(row["next_seq"])


def add_hardware(conn: sqlite3.Connection, wid: int, hw: dict[str, Any]) -> int:
    cur = conn.execute(
        "INSERT INTO hardware (workbench_id, face, lo_mm, hi_mm) VALUES (?, ?, ?, ?)",
        (wid, hw["face"], float(hw["lo_mm"]), float(hw["hi_mm"])),
    )
    conn.commit()
    return int(cur.lastrowid)


def delete_hardware(conn: sqlite3.Connection, hardware_id: int) -> int | None:
    row = conn.execute(
        "SELECT workbench_id FROM hardware WHERE id = ?", (hardware_id,)
    ).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM hardware WHERE id = ?", (hardware_id,))
    conn.commit()
    return int(row["workbench_id"])


def add_hole(conn: sqlite3.Connection, wid: int, hole: dict[str, Any]) -> int:
    seq = _next_hole_seq(conn, wid, hole["face"], hole.get("seq"))
    cur = conn.execute(
        "INSERT INTO hole (workbench_id, face, seq, x_mm, y_mm, diameter_mm) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (wid, hole["face"], seq, float(hole["x_mm"]), float(hole["y_mm"]),
         float(hole["diameter_mm"])),
    )
    conn.commit()
    return int(cur.lastrowid)


def delete_hole(conn: sqlite3.Connection, hole_id: int) -> int | None:
    row = conn.execute(
        "SELECT workbench_id FROM hole WHERE id = ?", (hole_id,)
    ).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM hole WHERE id = ?", (hole_id,))
    conn.commit()
    return int(row["workbench_id"])


def delete_workbench(conn: sqlite3.Connection, wid: int) -> bool:
    cur = conn.execute("DELETE FROM workbench WHERE id = ?", (wid,))
    conn.commit()
    return cur.rowcount > 0


def update_workbench(conn: sqlite3.Connection, wid: int, data: dict[str, Any]) -> None:
    conn.execute(
        """
        UPDATE workbench SET name = COALESCE(?, name),
                             width_mm = COALESCE(?, width_mm),
                             height_mm = COALESCE(?, height_mm),
                             batten_width_mm = COALESCE(?, batten_width_mm),
                             updated_at = datetime('now','localtime')
        WHERE id = ?
        """,
        (
            data.get("name"),
            data.get("width_mm"), data.get("height_mm"), data.get("batten_width_mm"),
            wid,
        ),
    )
    conn.commit()


def get_hole(conn: sqlite3.Connection, hole_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM hole WHERE id = ?", (hole_id,)).fetchone()


def mark_hole_drilled(conn: sqlite3.Connection, hole_id: int,
                      note: str = "") -> str:
    """登记实钻（幂等：已登记返回 already）。返回 ok / already / not_found。"""
    row = get_hole(conn, hole_id)
    if row is None:
        return "not_found"
    if row["drilled"]:
        return "already"
    conn.execute(
        "UPDATE hole SET drilled = 1, drilled_at = datetime('now','localtime') "
        "WHERE id = ?",
        (hole_id,),
    )
    conn.execute(
        "INSERT INTO drill_audit (hole_id, note) VALUES (?, ?)",
        (hole_id, note),
    )
    conn.commit()
    return "ok"


def retire_active_plans(conn: sqlite3.Connection, wid: int, reason: str) -> int:
    cur = conn.execute(
        "UPDATE plan SET status = 'retired', retired_reason = ? "
        "WHERE workbench_id = ? AND status = 'active'",
        (reason, wid),
    )
    conn.commit()
    return cur.rowcount


def get_plan(conn: sqlite3.Connection, plan_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM plan WHERE id = ?", (plan_id,)).fetchone()
    return parse_plan(row)


def insert_plan(conn: sqlite3.Connection, wid: int, result: dict[str, Any],
                source: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT COALESCE(MAX(version), 0) + 1 AS v FROM plan WHERE workbench_id = ?",
        (wid,),
    ).fetchone()
    version = int(row["v"])
    status = "active" if result["feasible"] else "infeasible"
    sm = result.get("scheme_max_each", {})
    sf = result.get("scheme_fixed", {})
    cur = conn.execute(
        """
        INSERT INTO plan (workbench_id, version, status, source, message, result_json,
                          max_total, fixed_total, max_moves)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            wid, version, status, source, result.get("message", ""),
            json.dumps(result, ensure_ascii=False),
            sm.get("total_drillable") if sm.get("feasible") else None,
            sf.get("total_drillable") if sf.get("feasible") else None,
            sm.get("moves") if sm.get("feasible") else None,
        ),
    )
    plan_id = int(cur.lastrowid)
    conn.commit()
    out = parse_plan(conn.execute("SELECT * FROM plan WHERE id = ?", (plan_id,)).fetchone())
    return out  # type: ignore[return-value]
