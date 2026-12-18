#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 wght 轴映射烘焙进 gvar/HVAR：不依赖 avar 也能得到正确字重。

原版 Sarasa 的 gvar 是按旧轴 200/400/900 + 自带 avar 设计的插值坐标；
很多渲染端（包括澎湃OS/Pillow 实测）不应用 avar。本脚本按配置的 axis_anchors
在原版上采样关键刻度，生成静态母版，用 varLib 重建一个新的可变字体：
  - fvar wght 范围/默认值来自配置的参考字体或 wght_axis
  - gvar/HVAR/MVAR 直接在新的线性归一化坐标上插值
  - 不写 avar

必须在 apply_variation_profile 应用实例/STAT 之前运行（目标字体仍为原版轴+avar）。
"""
import copy
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor

import fontconfig


def _lin(points, x):
    points = sorted(points)
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return y1
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0)
    return points[-1][1]


def _inv_lin(points, y):
    pts = sorted(points, key=lambda p: p[1])
    if y <= pts[0][1]:
        return pts[0][0]
    if y >= pts[-1][1]:
        return pts[-1][0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if y0 <= y <= y1:
            if y1 == y0:
                return x1
            return x0 + (y - y0) / (y1 - y0) * (x1 - x0)
    return pts[-1][0]


def _norm(v, axis):
    lo, de, hi = axis
    if v < de:
        return (v - de) / (de - lo) if de != lo else 0.0
    return (v - de) / (hi - de) if hi != de else 0.0


def _denorm(n, axis):
    lo, de, hi = axis
    if n < 0:
        return de + n * (de - lo)
    return de + n * (hi - de)


def _make_master(job):
    target_path, u, out_path = job
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont
    f = TTFont(target_path)
    inst = instantiateVariableFont(f, {"wght": float(u)}, inplace=False)
    inst.save(out_path)
    f.close()
    return u, os.path.getsize(out_path)


def _new_axis(cfg, var):
    if var.get("wght_axis"):
        vals = [float(x) for x in var["wght_axis"]]
        return vals[0], vals[1], vals[2]
    ref = var.get("reference_font") or cfg.get("metrics", {}).get("reference_font")
    path = fontconfig.resolve_path(ref, cfg)
    from fontTools.ttLib import TTFont
    f = TTFont(path, lazy=True)
    try:
        ax = next(a for a in f["fvar"].axes if a.axisTag == "wght")
        return float(ax.minValue), float(ax.defaultValue), float(ax.maxValue)
    finally:
        f.close()


def build_plan(target_path, cfg, var, log=print):
    """返回 [(new_design_v, old_design_u), ...] 按 v 升序。"""
    from fontTools.ttLib import TTFont
    anchors = [(float(v), float(u)) for v, u in var.get("axis_anchors", [])]
    if not anchors:
        raise ValueError("bake_axis 需要 [variation].axis_anchors")
    new_axis = _new_axis(cfg, var)
    tgt = TTFont(target_path, lazy=False)
    try:
        tgt_wght = next(a for a in tgt["fvar"].axes if a.axisTag == "wght")
        old_axis = (float(tgt_wght.minValue), float(tgt_wght.defaultValue),
                    float(tgt_wght.maxValue))
        old_avar = {}
        if "avar" in tgt and "wght" in tgt["avar"].segments:
            old_avar = dict(tgt["avar"].segments["wght"])
        g_breaks = set()
        if "gvar" in tgt:
            for vs in tgt["gvar"].variations.values():
                for tv in vs:
                    if not tv.axes:
                        continue
                    for tag, vals in tv.axes.items():
                        if tag != "wght":
                            continue
                        if isinstance(vals, (tuple, list)):
                            for x in vals:
                                g_breaks.add(float(x))
                        else:
                            g_breaks.add(float(vals))
    finally:
        tgt.close()

    old_seg = sorted((float(k), float(v)) for k, v in old_avar.items())

    def old_to_new(u):
        return _inv_lin(anchors, u)

    vs = {float(v) for v, _ in anchors}
    vs.add(new_axis[0])
    vs.add(new_axis[1])
    vs.add(new_axis[2])
    for n in old_seg:
        u = _denorm(float(n[0]), old_axis)
        vs.add(old_to_new(u))
    if old_seg:
        for g in g_breaks:
            n = _inv_lin(old_seg, g)
            u = _denorm(n, old_axis)
            vs.add(old_to_new(u))

    out = []
    preferred = {float(v) for v, _ in anchors} | {float(x) for x in new_axis}
    vs_sorted = []
    for v in sorted(vs):
        if v < new_axis[0] - 1e-6 or v > new_axis[2] + 1e-6:
            continue
        v = min(max(v, new_axis[0]), new_axis[2])
        if vs_sorted and abs(v - vs_sorted[-1]) < 0.2:
            # 取更“整”的那个；锚点/端点优先
            if v in preferred and vs_sorted[-1] not in preferred:
                vs_sorted[-1] = v
            continue
        vs_sorted.append(v)
    for v in vs_sorted:
        u = _lin(anchors, v)
        u = min(max(u, old_axis[0]), old_axis[2])
        out.append((round(v, 6), round(u, 6)))
    # 去重
    dedup = {}
    for v, u in out:
        dedup[v] = u
    out = sorted(dedup.items())
    log("  bake 采样点（新刻度 -> 原刻度）：%s" % out)
    return out, new_axis


def bake(target_path, cfg, var, log=print):
    from fontTools.designspaceLib import DesignSpaceDocument, AxisDescriptor, SourceDescriptor
    from fontTools import varLib
    from fontTools.ttLib import TTFont

    plan, new_axis = build_plan(target_path, cfg, var, log=log)
    # 保留非变体表，避免 varLib 重建带来的布局/元数据变化
    keep_tags = ("name", "head", "OS/2", "hhea", "GDEF", "GPOS", "GSUB", "prep", "gasp")
    _orig = TTFont(target_path, lazy=True)
    saved = {t: copy.deepcopy(_orig[t]) for t in keep_tags if t in _orig}
    _orig.close()
    old_us = sorted({u for _, u in plan})
    tmp = tempfile.mkdtemp(prefix="sarasa_bake_")
    master_paths = {}
    jobs = [(target_path, u, os.path.join(tmp, "m_%s.ttf" % u)) for u in old_us]
    workers = min(len(jobs), max(1, min(8, os.cpu_count() or 1)))
    log("  bake 母版：%d 个（旧刻度 %s），并行 %d" % (len(jobs), old_us, workers))
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for u, size in ex.map(_make_master, jobs):
            master_paths[u] = os.path.join(tmp, "m_%s.ttf" % u)
            log("    母版 wght=%s (%.1f MB)" % (u, size / 1048576.0))

    doc = DesignSpaceDocument()
    ax = AxisDescriptor()
    ax.tag = "wght"
    ax.name = "Weight"
    ax.minimum = new_axis[0]
    ax.default = new_axis[1]
    ax.maximum = new_axis[2]
    doc.addAxis(ax)

    tgt = TTFont(target_path, lazy=True)
    family = tgt["name"].getDebugName(1) or "Sarasa Ui VF PD SC"
    tgt.close()
    for v, u in plan:
        s = SourceDescriptor()
        s.name = "master_%s" % v
        s.familyName = family
        s.styleName = "wght%s" % v
        s.location = {"Weight": v}
        s.filename = master_paths[u]
        doc.addSource(s)

    ds_path = os.path.join(tmp, "bake.designspace")
    doc.write(ds_path)
    log("  varLib 重建中（可能较久）...")
    res = varLib.build(ds_path)
    vf = res[0] if isinstance(res, tuple) else res
    for tag, tbl in saved.items():
        vf[tag] = copy.deepcopy(tbl)
    out_tmp = target_path + ".bake.tmp"
    vf.recalcTimestamp = False
    vf.recalcBBoxes = False
    vf.save(out_tmp)
    vf.close()
    os.replace(out_tmp, target_path)
    # 清理临时
    for p in master_paths.values():
        try:
            os.remove(p)
        except OSError:
            pass
    for extra in (ds_path,):
        try:
            os.remove(extra)
        except OSError:
            pass
    try:
        os.rmdir(tmp)
    except OSError:
        pass
    log("  bake 完成：fvar wght %s/%s/%s，无 avar" % new_axis)
    return True


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="按 axis_anchors 重建 gvar/HVAR（烘焙字重轴）")
    ap.add_argument("font", help="已打完度量补丁、仍带原版轴+aar 的 TTF")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    cfg = fontconfig.load(args.config)
    var = cfg.get("variation", {})
    bake(args.font, cfg, var)
