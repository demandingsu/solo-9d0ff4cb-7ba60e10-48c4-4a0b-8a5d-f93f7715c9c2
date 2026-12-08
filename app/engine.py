"""展板翻面钻孔 · 垫条摆放规划核心（纯函数，不依赖 Flask / 数据库）。

题意与坐标约定
--------------
* 单位全部为毫米(mm)。板宽 ``W``、两根垫条等宽 ``b``；垫条沿板高方向通长摆放，
  因此本问题只关心**横向区间**。
* 板沿竖直边翻面，两次摆放都把板左缘对准台面同一条线。关键事实：每面的横向量
  都「从该面所见的左边量起」，而翻面只是把板绕竖轴转 180°——该面所见左缘在两次
  摆放中都对准台面同一条基准线，所以**两面各自的所见左缘坐标在台面坐标系里天然
  重合**，五金范围与孔位范围无需做 ``W - x`` 镜像即可直接比较。
* 左垫条区间 ``[l, l+b]`` 必须整体落在左半区（``l+b <= W/2``，可压中线、可贴板
  左缘）；右垫条区间 ``[r, r+b]`` 整体落在右半区（``r >= W/2``，可贴板右缘）。
* 垫条可以与朝下面凸出五金**贴边**，但不得与其发生严格内部重叠；即允许
  ``l+b == 五金左缘`` 或 ``l == 五金右缘``。
* 某面朝上（被钻）时，只有**孔口整个落在两根垫条内沿之间**
  （``l+b <= 孔左缘`` 且 ``孔右缘 <= r``，边界相切算落入）且**尚未实钻**的孔，
  才列入这一趟可钻的孔。

两套摆法
--------
* 方案一 ``max_each``：两面各自取可钻孔数最多的摆法；同为最多时，选翻面时需要
  挪动的垫条根数最少的一组（再并列用确定性字典序）。
* 方案二 ``fixed``：翻面时两根垫条都不挪（同一组左右缘要同时躲开两面五金），
  使两面合计可钻孔数最多。
任一方案不存在合法摆放时，``feasible=False`` 并给出中文诊断。
"""

from __future__ import annotations

import math
from typing import Any

EPS = 1e-6            # 几何容差（mm）
ROUND_DIGITS = 3      # 输出位置保留位数
MAX_HARDWARE = 64     # 单面五金段数的录入上限（演示场景足够）
MAX_HOLES = 128       # 单面孔数的录入上限

FACE_CN = {"front": "正面", "back": "背面"}
FACES = ("front", "back")
OPPOSITE = {"front": "back", "back": "front"}


class ValidationError(ValueError):
    """录入数据不满足几何 / 业务约束，``errors`` 收集全部中文错误。"""

    def __init__(self, errors: list[str]):
        self.errors = [str(e) for e in errors]
        super().__init__("；".join(self.errors))


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def rnd(value: float) -> float:
    """输出用：去掉浮点尾差。"""
    return round(float(value), ROUND_DIGITS)


def as_number(value: Any, label: str, errors: list[str], *,
              non_negative: bool = False, max_value: float | None = None) -> float | None:
    """把输入安全转成有限数值；失败时把中文错误追加到 errors。"""
    if value is None or value == "":
        errors.append(f"{label}不能为空")
        return None
    try:
        num = float(value)
    except (type(None), TypeError, ValueError):
        errors.append(f"{label}必须是数字（毫米），当前为 {value!r}")
        return None
    if not math.isfinite(num):
        errors.append(f"{label}必须是有限数字")
        return None
    if non_negative:
        if num < -EPS:
            errors.append(f"{label}不能为负，当前为 {num:g}")
            return None
    elif num <= 0:
        errors.append(f"{label}必须大于 0，当前为 {num:g}")
        return None
    if max_value is not None and num > max_value + EPS:
        errors.append(f"{label}过大（上限 {max_value:g} mm）")
        return None
    return num


def face_cn(face: str) -> str:
    return FACE_CN.get(face, str(face))


