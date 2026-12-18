#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把参考字体（默认 MiSansVF）的可变字体轴数据套到刚打完度量补丁的字体上。

做三件事（都可被配置关掉）：
  1. 复制参考字体的 fvar `wght` 轴范围 / 默认值 / 命名实例（含轴名与实例名的 name 记录）；
  2. 复制参考字体的 STAT 表（轴与 AxisValue 都换成参考字体的一套）；
  3. avar：`drop` 删除 / `keep` 保留原表 / `remap` 按 axis_anchors 重新计算
     （把产物轴的数值分段映射到原字体的设计值，并复合原 avar 的映射）。

轮廓、gvar/HVAR、cmap 等一律不动。
"""
import argparse
import copy
import os
import sys

import fontconfig


def _lin(points, x):
    """points: [(x, y), ...] 已按 x 升序；线性插值，范围外钳到端点。"""
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return y1
            t = (x - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)
    return points[-1][1]


def _norm_design(v, axis):
    lo, de, hi = axis
    if v < de:
        return (v - de) / (de - lo) if de != lo else 0.0
    return (v - de) / (hi - de) if hi != de else 0.0


def _remap_avar(old_axis, old_avar, new_axis, anchors):
    """new design value -> old design value（分段线性 anchors），再复全 old_avar。"""
    a_pts = sorted((float(v), float(u)) for v, u in anchors)
    # 反推：给旧设计值 u，求新轴设计值 v
    def v_of_u(u):
        for (v0, u0), (v1, u1) in zip(a_pts, a_pts[1:]):
            if min(u0, u1) <= u <= max(u0, u1):
                if u1 == u0:
                    return v0
                return v0 + (u - u0) / (u1 - u0) * (v1 - v0)
        if u <= a_pts[0][1]:
            return a_pts[0][0]
        return a_pts[-1][0]

    old_seg = sorted((float(k), float(v)) for k, v in old_avar.items())
    candidates = {float(v) for v, _ in a_pts}
    # 旧轴上的端点/默认值 + 旧 avar 的每个断点对应的旧设计值
    old_design = [old_axis[0], old_axis[1], old_axis[2]]
    for s, _ in old_seg:
        old_design.append(old_axis[1] + s * ((old_axis[1] - old_axis[0]) if s < 0 else (old_axis[2] - old_axis[1])))
    for u in old_design:
        candidates.add(v_of_u(u))

    pts = {}
    for v in sorted(candidates):
        r = _norm_design(v, new_axis)
        u = _lin(a_pts, v)
        n_old = _norm_design(u, old_axis)
        g = _lin(old_seg, n_old)
        pts[round(r, 7)] = round(g, 7)
    # 确保 -1/0/1 存在
    for r in (-1.0, 0.0, 1.0):
        if r not in pts:
            v = new_axis[0] if r < 0 else (new_axis[2] if r > 0 else new_axis[1])
            u = _lin(a_pts, v)
            pts[r] = round(_lin(old_seg, _norm_design(u, old_axis)), 7)
    return dict(sorted(pts.items()))


def _copy_axis_names(ref, tgt, ids):
    for rec in ref["name"].names:
        if rec.nameID in ids and rec.platformID == 3:
            tgt["name"].setName(rec.toUnicode(), rec.nameID, rec.platformID,
                                rec.platEncID, rec.langID)


def apply_profile(target_path, ref_path, opts=None, log=print):
    from fontTools.ttLib import TTFont
    opts = opts or {}
    ref = TTFont(ref_path, lazy=False, recalcTimestamp=False)
    tgt = TTFont(target_path, lazy=False, recalcTimestamp=False)
    if "fvar" not in ref or "fvar" not in tgt:
        raise ValueError("参考字体或目标字体缺少 fvar 表")

    ref_wght = next((a for a in ref["fvar"].axes if a.axisTag == "wght"), None)
    tgt_wght = next((a for a in tgt["fvar"].axes if a.axisTag == "wght"), None)
    if ref_wght is None or tgt_wght is None:
        raise ValueError("缺少 wght 轴")

    # 先复制参考字体里 fvar/STAT 用到的 name 记录（ID 265..276 这类，参考字体用 ID>=256）
    used_ids = {ref_wght.axisNameID}
    for inst in ref["fvar"].instances:
        used_ids.add(inst.subfamilyNameID)
        if inst.postscriptNameID not in (None, 0xFFFF):
            used_ids.add(inst.postscriptNameID)
    if "STAT" in ref and opts.get("copy_stat", True):
        st = ref["STAT"].table
        used_ids.add(st.ElidedFallbackNameID)
        for a in st.DesignAxisRecord.Axis:
            used_ids.add(a.AxisNameID)
        for v in st.AxisValueArray.AxisValue:
            used_ids.add(v.ValueNameID)
    # 目标字体已有的 name ID 不覆盖（样式名 ID 2/17 等必须保留正/斜体语义）
    existing = {r.nameID for r in tgt["name"].names if r.platformID == 3}
    _copy_axis_names(ref, tgt, {i for i in used_ids if i not in existing})

    old_axis = (tgt_wght.minValue, tgt_wght.defaultValue, tgt_wght.maxValue)
    old_avar = None
    if "avar" in tgt and "wght" in tgt["avar"].segments:
        old_avar = dict(tgt["avar"].segments["wght"])

    if opts.get("copy_wght_axis", True):
        axis_vals = opts.get("wght_axis")
        if axis_vals:
            new_min, new_def, new_max = (float(x) for x in axis_vals)
        else:
            new_min, new_def, new_max = (ref_wght.minValue, ref_wght.defaultValue, ref_wght.maxValue)
        log("  轴数据: wght %s/%s/%s -> %s/%s/%s" % (
            tgt_wght.minValue, tgt_wght.defaultValue, tgt_wght.maxValue,
            new_min, new_def, new_max))
        tgt_wght.minValue = new_min
        tgt_wght.defaultValue = new_def
        tgt_wght.maxValue = new_max
        tgt_wght.axisNameID = ref_wght.axisNameID

    if opts.get("copy_instances", True):
        tgt["fvar"].instances = copy.deepcopy(ref["fvar"].instances)
        log("  命名实例: %d 个（来自参考字体）" % len(ref["fvar"].instances))

    if opts.get("copy_stat", True) and "STAT" in ref:
        try:
            tgt["STAT"].table = copy.deepcopy(ref["STAT"].table)
            log("  STAT: 已替换为参考字体版本")
        except Exception as e:  # pragma: no cover
            raise ValueError("复制 STAT 失败: %s" % e)

    avar_mode = opts.get("avar", "drop")
    if avar_mode == "drop" and "avar" in tgt:
        del tgt["avar"]
        log("  avar: 已删除")
    elif avar_mode == "remap":
        if old_avar is None:
            raise ValueError("目标字体没有 avar 表，无法 remap")
        anchors = opts.get("axis_anchors")
        if not anchors:
            raise ValueError("[variation].axis_anchors 缺失")
        new_axis = (tgt_wght.minValue, tgt_wght.defaultValue, tgt_wght.maxValue)
        new_seg = _remap_avar(old_axis, old_avar,
                              new_axis, anchors)
        tgt["avar"].segments["wght"] = new_seg
        log("  avar remap: %s" % new_seg)
    elif avar_mode == "keep":
        log("  avar: 保留原表")
    elif "avar" in tgt and opts.get("drop_avar", False):
        del tgt["avar"]
        log("  avar: 已删除")

    tgt.save(target_path)
    ref.close()
    tgt.close()
    log("  已写回 %s" % target_path)
    return True


def main():
    ap = argparse.ArgumentParser(description="套用参考字体的可变字体轴数据")
    ap.add_argument("font", help="已打完度量补丁的 TTF")
    ap.add_argument("--config", default=None, help="配置文档（默认仓库根 config.toml）")
    args = ap.parse_args()
    cfg = fontconfig.load(args.config)
    var = cfg.get("variation", {})
    if not var.get("enabled", False):
        print("配置 [variation] 未启用，跳过")
        return 0
    ref = var.get("reference_font") or cfg.get("metrics", {}).get("reference_font")
    if var.get("bake_axis", False):
        import bake_weight_axis
        bake_weight_axis.bake(args.font, cfg, var, log=print)
    path = fontconfig.resolve_path(ref, cfg)
    apply_profile(args.font, path, var)
    return 0


if __name__ == "__main__":
    sys.exit(main())
