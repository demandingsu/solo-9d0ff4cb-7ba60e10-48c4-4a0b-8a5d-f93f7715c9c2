#!/usr/bin/env python3
"""交付前自测脚本（垫条摆放工作台）。

用法：
  python3 scripts/selfcheck.py                 # 仅跑核心引擎断言（无需 Flask）
  BASE_URL=http://127.0.0.1:5000 python3 scripts/selfcheck.py   # 追加在线 HTTP 冒烟

退出码 0 表示全部通过。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import engine  # noqa: E402
from app.demo import DEMO_WORKBENCH  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name} {detail}")


def engine_checks() -> None:
    print("== 引擎规则 ==")
    check("演示数据通过录入校验", engine.validate_workbench_payload(DEMO_WORKBENCH) == [])

    res = engine.plan_workbench(DEMO_WORKBENCH)
    sm, sf = res["scheme_max_each"], res["scheme_fixed"]
    check("方案一可行且两面合计 8 孔",
          sm["feasible"] and sm["total_drillable"] == 8, str(sm)[:200])
    check("方案一正面 4 孔、背面 4 孔",
          sm["rounds"]["front"]["drillable_count"] == 4
          and sm["rounds"]["back"]["drillable_count"] == 4)
    check("方案一同数下只挪 1 根（右垫条）",
          sm["moves"] == 1 and sm["moved_battens"] == ["右垫条"], str(sm["moved_battens"]))
    check("方案一正面趟右垫条 640、背面趟 900",
          sm["rounds"]["front"]["right_edge_mm"] == 640.0
          and sm["rounds"]["back"]["right_edge_mm"] == 900.0)
    check("方案二可行、翻面 0 挪、合计 7 孔",
          sf["feasible"] and sf["moves"] == 0 and sf["total_drillable"] == 7, str(sf)[:200])

    # 贴边合法、内部重叠非法
    iv = engine.allowed_edge_intervals(1000.0, 60.0, "left", [(120, 200)])
    check("贴边点 l=60（l+b=120）合法",
          any(lo - 1e-9 <= 60 <= hi + 1e-9 for lo, hi in iv))
    check("内部重叠点 l=61 非法",
          not any(lo - 1e-9 <= 61 <= hi + 1e-9 for lo, hi in iv))

    # 实钻剔除
    import copy
    p = copy.deepcopy(DEMO_WORKBENCH)
    for h in p["holes"]:
        if (h["face"], h["seq"]) == ("back", 4):
            h["drilled"] = True
    r2 = engine.plan_workbench(p)
    check("回填实钻后该孔从两套方案剔除",
          4 not in r2["scheme_max_each"]["rounds"]["back"]["drillable_holes"]
          and r2["scheme_max_each"]["total_drillable"] == 7
          and r2["scheme_fixed"]["total_drillable"] == 7
          and r2["scheme_fixed"]["faces"]["back"]["drillable_holes"] == [1, 2, 3])

    # 摆不成诊断
    blocked = copy.deepcopy(DEMO_WORKBENCH)
    blocked["hardware"] = [
        {"face": "front", "lo_mm": 0, "hi_mm": 500},
        {"face": "back", "lo_mm": 0, "hi_mm": 500},
    ]
    r3 = engine.plan_workbench(blocked)
    check("半区被占满时两套方案都标明摆不成",
          not r3["scheme_max_each"]["feasible"]
          and not r3["scheme_fixed"]["feasible"]
          and bool(r3["scheme_max_each"]["diagnostics"]))


def http_json(base: str, method: str, path: str, payload=None):
    url = base.rstrip("/") + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, {"_raw": raw[:200]}
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return e.code, {}


def http_checks(base: str) -> None:
    print(f"== 在线 HTTP 冒烟（{base}） ==")
    status, health = http_json(base, "GET", "/api/health")
    check("GET /api/health 200", status == 200 and health.get("ok") is True, str(health))

    status, demo = http_json(base, "POST", "/api/demo/workbenches", {})
    check("POST /api/demo/workbenches 201", status == 201, f"{status} {demo}")
    wid = demo["workbench"]["id"]
    result = demo["plan"]["result"]
    check("方案一 8 孔 / 挪 1 根",
          result["scheme_max_each"]["total_drillable"] == 8
          and result["scheme_max_each"]["moves"] == 1)
    check("方案二不挪 7 孔",
          result["scheme_fixed"]["moves"] == 0
          and result["scheme_fixed"]["total_drillable"] == 7)

    # 登记一个实钻孔并验证刷新
    back4 = next(h for h in demo["workbench"]["holes"]
                 if h["face"] == "back" and h["seq"] == 4)
    status, dr = http_json(base, "POST", f"/api/holes/{back4['id']}/drilled", {})
    check("登记实钻 200 并刷新", status == 200 and dr.get("workbench") is not None, str(dr)[:200])
    plans = dr["workbench"]["plans"]
    check("旧表停用、新表生效",
          any(p["status"] == "retired" and p["retired_reason"] == "replan:drilled"
              for p in plans) and plans[0]["status"] == "active")
    check("背面孔4 已从方案一可钻清单剔除",
          4 not in dr["plan"]["result"]["scheme_max_each"]["rounds"]["back"]["drillable_holes"])
    # 幂等
    status, again = http_json(base, "POST", f"/api/holes/{back4['id']}/drilled", {})
    check("重复登记幂等", status == 200 and again.get("already_drilled") is True)

    # 校验失败 400
    status, bad = http_json(base, "POST", "/api/workbenches", {
        "name": "校验冒烟", "width_mm": 100, "height_mm": 100, "batten_width_mm": 60,
        "hardware": [], "holes": []})
    check("两垫条超宽返回 400 与错误清单",
          status == 400 and bool(bad.get("errors")), str(bad)[:200])

    status, page = http_json(base, "GET", "/")
    check("首页 HTML 可访问", status == 200)
    for asset in ("/static/app.js", "/static/styles.css"):
        try:
            with urllib.request.urlopen(base.rstrip("/") + asset, timeout=10) as resp:
                check(f"静态资源 {asset} 200", resp.status == 200)
        except Exception as e:  # noqa: BLE001
            check(f"静态资源 {asset} 200", False, str(e))

    status, lst = http_json(base, "GET", "/api/workbenches")
    check("工作台列表含刚创建记录",
          status == 200 and any(b["id"] == wid for b in lst.get("workbenches", [])))


def main() -> int:
    engine_checks()
    base = os.environ.get("BASE_URL")
    if base:
        http_checks(base)
    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