def merge_ranges(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """合并相交 / 相接的闭区间，返回按左缘升序的区间列表。"""
    if not ranges:
        return []
    items = sorted((float(a), float(c)) for a, c in ranges)
    merged: list[list[float]] = []
    for a, c in items:
        if not merged or a > merged[-1][1] + EPS:
            merged.append([a, c])
        else:
            merged[-1][1] = max(merged[-1][1], c)
    return [(a, c) for a, c in merged]


# ---------------------------------------------------------------------------
# 录入校验（一次性收集全部中文错误）
# ---------------------------------------------------------------------------
def validate_workbench_payload(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    width = as_number(data.get("width_mm"), "板宽", errors, max_value=100000)
    height = as_number(data.get("height_mm"), "板高", errors, max_value=100000)
    batten = as_number(data.get("batten_width_mm"), "垫条宽度", errors, max_value=100000)

    if width is not None and batten is not None and batten * 2.0 > width + EPS:
        errors.append(
            f"两根垫条各宽 {batten:g} mm，合计 {2 * batten:g} mm 超过板宽 {width:g} mm，"
            "无法分置中线两侧且各自在板内"
        )

    raw_hw = data.get("hardware")
    if raw_hw is None:
        raw_hw = []
    if not isinstance(raw_hw, list):
        errors.append("五金数据格式错误：hardware 必须是数组")
        raw_hw = []
    hw_counts = {"front": 0, "back": 0}
    for i, item in enumerate(raw_hw):
        if not isinstance(item, dict):
            errors.append(f"第 {i + 1} 段五金数据格式错误")
            continue
        face = item.get("face")
        if face not in FACE_CN:
            errors.append(f"第 {i + 1} 段五金：面别必须是 front（正面）或 back（背面）")
            continue
        hw_counts[face] += 1
        label = f"{face_cn(face)}五金第 {hw_counts[face]} 段"
        lo = as_number(item.get("lo_mm"), f"{label} 左缘", errors, non_negative=True)
        hi = as_number(item.get("hi_mm"), f"{label} 右缘", errors, non_negative=True)
        if lo is not None and hi is not None:
            if hi <= lo + EPS:
                errors.append(f"{label} 右缘必须大于左缘（当前 {lo:g} ~ {hi:g} mm）")
            if width is not None:
                if lo < -EPS or hi > width + EPS:
                    errors.append(f"{label} 范围 {lo:g}~{hi:g} mm 超出板宽 0~{width:g} mm")

    raw_holes = data.get("holes")
    if raw_holes is None:
        raw_holes = []
    if not isinstance(raw_holes, list):
        errors.append("孔位数据格式错误：holes 必须是数组")
        raw_holes = []
    hole_counts = {"front": 0, "back": 0}
    for i, item in enumerate(raw_holes):
        if not isinstance(item, dict):
            errors.append(f"第 {i + 1} 个孔数据格式错误")
            continue
        face = item.get("face")
        if face not in FACE_CN:
            errors.append(f"第 {i + 1} 个孔：面别必须是 front（正面）或 back（背面）")
            continue
        hole_counts[face] += 1
        label = f"{face_cn(face)}孔{hole_counts[face]}"
        x = as_number(item.get("x_mm"), f"{label} 孔心 X", errors, non_negative=True)
        y = as_number(item.get("y_mm"), f"{label} 孔心 Y", errors, non_negative=True)
        dia = as_number(item.get("diameter_mm"), f"{label} 孔径", errors)
        if x is None or y is None or dia is None:
            continue
        r = dia / 2.0
        if width is not None and (x - r < -EPS or x + r > width + EPS):
            errors.append(
                f"{label} 孔口横向超出板宽：X={x:g}，半径={r:g}，"
                f"范围 {x - r:g}~{x + r:g} mm 需落在 0~{width:g} mm 内"
            )
        if height is not None and (y - r < -EPS or y + r > height + EPS):
            errors.append(
                f"{label} 孔口纵向超出板高：Y={y:g}，半径={r:g}，"
                f"范围 {y - r:g}~{y + r:g} mm 需落在 0~{height:g} mm 内"
            )

    if hw_counts["front"] + hw_counts["back"] > MAX_HARDWARE:
        errors.append(f"五金段数合计上限 {MAX_HARDWARE} 段")
    if hole_counts["front"] + hole_counts["back"] > MAX_HOLES:
        errors.append(f"孔数合计上限 {MAX_HOLES} 个")
    return errors


# ---------------------------------------------------------------------------
# 归一化视图
# ---------------------------------------------------------------------------
def hardware_ranges(board: dict[str, Any], face: str) -> list[tuple[float, float]]:
    """取某一面的凸出五金横向范围（已合并）。"""
    out: list[tuple[float, float]] = []
    for hw in board.get("hardware", []):
        if hw.get("face") != face:
            continue
        out.append((float(hw["lo_mm"]), float(hw["hi_mm"])))
    return merge_ranges(out)


def normalize_holes(board: dict[str, Any]) -> list[dict[str, Any]]:
    """孔统一为横向区间视图，并按面内孔号排序。"""
    out: list[dict[str, Any]] = []
    for h in board.get("holes", []):
        face = h.get("face")
        if face not in FACE_CN:
            continue
        x = float(h["x_mm"])
        dia = float(h["diameter_mm"])
        r = dia / 2.0
        drilled = bool(h.get("drilled"))
        out.append({
            "hole_id": h.get("id"),
            "face": face,
            "hole_no": int(h.get("seq", 0)),
            "label": h.get("label") or f"{FACE_CN.get(face, face)}孔{h.get('seq', '?')}",
            "x_mm": x,
            "y_mm": float(h["y_mm"]),
            "diameter_mm": dia,
            "lo_mm": x - r,
            "hi_mm": x + r,
            "drilled": drilled,
        })
    out.sort(key=lambda h: (h["face"] != "front", h["hole_no"], h["lo_mm"]))
    return out


# ---------------------------------------------------------------------------
# 垫条可行域
# ---------------------------------------------------------------------------
def _base_domain(width: float, batten: float, side: str) -> tuple[float, float]:
    """垫条左缘的基础可行域：左垫条 [0, W/2-b]，右垫条 [W/2, W-b]。"""
    mid = width / 2.0
    if side == "left":
        return 0.0, mid - batten
    return mid, width - batten


def allowed_edge_intervals(width: float, batten: float, side: str,
                           down_hardware: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """计算某根垫条左缘的全部可行闭区间。

    垫条 [e, e+b] 与五金 [a, c] 严格内部重叠的条件是 ``e < c 且 e+b > a``，
    即禁域为开区间 ``(a-b, c)``；从基础闭区间中逐段扣除即得可行闭区间。
    """
    lo0, hi0 = _base_domain(width, batten, side)
    if lo0 > hi0 + EPS:
        return []
    intervals: list[tuple[float, float]] = [(lo0, hi0)]
    for a, c in down_hardware:
        forbid_lo, forbid_hi = a - batten, c
        kept: list[tuple[float, float]] = []
        for iv_lo, iv_hi in intervals:
            # 与开区间 (forbid_lo, forbid_hi) 内部不相交则整段保留；
            # 端点恰好相接（iv_hi==forbid_lo 或 iv_lo==forbid_hi）属于贴边，合法
            if iv_hi <= forbid_lo + EPS or iv_lo >= forbid_hi - EPS:
                kept.append((iv_lo, iv_hi))
                continue
            # 左残段：贴边点 forbid_lo 合法，即便与 iv_lo 重合（退化单点 [p,p]）也要保留
            if forbid_lo >= iv_lo - EPS:
                kept.append((iv_lo, min(iv_hi, forbid_lo)))
            # 右残段：贴边点 forbid_hi 合法，即便与 iv_hi 重合（退化单点 [p,p]）也要保留
            if forbid_hi <= iv_hi + EPS:
                kept.append((max(iv_lo, forbid_hi), iv_hi))
        # 合并 / 丢弃真正为空（左缘>右缘）的段
        cleaned: list[tuple[float, float]] = []
        for q_lo, q_hi in kept:
            if q_lo > q_hi + EPS:
                continue
            if cleaned and q_lo <= cleaned[-1][1] + EPS:
                cleaned[-1] = (cleaned[-1][0], max(cleaned[-1][1], q_hi))
            else:
                cleaned.append((q_lo, q_hi))
        intervals = cleaned
        if not intervals:
            break
    return intervals


def _candidate_edges(width: float, batten: float, side: str,
                     down_hardware: list[tuple[float, float]],
                     up_holes: list[dict[str, Any]]) -> list[float]:
    """枚举可能改变可钻孔数的垫条左缘候选点，并过滤出可行点。

    可行域端点、五金禁域端点（贴边点）、孔口边界点（左垫条取 孔左缘-b、
    右垫条取 孔右缘）之外的位置不会改变任何孔的落入判定，故最优解必在候选点上。
    """
    intervals = allowed_edge_intervals(width, batten, side, down_hardware)
    if not intervals:
        return []
    base_lo, base_hi = _base_domain(width, batten, side)
    points: set[float] = {round(base_lo, 9), round(base_hi, 9)}
    for iv_lo, iv_hi in intervals:
        points.add(round(iv_lo, 9))
        points.add(round(iv_hi, 9))
    for a, c in down_hardware:
        points.add(round(a - batten, 9))
        points.add(round(c, 9))
    for h in up_holes:
        if side == "left":
            points.add(round(h["lo_mm"] - batten, 9))
        else:
            points.add(round(h["hi_mm"], 9))

    def feasible(e: float) -> bool:
        if not any(iv_lo - EPS <= e <= iv_hi + EPS for iv_lo, iv_hi in intervals):
            return False
        for a, c in down_hardware:
            if e < c - EPS and e + batten > a + EPS:
                return False
        return True

    out: list[float] = []
    for p in points:
        # 钳到基础域，避免浮点尾差把贴边点推出可行闭区间
        p = min(max(p, base_lo), base_hi)
        if feasible(p):
            out.append(round(p, 9))
    return sorted(set(out))


def _hole_in_gap(h: dict[str, Any], inner_left: float, inner_right: float) -> bool:
    """孔口整个落在两垫条内沿之间（相切允许），且该孔尚未实钻。"""
    if h["drilled"]:
        return False
    return h["lo_mm"] >= inner_left - EPS and h["hi_mm"] <= inner_right + EPS


def enumerate_placements(width: float, batten: float,
                         down_hardware: list[tuple[float, float]],
                         up_holes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """枚举某一趟（某面朝上）全部代表性可行摆放及其可钻孔号。"""
    lefts = _candidate_edges(width, batten, "left", down_hardware, up_holes)
    rights = _candidate_edges(width, batten, "right", down_hardware, up_holes)
    out: list[dict[str, Any]] = []
    for l in lefts:
        for r in rights:
            if l + batten > r + EPS:
                continue  # 内沿不得倒挂（半区约束下理论不会发生，防御一下）
            inner_left, inner_right = l + batten, r
            drillable = [h["hole_no"] for h in up_holes
                         if _hole_in_gap(h, inner_left, inner_right)]
            out.append({
                "left_edge_mm": rnd(l),
                "right_edge_mm": rnd(r),
                "inner_left_mm": rnd(inner_left),
                "inner_right_mm": rnd(inner_right),
                "drillable": drillable,
                "count": len(drillable),
            })
    return out


def _blocking_hardware(width: float, batten: float, side: str,
                       down_hardware: list[tuple[float, float]]) -> list[list[float]]:
    """列出使该侧垫条可行域为空（或被压缩）的五金段，用于诊断。"""
    lo0, hi0 = _base_domain(width, batten, side)
    blocked = []
    for a, c in down_hardware:
        # 禁域 (a-b, c) 与基础域有严格交集才会产生影响
        if a - batten < hi0 - EPS and c > lo0 + EPS:
            blocked.append([rnd(a), rnd(c)])
    return blocked


# ---------------------------------------------------------------------------
# 两套摆法
# ---------------------------------------------------------------------------
def _round_info(face: str, down_face: str, placement: dict[str, Any]) -> dict[str, Any]:
    return {
        "up_face": face,
        "down_face": down_face,
        "feasible": True,
        "left_edge_mm": placement["left_edge_mm"],
        "right_edge_mm": placement["right_edge_mm"],
        "inner_left_mm": placement["inner_left_mm"],
        "inner_right_mm": placement["inner_right_mm"],
        "drillable_holes": placement["drillable"],
        "drillable_count": placement["count"],
    }


def _infeasible_round(width: float, batten: float, face: str,
                      down_hw: list[tuple[float, float]]) -> dict[str, Any]:
    down_face = OPPOSITE[face]
    diag: list[str] = []
    for side, side_cn in (("left", "左垫条"), ("right", "右垫条")):
        if not allowed_edge_intervals(width, batten, side, down_hw):
            blocked = _blocking_hardware(width, batten, side, down_hw)
            ranges = "、".join(f"[{a:g}, {c:g}]" for a, c in blocked) or "整半区"
            diag.append(
                f"{face_cn(face)}朝上（{face_cn(down_face)}朝下）时{side_cn}无处可放："
                f"朝下面凸出五金 {ranges} mm 占满了该侧可行位置（垫条宽 {batten:g} mm）"
            )
    if not diag:
        diag.append(f"{face_cn(face)}朝上时不存在合法垫条摆放")
    return {
        "up_face": face,
        "down_face": down_face,
        "feasible": False,
        "left_edge_mm": None,
        "right_edge_mm": None,
        "inner_left_mm": None,
        "inner_right_mm": None,
        "drillable_holes": [],
        "drillable_count": 0,
        "diagnostics": diag,
    }


def _global_candidate_edges(width: float, batten: float, side: str,
                            all_hardware: list[tuple[float, float]],
                            all_holes: list[dict[str, Any]]) -> list[float]:
    """两面并集候选点：基础域端点 + 两面五金禁域端点 + 两面孔口边界点。

    方案一选“少挪条”时，两面可能共用某个**内部位置**（既非本面孔边界也非本面
    五金端点，而是另一面的边界点），故候选必须取两面并集，否则会漏掉更省挪条的解。
    """
    base_lo, base_hi = _base_domain(width, batten, side)
    points: set[float] = {round(base_lo, 9), round(base_hi, 9)}
    for a, c in all_hardware:
        points.add(round(a - batten, 9))
        points.add(round(c, 9))
    for h in all_holes:
        if side == "left":
            points.add(round(h["lo_mm"] - batten, 9))
        else:
            points.add(round(h["hi_mm"], 9))
    return sorted(round(min(max(p, base_lo), base_hi), 9) for p in points)


def _edge_feasible(width: float, batten: float, side: str, e: float,
                   down_hardware: list[tuple[float, float]]) -> bool:
    intervals = allowed_edge_intervals(width, batten, side, down_hardware)
    if not any(iv_lo - EPS <= e <= iv_hi + EPS for iv_lo, iv_hi in intervals):
        return False
    for a, c in down_hardware:
        if e < c - EPS and e + batten > a + EPS:
            return False
    return True


def build_scheme_max_each(width: float, batten: float,
                          hw: dict[str, list[tuple[float, float]]],
                          holes: list[dict[str, Any]]) -> dict[str, Any]:
    """方案一：两面各取最多，同数时翻面少挪垫条。"""
    # 候选点必须取自两面“原始”五金端点：跨面重叠的段若先合并，会丢掉只对其中一趟
    # 有效的内部贴边点。可行性仍按各趟“朝下面”的原始五金独立判定。
    raw_hardware = list(hw["front"]) + list(hw["back"])
    rounds: dict[str, dict[str, Any]] = {}
    per_face_best: dict[str, list[dict[str, Any]]] = {}

    for face in FACES:
        down_face = OPPOSITE[face]
        down_hw = hw[down_face]
        up_holes = [h for h in holes if h["face"] == face]

        left_pool = _global_candidate_edges(width, batten, "left", raw_hardware, holes)
        right_pool = _global_candidate_edges(width, batten, "right", raw_hardware, holes)
        lefts = [e for e in left_pool
                 if _edge_feasible(width, batten, "left", e, down_hw)]
        rights = [e for e in right_pool
                  if _edge_feasible(width, batten, "right", e, down_hw)]
        if not lefts or not rights:
            rounds[face] = _infeasible_round(width, batten, face, down_hw)
            continue

        placements: list[dict[str, Any]] = []
        for l in lefts:
            for r in rights:
                if l + batten > r + EPS:
                    continue
                inner_left, inner_right = l + batten, r
                drillable = [h["hole_no"] for h in up_holes
                             if _hole_in_gap(h, inner_left, inner_right)]
                placements.append({
                    "left_edge_mm": rnd(l),
                    "right_edge_mm": rnd(r),
                    "inner_left_mm": rnd(inner_left),
                    "inner_right_mm": rnd(inner_right),
                    "drillable": drillable,
                    "count": len(drillable),
                })
        best_count = max(p["count"] for p in placements)
        per_face_best[face] = [p for p in placements if p["count"] == best_count]
        rounds[face] = _round_info(face, down_face, per_face_best[face][0])

    if len(per_face_best) < 2:
        return {
            "code": "max_each",
            "name": "方案一 · 两面各钻最多（同数少挪垫条）",
            "feasible": False,
            "rounds": rounds,
            "moves": None,
            "moved_battens": [],
            "total_drillable": sum(r["drillable_count"] for r in rounds.values()),
            "diagnostics": [d for r in rounds.values() for d in r.get("diagnostics", [])],
        }

    # 两面最大值已各自锁定；在全部最优摆放的组合里选挪条最少、再按字典序确定
    best_combo = None
    best_key = None
    for pf in per_face_best["front"]:
        for pb in per_face_best["back"]:
            move_left = abs(pf["left_edge_mm"] - pb["left_edge_mm"]) > EPS
            move_right = abs(pf["right_edge_mm"] - pb["right_edge_mm"]) > EPS
            moves = int(move_left) + int(move_right)
            key = (
                moves,
                rnd(abs(pf["left_edge_mm"] - pb["left_edge_mm"])),
                rnd(abs(pf["right_edge_mm"] - pb["right_edge_mm"])),
                pf["left_edge_mm"], pf["right_edge_mm"],
                pb["left_edge_mm"], pb["right_edge_mm"],
            )
            if best_key is None or key < best_key:
                best_key = key
                best_combo = (pf, pb, moves, move_left, move_right)

    pf, pb, moves, move_left, move_right = best_combo  # type: ignore[misc]
    rounds["front"] = _round_info("front", "back", pf)
    rounds["back"] = _round_info("back", "front", pb)
    moved = []
    if move_left:
        moved.append("左垫条")
    if move_right:
        moved.append("右垫条")
    total = pf["count"] + pb["count"]
    return {
        "code": "max_each",
        "name": "方案一 · 两面各钻最多（同数少挪垫条）",
        "feasible": True,
        "rounds": rounds,
        "moves": moves,
        "moved_battens": moved,
        "total_drillable": total,
        "diagnostics": [],
    }


def build_scheme_fixed(width: float, batten: float,
                       hw: dict[str, list[tuple[float, float]]],
                       holes: list[dict[str, Any]]) -> dict[str, Any]:
    """方案二：翻面两根都不挪，同一组摆放躲开两面五金，合计钻孔最多。"""
    common_hw = merge_ranges(hw["front"] + hw["back"])
    # 候选点需要同时覆盖两面孔的边界
    placements = enumerate_placements(width, batten, common_hw, holes)
    if not placements:
        diag: list[str] = []
        for side, side_cn in (("left", "左垫条"), ("right", "右垫条")):
            if not allowed_edge_intervals(width, batten, side, common_hw):
                diag.append(
                    f"翻面不挪要求{side_cn}同时躲开两面五金，但两面五金合并后该侧已无可行位置"
                    f"（垫条宽 {batten:g} mm）"
                )
        if not diag:
            diag.append("不存在能同时躲开两面五金的公共摆放")
        return {
            "code": "fixed",
            "name": "方案二 · 翻面两根都不挪（合计最多）",
            "feasible": False,
            "left_edge_mm": None,
            "right_edge_mm": None,
            "inner_left_mm": None,
            "inner_right_mm": None,
            "faces": {},
            "moves": None,
            "moved_battens": [],
            "total_drillable": 0,
            "diagnostics": diag,
        }

    best_combo = None
    best_key = None
    faces_out: dict[str, dict[str, Any]] = {}
    for p in placements:
        inner_left, inner_right = p["inner_left_mm"], p["inner_right_mm"]
        per_face: dict[str, list[int]] = {}
        total = 0
        for face in FACES:
            nos = [h["hole_no"] for h in holes
                   if h["face"] == face and _hole_in_gap(h, inner_left, inner_right)]
            per_face[face] = nos
            total += len(nos)
        key = (-total, p["left_edge_mm"], p["right_edge_mm"])
        if best_key is None or key < best_key:
            best_key = key
            best_combo = (p, per_face, total)

    p, per_face, total = best_combo  # type: ignore[misc]
    for face in FACES:
        faces_out[face] = {
            "up_face": face,
            "down_face": OPPOSITE[face],
            "drillable_holes": per_face[face],
            "drillable_count": len(per_face[face]),
        }
    return {
        "code": "fixed",
        "name": "方案二 · 翻面两根都不挪（合计最多）",
        "feasible": True,
        "left_edge_mm": p["left_edge_mm"],
        "right_edge_mm": p["right_edge_mm"],
        "inner_left_mm": p["inner_left_mm"],
        "inner_right_mm": p["inner_right_mm"],
        "faces": faces_out,
        "moves": 0,
        "moved_battens": [],
        "total_drillable": total,
        "diagnostics": [],
    }


def plan_workbench(board: dict[str, Any]) -> dict[str, Any]:
    """完整规划：校验 → 归一化 → 两套摆法，返回可持久化结果。"""
    errors = validate_workbench_payload(board)
    if errors:
        raise ValidationError(errors)

    width = float(board["width_mm"])
    batten = float(board["batten_width_mm"])
    hw = {face: hardware_ranges(board, face) for face in FACES}
    holes = normalize_holes(board)

    scheme_max = build_scheme_max_each(width, batten, hw, holes)
    scheme_fixed = build_scheme_fixed(width, batten, hw, holes)

    messages = []
    if scheme_max["feasible"]:
        rf, rb = scheme_max["rounds"]["front"], scheme_max["rounds"]["back"]
        rf_l = format(rf["left_edge_mm"], "g")
        rf_r = format(rf["right_edge_mm"], "g")
        rb_l = format(rb["left_edge_mm"], "g")
        rb_r = format(rb["right_edge_mm"], "g")
        messages.append(
            f"方案一：正面朝上可钻 {rf['drillable_count']} 孔（垫条左缘 "
            f"{rf_l}/{rf_r} mm），背面朝上可钻 "
            f"{rb['drillable_count']} 孔（{rb_l}/{rb_r} mm），"
            f"翻面挪 {scheme_max['moves']} 根。"
        )
    else:
        messages.append("方案一摆不成：" + "；".join(scheme_max["diagnostics"]))
    if scheme_fixed["feasible"]:
        sf_l = format(scheme_fixed["left_edge_mm"], "g")
        sf_r = format(scheme_fixed["right_edge_mm"], "g")
        messages.append(
            f"方案二：垫条固定在左缘 {sf_l}/{sf_r} mm，翻面不挪，"
            f"两面合计可钻 {scheme_fixed['total_drillable']} 孔。"
        )
    else:
        messages.append("方案二摆不成：" + "；".join(scheme_fixed["diagnostics"]))

    return {
        "feasible": scheme_max["feasible"] or scheme_fixed["feasible"],
        "message": " ".join(messages),
        "width_mm": width,
        "height_mm": float(board["height_mm"]),
        "batten_width_mm": batten,
        "mid_mm": rnd(width / 2.0),
        "hardware": {face: [[rnd(a), rnd(c)] for a, c in hw[face]] for face in FACES},
        "holes": [{
            "hole_id": h["hole_id"], "face": h["face"], "hole_no": h["hole_no"],
            "label": h["label"], "x_mm": rnd(h["x_mm"]), "y_mm": rnd(h["y_mm"]),
            "diameter_mm": rnd(h["diameter_mm"]),
            "lo_mm": rnd(h["lo_mm"]), "hi_mm": rnd(h["hi_mm"]),
            "drilled": h["drilled"],
        } for h in holes],
        "scheme_max_each": scheme_max,
        "scheme_fixed": scheme_fixed,
        "diagnostics": scheme_max["diagnostics"] + scheme_fixed["diagnostics"],
    }
