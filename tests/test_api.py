"""HTTP / 持久化 / 实钻刷新工作流自测（Flask test client + 临时 SQLite）。"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db  # noqa: E402
from app.demo import DEMO_WORKBENCH  # noqa: E402
from app.server import create_app  # noqa: E402


class ApiCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self._old_db_path = db.DB_PATH
        db.DB_PATH = self.db_path
        db.init_db(self.db_path)
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        db.DB_PATH = self._old_db_path
        self.tmp.cleanup()

    def post_json(self, path, payload):
        return self.client.post(path, data=json.dumps(payload),
                                content_type="application/json")

    def test_health_and_index(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("垫条摆放工作台".encode("utf-8"), page.data)

    def test_create_demo_and_two_schemes(self):
        r = self.post_json("/api/demo/workbenches", {})
        self.assertEqual(r.status_code, 201, r.data)
        data = r.get_json()
        self.assertTrue(data["feasible"])
        wb = data["workbench"]
        self.assertEqual(len(wb["hardware"]), 4)
        self.assertEqual(len(wb["holes"]), 8)
        plan = data["plan"]
        self.assertEqual(plan["status"], "active")
        result = plan["result"]
        sm, sf = result["scheme_max_each"], result["scheme_fixed"]
        self.assertEqual(sm["total_drillable"], 8)
        self.assertEqual(sm["moves"], 1)
        self.assertEqual(sf["total_drillable"], 7)
        self.assertEqual(sf["moves"], 0)
        # 列表接口可见
        lst = self.client.get("/api/workbenches").get_json()["workbenches"]
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0]["latest_plan_status"], "active")
        self.assertEqual(lst[0]["latest_max_total"], 8)
        self.assertEqual(lst[0]["latest_fixed_total"], 7)

    def test_validation_errors_return_400(self):
        bad = {
            "name": "坏台", "width_mm": 100, "height_mm": 100, "batten_width_mm": 60,
            "hardware": [], "holes": [],
        }
        r = self.post_json("/api/workbenches", bad)
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.get_json()["errors"])

        bad_hw = dict(DEMO_WORKBENCH)
        bad_hw["hardware"] = [{"face": "front", "lo_mm": 900, "hi_mm": 1200}]
        r2 = self.post_json("/api/workbenches", bad_hw)
        self.assertEqual(r2.status_code, 400)
        self.assertTrue(any("超出板宽" in e for e in r2.get_json()["errors"]))

    def test_drill_marks_and_refreshes_schemes_with_versioning(self):
        created = self.post_json("/api/demo/workbenches", {}).get_json()
        wid = created["workbench"]["id"]
        # 登记正面孔4（id 对应正面第 4 个）
        front_holes = [h for h in created["workbench"]["holes"] if h["face"] == "front"]
        hid = next(h["id"] for h in front_holes if h["seq"] == 4)

        r = self.post_json(f"/api/holes/{hid}/drilled", {})
        self.assertEqual(r.status_code, 200, r.data)
        data = r.get_json()
        self.assertFalse(data["already_drilled"])
        wb = data["workbench"]
        hole = next(h for h in wb["holes"] if h["id"] == hid)
        self.assertTrue(hole["drilled"])
        self.assertIsNotNone(hole["drilled_at"])
        # 方案一正面可钻少 1：4 -> 3
        sm = data["plan"]["result"]["scheme_max_each"]
        self.assertEqual(sm["rounds"]["front"]["drillable_count"], 3)
        self.assertNotIn(4, sm["rounds"]["front"]["drillable_holes"])
        # 版本：v2 active(drilled)，v1 retired
        statuses = [(p["version"], p["status"], p["source"], p["retired_reason"])
                    for p in wb["plans"]]
        self.assertIn((2, "active", "drilled", ""), statuses)
        self.assertIn((1, "retired", "demo", "replan:drilled"), statuses)

        # 重复登记幂等
        r2 = self.post_json(f"/api/holes/{hid}/drilled", {})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.get_json()["already_drilled"])

        # 不存在的孔
        r3 = self.post_json("/api/holes/999999/drilled", {})
        self.assertEqual(r3.status_code, 404)

    def test_add_and_delete_hardware_and_hole_replan(self):
        created = self.post_json("/api/demo/workbenches", {}).get_json()
        wid = created["workbench"]["id"]

        new_hw = {"face": "front", "lo_mm": 300, "hi_mm": 360}
        r = self.post_json(f"/api/workbenches/{wid}/hardware", new_hw)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(len(r.get_json()["workbench"]["hardware"]), 5)

        new_hole = {"face": "back", "x_mm": 480, "y_mm": 200, "diameter_mm": 8}
        r2 = self.post_json(f"/api/workbenches/{wid}/holes", new_hole)
        self.assertEqual(r2.status_code, 201, r2.data)
        self.assertEqual(len(r2.get_json()["workbench"]["holes"]), 9)

        # 非法五金被 400
        bad = self.post_json(f"/api/workbenches/{wid}/hardware",
                             {"face": "front", "lo_mm": 500, "hi_mm": 400})
        self.assertEqual(bad.status_code, 400)

        detail = self.client.get(f"/api/workbenches/{wid}").get_json()["workbench"]
        hw_id = detail["hardware"][-1]["id"]
        hole_id = detail["holes"][-1]["id"]
        self.assertEqual(self.client.delete(f"/api/hardware/{hw_id}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/holes/{hole_id}").status_code, 200)
        detail2 = self.client.get(f"/api/workbenches/{wid}").get_json()["workbench"]
        self.assertEqual(len(detail2["hardware"]), 4)
        self.assertEqual(len(detail2["holes"]), 8)

    def test_update_dims_and_delete_workbench(self):
        created = self.post_json("/api/demo/workbenches", {}).get_json()
        wid = created["workbench"]["id"]
        r = self.client.patch(f"/api/workbenches/{wid}",
                              json={"batten_width_mm": 80})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.get_json()["workbench"]["batten_width_mm"], 80.0)

        # 改成放不下两根垫条 -> 400
        r2 = self.client.patch(f"/api/workbenches/{wid}",
                               json={"batten_width_mm": 600})
        self.assertEqual(r2.status_code, 400)

        self.assertEqual(self.client.delete(f"/api/workbenches/{wid}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/workbenches/{wid}").status_code, 404)

    def test_plan_snapshot_endpoint(self):
        created = self.post_json("/api/demo/workbenches", {}).get_json()
        pid = created["plan"]["id"]
        r = self.client.get(f"/api/plans/{pid}")
        self.assertEqual(r.status_code, 200)
        result = r.get_json()["plan"]["result"]
        self.assertIn("scheme_max_each", result)
        self.assertIn("scheme_fixed", result)
        self.assertEqual(self.client.get("/api/plans/999999").status_code, 404)

    def test_persistence_across_app_instances(self):
        tmp = tempfile.TemporaryDirectory()
        path = os.path.join(tmp.name, "persist.db")
        old = db.DB_PATH
        db.DB_PATH = path
        try:
            db.init_db(path)
            app1 = create_app()
            c1 = app1.test_client()
            r = c1.post("/api/demo/workbenches", data=json.dumps({}),
                        content_type="application/json")
            self.assertEqual(r.status_code, 201)
            wid = r.get_json()["workbench"]["id"]

            app2 = create_app()
            c2 = app2.test_client()
            lst = c2.get("/api/workbenches").get_json()["workbenches"]
            self.assertTrue(any(b["id"] == wid for b in lst))
            detail = c2.get(f"/api/workbenches/{wid}").get_json()["workbench"]
            self.assertEqual(len(detail["holes"]), 8)
            self.assertIsNotNone(detail["plan"])
        finally:
            db.DB_PATH = old
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
