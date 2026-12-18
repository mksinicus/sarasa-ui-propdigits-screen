#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把参考字体（默认 MiSansVF）的可变字体轴数据套到刚打完度量补丁的字体上。

做三件事（都可被配置关掉）：
  1. 复制参考字体的 fvar `wght` 轴范围 / 默认值 / 命名实例（含轴名与实例名的 name 记录）；
  2. 复制参考字体的 STAT 表（轴与 AxisValue 都换成参考字体的一套）；
  3. 可选删除本体的 `avar` 表（参考字体没有 avar 时）。

轮廓、gvar/HVAR、cmap 等一律不动。因此默认实例（fvar defaultValue）在 normalized
坐标里仍是 0，渲染出来还是原来的 Regular；只是轴上的数值刻度换成了参考字体的刻度。
"""
import argparse
import copy
import os
import sys

import fontconfig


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

    if opts.get("copy_wght_axis", True):
        log("  轴数据: wght %s/%s/%s -> %s/%s/%s" % (
            tgt_wght.minValue, tgt_wght.defaultValue, tgt_wght.maxValue,
            ref_wght.minValue, ref_wght.defaultValue, ref_wght.maxValue))
        tgt_wght.minValue = ref_wght.minValue
        tgt_wght.defaultValue = ref_wght.defaultValue
        tgt_wght.maxValue = ref_wght.maxValue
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

    if opts.get("drop_avar", False) and "avar" in tgt:
        del tgt["avar"]
        log("  avar: 已删除（参考字体无 avar）")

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
    path = fontconfig.resolve_path(ref, cfg)
    apply_profile(args.font, path, var)
    return 0


if __name__ == "__main__":
    sys.exit(main())
