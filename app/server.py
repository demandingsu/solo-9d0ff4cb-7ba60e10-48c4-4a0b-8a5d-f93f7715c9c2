"""Flask 应用：页面路由 + JSON API（垫条摆放工作台）。

本地启动：
    PYTHONPATH=/tmp/pylibs python3 -m app.server
容器内由 gunicorn 加载 ``app.server:create_app``。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request

from . import db, engine
from .demo import DEMO_WORKBENCH

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=str(PROJECT_ROOT / "templates"),
        static_folder=str(PROJECT_ROOT / "static"),
    )
    app.json.ensure_ascii = False

    db.init_db()
    app.teardown_appcontext(db.close_db)

    def replan(conn, wid: int, source: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """停用当前生效方案 → 重新计算 → 写入新版本，返回 (result, plan)。"""
        db.retire_active_plans(conn, wid, reason="replan:" + source)
        wb = db.load_workbench(conn, wid)
        result = engine.plan_workbench(db.to_engine_payload(wb))  # type: ignore[arg-type]
        plan = db.insert_plan(conn, wid, result, source=source)
        return result, plan

    # ------------------------------------------------------------------ page
    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/health")
    def health():
        return jsonify(ok=True, service="batten-workbench", version="1.0.0",
                       db_path=db.DB_PATH)

    # ----------------------------------------------------------- workbenches
    @app.get("/api/workbenches")
    def list_workbenches():
        conn = db.get_db()
        return jsonify(ok=True, workbenches=db.list_workbenches(conn))

    def _validate_payload_or_400(payload: dict[str, Any]):
        errors = engine.validate_workbench_payload(payload)
        if errors:
            return (jsonify(ok=False, error="录入校验未通过", errors=errors), 400)
        return None

    @app.post("/api/workbenches")
    def create_workbench():
        data = request.get_json(silent=True) or {}
        bad = _validate_payload_or_400(data)
        if bad is not None:
            return bad
        conn = db.get_db()
        wid = db.create_workbench(conn, data)
        result, plan = replan(conn, wid, source="create")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail), 201

    @app.post("/api/demo/workbenches")
    def create_demo_workbench():
        conn = db.get_db()
        errors = engine.validate_workbench_payload(DEMO_WORKBENCH)
        if errors:  # 演示数据本身必须合法
            return jsonify(ok=False, error="演示数据校验失败", errors=errors), 500
        wid = db.create_workbench(conn, DEMO_WORKBENCH)
        result, plan = replan(conn, wid, source="demo")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail), 201

    @app.get("/api/workbenches/<int:wid>")
    def get_workbench(wid: int):
        conn = db.get_db()
        detail = db.workbench_detail(conn, wid)
        if detail is None:
            return jsonify(ok=False, error="工作台不存在"), 404
        return jsonify(ok=True, workbench=detail)

    @app.delete("/api/workbenches/<int:wid>")
    def delete_workbench(wid: int):
        conn = db.get_db()
        if db.load_workbench(conn, wid) is None:
            return jsonify(ok=False, error="工作台不存在"), 404
        db.delete_workbench(conn, wid)
        return jsonify(ok=True)

    @app.patch("/api/workbenches/<int:wid>")
    def update_workbench(wid: int):
        data = request.get_json(silent=True) or {}
        conn = db.get_db()
        wb = db.load_workbench(conn, wid)
        if wb is None:
            return jsonify(ok=False, error="工作台不存在"), 404
        patch: dict[str, Any] = {}
        for key in ("name", "width_mm", "height_mm", "batten_width_mm"):
            if key in data:
                patch[key] = data[key]
        candidate = dict(db.to_engine_payload(wb))
        candidate.update({k: v for k, v in patch.items() if k != "name"})
        if "name" in patch:
            candidate["name"] = patch["name"]
        bad = _validate_payload_or_400(candidate)
        if bad is not None:
            return bad
        db.update_workbench(conn, wid, patch)
        result, plan = replan(conn, wid, source="update")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail)

    # -------------------------------------------------------------- hardware
    @app.post("/api/workbenches/<int:wid>/hardware")
    def add_hardware(wid: int):
        hw = request.get_json(silent=True) or {}
        conn = db.get_db()
        wb = db.load_workbench(conn, wid)
        if wb is None:
            return jsonify(ok=False, error="工作台不存在"), 404
        candidate = dict(db.to_engine_payload(wb))
        candidate["hardware"] = candidate["hardware"] + [hw]
        bad = _validate_payload_or_400(candidate)
        if bad is not None:
            return bad
        db.add_hardware(conn, wid, hw)
        result, plan = replan(conn, wid, source="hardware_change")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail), 201

    @app.delete("/api/hardware/<int:hardware_id>")
    def remove_hardware(hardware_id: int):
        conn = db.get_db()
        wid = db.delete_hardware(conn, hardware_id)
        if wid is None:
            return jsonify(ok=False, error="五金记录不存在"), 404
        result, plan = replan(conn, wid, source="hardware_change")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail)

    # ----------------------------------------------------------------- holes
    @app.post("/api/workbenches/<int:wid>/holes")
    def add_hole(wid: int):
        hole = request.get_json(silent=True) or {}
        conn = db.get_db()
        wb = db.load_workbench(conn, wid)
        if wb is None:
            return jsonify(ok=False, error="工作台不存在"), 404
        candidate = dict(db.to_engine_payload(wb))
        candidate["holes"] = candidate["holes"] + [hole]
        bad = _validate_payload_or_400(candidate)
        if bad is not None:
            return bad
        db.add_hole(conn, wid, hole)
        result, plan = replan(conn, wid, source="hole_change")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail), 201

    @app.delete("/api/holes/<int:hole_id>")
    def remove_hole(hole_id: int):
        conn = db.get_db()
        wid = db.delete_hole(conn, hole_id)
        if wid is None:
            return jsonify(ok=False, error="孔不存在"), 404
        result, plan = replan(conn, wid, source="hole_change")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail)

    @app.post("/api/holes/<int:hole_id>/drilled")
    def mark_drilled(hole_id: int):
        """回填实钻：标记该孔已钻（幂等），并按余孔刷新两套摆法。"""
        body = request.get_json(silent=True) or {}
        conn = db.get_db()
        hole = db.get_hole(conn, hole_id)
        if hole is None:
            return jsonify(ok=False, error="孔不存在"), 404
        status = db.mark_hole_drilled(conn, hole_id, note=str(body.get("note", "") or ""))
        wid = int(hole["workbench_id"])
        result, plan = replan(conn, wid, source="drilled")
        detail = db.workbench_detail(conn, wid)
        return jsonify(
            ok=True, feasible=result["feasible"], message=result["message"],
            plan=plan, workbench=detail,
            already_drilled=(status == "already"),
        )

    # ----------------------------------------------------------------- plans
    @app.get("/api/plans/<int:plan_id>")
    def get_plan(plan_id: int):
        conn = db.get_db()
        plan = db.get_plan(conn, plan_id)
        if plan is None:
            return jsonify(ok=False, error="方案版本不存在"), 404
        return jsonify(ok=True, plan=plan)

    @app.post("/api/workbenches/<int:wid>/plans")
    def regenerate_plan(wid: int):
        conn = db.get_db()
        if db.load_workbench(conn, wid) is None:
            return jsonify(ok=False, error="工作台不存在"), 404
        result, plan = replan(conn, wid, source="manual_regenerate")
        detail = db.workbench_detail(conn, wid)
        return jsonify(ok=True, feasible=result["feasible"],
                       message=result["message"], plan=plan, workbench=detail)

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify(ok=False, error="接口不存在"), 404
        return render_template("index.html"), 404

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, threaded=True)
