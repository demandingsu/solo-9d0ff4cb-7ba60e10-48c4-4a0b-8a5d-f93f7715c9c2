"""引擎层关键功能自测：校验、可行域、贴边、两套摆法、实钻剔除与摆不成诊断。"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import engine  # noqa: E402
from app.demo import DEMO_WORKBENCH  # noqa: E402


def demo_payload(**over):
    p = copy.deepcopy(DEMO_WORKBENCH)
    p.update(over)
    return p


class ValidationTests(unittest.TestCase):
    def test_demo_payload_valid(self):
        self.assertEqual(engine.validate_workbench_payload(DEMO_WORKBENCH), [])

    def test_dimensions_must_be_positive(self):
        errors = engine.validate_workbench_payload(
            {"width_mm": 0, "height_mm": 600, "batten_width_mm": 60})
        self.assertTrue(any("板宽" in e for e in errors))

    def test_two_battens_must_fit_width(self):
        errors = engine.validate_workbench_payload(
            {"width_mm": 100, "height_mm": 100, "batten_width_mm": 60})
        self.assertTrue(any("超过板宽" in e for e in errors), errors)

    def test_hardware_range_and_face(self):
        bad = demo_payload(hardware=[
            {"face": "side", "lo_mm": 10, "hi_mm": 20},
            {"face": "front", "lo_mm": 900, "hi_mm": 1200},   # 超出板宽
            {"face": "back", "lo_mm": 100, "hi_mm": 80},      # 右缘 <= 左缘
        ])
        errors = engine.validate_workbench_payload(bad)
        self.assertTrue(any("面别" in e for e in errors))
        self.assertTrue(any("超出板宽" in e for e in errors))
        self.assertTrue(any("右缘必须大于左缘" in e for e in errors))

    def test_hole_must_stay_inside_width(self):
        bad = demo_payload(holes=[
            {"face": "front", "seq": 1, "x_mm": 995, "y_mm": 100, "diameter_mm": 20}])
        errors = engine.validate_workbench_payload(bad)
        self.assertTrue(any("横向超出板宽" in e for e in errors), errors)


class DomainAndGeometryTests(unittest.TestCase):
    def test_base_half_domains(self):
        W, b = 1000.0, 60.0
        self.assertEqual(engine._base_domain(W, b, "left"), (0.0, 440.0))
        self.assertEqual(engine._base_domain(W, b, "right"), (500.0, 940.0))

    def test_forbidden_open_interval_keeps_touching_edges(self):
        W, b = 1000.0, 60.0
        # 五金 [60,120]：禁域 (0,120)，贴边点 0 与 120 都应保留
        iv = engine.allowed_edge_intervals(W, b, "left", [(60, 120)])
        flats = [v for pair in iv for v in pair]
        self.assertIn(0.0, flats)
        self.assertIn(120.0, flats)
        # 内部点 60 必须不可行
        self.assertFalse(any(lo - engine.EPS <= 60 <= hi + engine.EPS for lo, hi in iv))

    def test_edge_touch_is_legal_but_overlap_is_not(self):
        W, b = 1000.0, 60.0
        # 左垫条贴五金 [120,200] 左缘：l+b=120 -> l=60 合法；l=61 则重叠非法
        iv = engine.allowed_edge_intervals(W, b, "left", [(120, 200)])
        self.assertTrue(any(lo - engine.EPS <= 60 <= hi + engine.EPS for lo, hi in iv))
        self.assertFalse(any(lo - engine.EPS <= 61 <= hi + engine.EPS for lo, hi in iv))

    def test_full_half_blocked_means_no_domain(self):
        W, b = 1000.0, 60.0
        # 五金 [0,500]：左半基础域 [0,440] 全在禁域 (-60,500) 内，只剩不可行内部
        iv = engine.allowed_edge_intervals(W, b, "left", [(0, 500)])
        self.assertEqual(iv, [])


class SchemeTests(unittest.TestCase):
    def test_demo_scheme_numbers(self):
        res = engine.plan_workbench(demo_payload())
        sm, sf = res["scheme_max_each"], res["scheme_fixed"]
        # 方案一：两面各 4 孔、合计 8，仅挪右垫条 1 根
        self.assertTrue(sm["feasible"])
        self.assertEqual(sm["rounds"]["front"]["drillable_holes"], [1, 2, 3, 4])
        self.assertEqual(sm["rounds"]["back"]["drillable_holes"], [1, 2, 3, 4])
        self.assertEqual(sm["moves"], 1)
        self.assertEqual(sm["moved_battens"], ["右垫条"])
        self.assertEqual(sm["total_drillable"], 8)
        # 正面趟 r=640，背面趟 r=900，左垫条两面都 0
        self.assertEqual(sm["rounds"]["front"]["right_edge_mm"], 640.0)
        self.assertEqual(sm["rounds"]["back"]["right_edge_mm"], 900.0)
        self.assertEqual(sm["rounds"]["front"]["left_edge_mm"], 0.0)
        self.assertEqual(sm["rounds"]["back"]["left_edge_mm"], 0.0)
        # 方案二：不挪，合计 7（正面 4 + 背面 3）
        self.assertTrue(sf["feasible"])
        self.assertEqual(sf["moves"], 0)
        self.assertEqual(sf["total_drillable"], 7)
        self.assertEqual(sf["faces"]["front"]["drillable_count"], 4)
        self.assertEqual(sf["faces"]["back"]["drillable_count"], 3)
        self.assertEqual(sf["faces"]["back"]["drillable_holes"], [1, 2, 3])

    def test_hole_entirely_inside_inner_gap_tangent_counts(self):
        # 孔口 [295,305]，内沿恰为 295 / 305（相切）应算落入
        h = {"lo_mm": 295.0, "hi_mm": 305.0, "drilled": False}
        self.assertTrue(engine._hole_in_gap(h, 295.0, 305.0))
        self.assertFalse(engine._hole_in_gap(h, 296.0, 305.0))
        h2 = dict(h, drilled=True)
        self.assertFalse(engine._hole_in_gap(h2, 295.0, 305.0))

    def test_drilled_holes_are_excluded_and_schemes_refresh(self):
        p = demo_payload()
        for h in p["holes"]:
            if (h["face"], h["seq"]) in (("front", 4), ("back", 4)):
                h["drilled"] = True
        res = engine.plan_workbench(p)
        sm, sf = res["scheme_max_each"], res["scheme_fixed"]
        self.assertNotIn(4, sm["rounds"]["front"]["drillable_holes"])
        self.assertNotIn(4, sm["rounds"]["back"]["drillable_holes"])
        self.assertEqual(sm["rounds"]["front"]["drillable_count"], 3)
        self.assertEqual(sf["total_drillable"], 6)

    def test_both_schemes_infeasible_when_half_blocked(self):
        p = demo_payload(hardware=[
            {"face": "front", "lo_mm": 0, "hi_mm": 500},
            {"face": "back", "lo_mm": 0, "hi_mm": 500},
        ])
        res = engine.plan_workbench(p)
        self.assertFalse(res["feasible"])
        self.assertFalse(res["scheme_max_each"]["feasible"])
        self.assertFalse(res["scheme_fixed"]["feasible"])
        self.assertTrue(res["scheme_max_each"]["diagnostics"])
        self.assertTrue(res["scheme_fixed"]["diagnostics"])

    def test_only_fixed_scheme_infeasible(self):
        # 正面趟左垫条只能 l<=140，背面趟只能 l>=300 -> 公共左域为空
        p = {
            "name": "互斥", "width_mm": 1000, "height_mm": 600, "batten_width_mm": 60,
            "hardware": [
                {"face": "front", "lo_mm": 0, "hi_mm": 300},
                {"face": "back", "lo_mm": 200, "hi_mm": 500},
            ],
            "holes": [
                {"face": "front", "seq": 1, "x_mm": 500, "y_mm": 150, "diameter_mm": 10},
                {"face": "back", "seq": 1, "x_mm": 500, "y_mm": 350, "diameter_mm": 10},
            ],
        }
        res = engine.plan_workbench(p)
        self.assertTrue(res["scheme_max_each"]["feasible"])
        self.assertFalse(res["scheme_fixed"]["feasible"])
        self.assertTrue(any("公共" in d or "同时躲开" in d
                            for d in res["scheme_fixed"]["diagnostics"]))

    def test_max_each_prefers_fewer_moves_on_tie(self):
        # 构造两面各自最优都能在同一组摆放达成（0 挪），且存在其它等量但需挪的摆放
        p = {
            "name": "少挪优先", "width_mm": 1000, "height_mm": 600, "batten_width_mm": 60,
            "hardware": [
                {"face": "front", "lo_mm": 100, "hi_mm": 180},
                {"face": "back", "lo_mm": 100, "hi_mm": 180},
            ],
            "holes": [
                {"face": "front", "seq": 1, "x_mm": 400, "y_mm": 150, "diameter_mm": 10},
                {"face": "back", "seq": 1, "x_mm": 600, "y_mm": 350, "diameter_mm": 10},
            ],
        }
        res = engine.plan_workbench(p)
        sm = res["scheme_max_each"]
        self.assertTrue(sm["feasible"])
        # 两面各 1 孔，且存在公共摆放同时满足 -> 最少 0 挪
        self.assertEqual(sm["moves"], 0)
        self.assertEqual(sm["rounds"]["front"]["drillable_count"], 1)
        self.assertEqual(sm["rounds"]["back"]["drillable_count"], 1)

    def test_shared_interior_position_counts_as_zero_move(self):
        # 回归：两面各面最优可在同一个“内部位置”（非本面边界点）同时达成，
        # 方案一必须能选出 0 挪的公共摆放，而不是各取边界点后多挪。
        p = {
            "name": "跨面共用内部点", "width_mm": 500, "height_mm": 300,
            "batten_width_mm": 40,
            "hardware": [
                {"face": "front", "lo_mm": 185, "hi_mm": 245},
                {"face": "front", "lo_mm": 390, "hi_mm": 420},
                {"face": "front", "lo_mm": 390, "hi_mm": 425},
                {"face": "back", "lo_mm": 160, "hi_mm": 225},
                {"face": "back", "lo_mm": 420, "hi_mm": 470},
                {"face": "back", "lo_mm": 425, "hi_mm": 480},
            ],
            "holes": [
                {"face": "front", "seq": 1, "x_mm": 390, "y_mm": 100, "diameter_mm": 20},
                {"face": "front", "seq": 2, "x_mm": 290, "y_mm": 100, "diameter_mm": 20},
                {"face": "front", "seq": 3, "x_mm": 230, "y_mm": 100, "diameter_mm": 20},
                {"face": "back", "seq": 1, "x_mm": 230, "y_mm": 200, "diameter_mm": 10,
                 "drilled": True},
                {"face": "back", "seq": 2, "x_mm": 210, "y_mm": 200, "diameter_mm": 10,
                 "drilled": True},
            ],
        }
        res = engine.plan_workbench(p)
        sm = res["scheme_max_each"]
        self.assertTrue(sm["feasible"])
        # 存在公共摆放 (l=0, r=300)：正面可钻 2、背面待钻孔为 0，二者均为各自最大值，0 挪
        self.assertEqual(sm["moves"], 0)
        self.assertEqual(sm["rounds"]["front"]["drillable_count"], 2)
        self.assertEqual(sm["rounds"]["back"]["drillable_count"], 0)
        self.assertEqual(sm["rounds"]["front"]["left_edge_mm"],
                         sm["rounds"]["back"]["left_edge_mm"])
        self.assertEqual(sm["rounds"]["front"]["right_edge_mm"],
                         sm["rounds"]["back"]["right_edge_mm"])

    def test_merged_hardware_must_not_drop_cross_face_edge_point(self):
        # 回归：两面五金在投影上重叠，合并会吞掉背面段 [255,310] 的端点 310；
        # 但正面朝上（背面五金朝下）时 r=310 是贴背面五金右缘的合法点，能一次收 3 孔。
        p = {
            "name": "合并端点回归", "width_mm": 400, "height_mm": 300,
            "batten_width_mm": 40,
            "hardware": [
                {"face": "front", "lo_mm": 290, "hi_mm": 350},
                {"face": "back", "lo_mm": 255, "hi_mm": 310},
                {"face": "back", "lo_mm": 150, "hi_mm": 200},
                {"face": "back", "lo_mm": 50, "hi_mm": 75},
                {"face": "back", "lo_mm": 360, "hi_mm": 385},
            ],
            "holes": [
                {"face": "front", "seq": 1, "x_mm": 200, "y_mm": 100, "diameter_mm": 10},
                {"face": "front", "seq": 2, "x_mm": 220, "y_mm": 100, "diameter_mm": 20},
                {"face": "front", "seq": 3, "x_mm": 280, "y_mm": 100, "diameter_mm": 20},
            ],
        }
        res = engine.plan_workbench(p)
        front = res["scheme_max_each"]["rounds"]["front"]
        # 内沿开口到 310 即可同时收口孔 1[195,205]、2[210,230]、3[270,290]
        self.assertTrue(front["feasible"])
        self.assertEqual(front["drillable_count"], 3)
        self.assertEqual(front["drillable_holes"], [1, 2, 3])
        self.assertGreaterEqual(front["right_edge_mm"], 310.0)
        # 关键：背面段端点 310 必须仍在可行候选中（不能被跨面合并吞掉）
        self.assertTrue(engine._edge_feasible(
            400.0, 40.0, "right", 310.0,
            engine.hardware_ranges(p, "back")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
