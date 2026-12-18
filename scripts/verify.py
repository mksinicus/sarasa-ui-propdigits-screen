#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 patch_metrics.py 的产物：结构完整、校验和正确、VF 数据未动、行高已对齐。

纯标准库即可做前两项；检测到 fonttools 时追加 VF 实例化轮廓比对，
检测到 Pillow 时输出 out/preview.png 行盒对比图。

用法：
    python scripts/verify.py ORIG_DIR OUT_DIR [--report out/metrics-report.md] [--png out/preview.png]
"""
import argparse
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_metrics as pm
import fontconfig

ROBOTO = {"upem": 2048, "asc": 1900, "desc": -500, "gap": 0}


def load(path):
    with open(path, "rb") as f:
        return f.read()


def table_bytes(data):
    _, _, tables = pm.read_directory(data)
    return tables


def diff_tables(orig, patched, name, allow_name=False, ignore_tables=frozenset()):
    """返回 (ok, 报告行列表)。只允许 hhea / OS-2 / head（以及改名时的 name）有差异。"""
    t0 = {k: v for k, v in table_bytes(orig).items() if k not in ignore_tables}
    t1 = {k: v for k, v in table_bytes(patched).items() if k not in ignore_tables}
    lines = []
    ok = True
    if set(t0) != set(t1):
        return False, ["  ! 表集合不同: %s vs %s" % (sorted(t0), sorted(t1))]
    # 允许变化的字节区间：head 的 checkSumAdjustment(8,12) 与 yMin/yMax(38,44)
    allowed = {"hhea": ((4, 10),), "OS/2": ((68, 78),),
               "head": ((8, 12), (38, 44))}
    for tag in sorted(t0):
        a = orig[t0[tag]["offset"]:t0[tag]["offset"] + t0[tag]["length"]]
        b = patched[t1[tag]["offset"]:t1[tag]["offset"] + t1[tag]["length"]]
        if tag == "name" and allow_name:
            lines.append("  ok name 表已按改名规则重建（%d 字节 -> %d 字节）" % (len(a), len(b)))
            continue
        if len(a) != len(b):
            ok = False
            lines.append("  ! %s 长度变化 %d -> %d" % (tag, len(a), len(b)))
            continue
        if a == b:
            continue
        if tag not in allowed:
            ok = False
            lines.append("  ! %s 不应变化却变了" % tag)
            continue
        ranges = allowed[tag]
        bad = [i for i in range(len(a))
               if a[i] != b[i] and not any(lo <= i < hi for lo, hi in ranges)]
        if bad:
            ok = False
            lines.append("  ! %s 在 %s 之外还有 %d 字节变化，首个 %d"
                         % (tag, list(ranges), len(bad), bad[0]))
        else:
            lines.append("  ok %s 仅 %d 个度量字节变化" % (tag, sum(1 for i in range(len(a)) if a[i] != b[i])))
    return ok, lines


def check_checksums(data):
    _, _, tables = pm.read_directory(data)
    bad = []
    for tag, t in tables.items():
        blob = bytearray(data[t["offset"]:t["offset"] + t["length"]])
        if tag == "head":
            blob[8:12] = b"\0\0\0\0"
        if pm.checksum(bytes(blob)) != t["checksum"]:
            bad.append(tag)
    total = pm.checksum(data)
    if total != pm.HEAD_MAGIC:
        bad.append("(整体 checkSumAdjustment 0x%08X)" % total)
    return bad


def metrics_summary(data):
    _, _, tables = pm.read_directory(data)
    m = pm.read_metrics(data, tables)
    upem = pm.upem_of(data, tables)
    asc, desc, gap = m["hhea"]
    lh = (asc - desc + gap) / upem
    return m, upem, lh


def head_box(data):
    """head 表的 yMin/yMax —— Skia 的 Paint.FontMetrics.top/bottom 就取自这里。"""
    _, _, tables = pm.read_directory(data)
    upem = pm.upem_of(data, tables)
    ho = tables["head"]["offset"]
    ymin = int.from_bytes(data[ho + 38:ho + 40], "big", signed=True)
    ymax = int.from_bytes(data[ho + 42:ho + 44], "big", signed=True)
    return dict(ymin=ymin, ymax=ymax, upem=upem,
                top=ymax / upem, bottom=-ymin / upem, height=(ymax - ymin) / upem)


def reference_rows(cfg=None):
    """Roboto / 文楷 / MiSans 等参照行，用于解释"同一段文字为何在原件上显得偏高偏挤"。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rows = []
    specs = None
    if cfg:
        specs = cfg.get("verify", {}).get("reference_fonts")
    if not specs:
        specs = [
            {"label": "Roboto（Google Fonts 可变字体）", "path": "assets/Roboto.ttf"},
            {"label": "LXGW WenKai Screen（已修好的参照）", "path": "assets/LXGWWenKaiGBScreen.ttf"},
        ]
    for spec in specs:
        label = spec.get("label")
        p = fontconfig.resolve_path(spec.get("path"), cfg) if cfg else os.path.join(root, spec.get("path"))
        if not p or not os.path.exists(p):
            continue
        with open(p, "rb") as f:
            data = f.read()
        _, _, lh = metrics_summary(data)
        rows.append((label, lh, head_box(data)))
    return rows


def fm_check(ob, pb, min_em=1.0, max_em=1.6):
    """head 盒高必须明显变小、且只收紧不放宽；否则 includeFontPadding 只会更糟。"""
    a, b = head_box(ob), head_box(pb)
    lines = ["  head 盒 %.4f em (%.4f/-%.4f) -> %.4f em (%.4f/-%.4f)"
             % (a["height"], a["top"], a["bottom"], b["height"], b["top"], b["bottom"])]
    ok = True
    if b["ymax"] > a["ymax"] or b["ymin"] < a["ymin"]:
        ok = False
        lines.append("  ! head 盒放宽了（应当只收紧）")
    if not min_em <= b["height"] <= max_em:
        ok = False
        lines.append("  ! head 盒高 %.4f em 不在合理区间 [%.2f, %.2f]" % (b["height"], min_em, max_em))
    if ok:
        lines.append("  ok head 盒收紧到 %.4f em（Paint.FontMetrics 不再虚高）" % b["height"])
    return ok, lines, a, b


def fonttools_checks(orig_path, patched_path, sample, variation_changed=False):
    try:
        from fontTools.ttLib import TTFont
        from fontTools.varLib.instancer import instantiateVariableFont
        from fontTools.pens.recordingPen import RecordingPen
    except ImportError:
        return None, ["  (未安装 fonttools，跳过 VF 实例化比对)"]

    lines = []
    ok = True
    fo = TTFont(orig_path, lazy=True)
    fp = TTFont(patched_path, lazy=True)
    if fo["maxp"].numGlyphs != fp["maxp"].numGlyphs:
        ok = False
        lines.append("  ! numGlyphs 不一致")
    lines.append("  ok numGlyphs = %d" % fo["maxp"].numGlyphs)
    go = sorted(fo.getGlyphOrder())
    gp = sorted(fp.getGlyphOrder())
    if go != gp:
        ok = False
        lines.append("  ! glyph order 不一致")
    for tag in ("fvar", "MVAR", "gvar", "HVAR", "cmap", "name", "STAT", "GSUB", "GPOS"):
        if variation_changed and tag in ("fvar", "STAT"):
            continue
        if (tag in fo) != (tag in fp):
            ok = False
            lines.append("  ! 表 %s 存在性不同" % tag)
    axes_o = [(a.axisTag, a.minValue, a.defaultValue, a.maxValue) for a in fo["fvar"].axes]
    axes_p = [(a.axisTag, a.minValue, a.defaultValue, a.maxValue) for a in fp["fvar"].axes]
    if variation_changed:
        lines.append("  ok fvar 轴已按配置替换为参考字体数据 %s" % (axes_p,))
    elif axes_o != axes_p:
        ok = False
        lines.append("  ! fvar 轴不同")
    else:
        lines.append("  ok fvar 轴 %s" % (axes_o,))
    if fo["hmtx"].metrics != fp["hmtx"].metrics:
        ok = False
        lines.append("  ! hmtx 宽度不一致")
    else:
        lines.append("  ok hmtx 全部 %d 个字形宽度一致" % len(fo["hmtx"].metrics))
    if fo.getGlyphOrder() != fp.getGlyphOrder():
        ok = False
        lines.append("  ! 字形名顺序不一致")
    fo.close()
    fp.close()

    io_ = TTFont(orig_path, lazy=False)
    ip_ = TTFont(patched_path, lazy=False)
    if variation_changed:
        w_o = next(a for a in io_["fvar"].axes if a.axisTag == "wght").defaultValue
        w_p = next(a for a in ip_["fvar"].axes if a.axisTag == "wght").defaultValue
        instantiateVariableFont(io_, {"wght": w_o}, inplace=True, optimize=False)
        instantiateVariableFont(ip_, {"wght": w_p}, inplace=True, optimize=False)
    else:
        instantiateVariableFont(io_, {"wght": 700}, inplace=True, optimize=False)
        instantiateVariableFont(ip_, {"wght": 700}, inplace=True, optimize=False)
    names = io_.getGlyphOrder()
    if names != ip_.getGlyphOrder():
        ok = False
        lines.append("  ! 实例化后字形顺序不一致")
    idx = {n: i for i, n in enumerate(names)}
    picks = [n for n in sample if n in idx]
    step = max(1, len(names) // 300)
    picks += [names[i] for i in range(0, len(names), step)]
    for n in picks:
        pen_o, pen_p = RecordingPen(), RecordingPen()
        io_.getGlyphSet()[n].draw(pen_o)
        ip_.getGlyphSet()[n].draw(pen_p)
        if pen_o.value != pen_p.value:
            ok = False
            lines.append("  ! 字形 %s 在 wght=700 下轮廓不同" % n)
            break
    else:
        lines.append("  ok 默认实例：%d 个抽样字形轮廓逐点一致" % len(picks))
    if io_["hmtx"].metrics != ip_["hmtx"].metrics:
        ok = False
        lines.append("  ! 实例化后 hmtx 不一致")
    io_.close()
    ip_.close()
    return ok, lines


def make_preview(orig_path, patched_path, out_png, size=44, text="Hamburgefonstiv 汉字行盒 0123"):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    # 可选：下载 Roboto 作为参照（失败就跳过）
    roboto = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "Roboto.ttf")
    if not os.path.exists(roboto):
        cands = [
            "https://cdn.jsdelivr.net/gh/google/fonts@main/apache/roboto/Roboto%5Bwdth,wght%5D.ttf",
            "https://raw.githubusercontent.com/googlefonts/roboto-2/main/src/hinted/Roboto-Regular.ttf",
        ]
        import urllib.request
        for u in cands:
            try:
                os.makedirs(os.path.dirname(roboto), exist_ok=True)
                with urllib.request.urlopen(u, timeout=60) as r, open(roboto, "wb") as f:
                    f.write(r.read())
                break
            except Exception:
                continue
    rows = [("原版 Sarasa Ui VF", orig_path, (200, 60, 60))]
    rows.append(("补丁后 Sarasa Ui VF", patched_path, (30, 130, 60)))
    if os.path.exists(roboto):
        rows.append(("Roboto（安卓默认，参照）", roboto, (60, 90, 200)))

    box_h = int(round(ROBOTO["asc"] - ROBOTO["desc"]) * size / ROBOTO["upem"])  # 1.171875 em
    pad = 16
    label_h = 20
    W = 980
    H = pad + len(rows) * (box_h + pad + label_h)
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    y = pad
    infos = []
    for label, path, color in rows:
        f = ImageFont.truetype(path, size)
        asc, desc = f.getmetrics()
        infos.append((label, asc, desc))
        d.text((pad, y), label, fill=color)
        top = y + label_h
        d.rectangle([pad, top, W - pad, top + box_h - 1], outline=(170, 170, 170))
        base = top + round(asc)
        d.line([pad, base, W - pad, base], fill=(220, 220, 220))
        d.text((pad + 8, base), text, font=f, fill=(0, 0, 0), anchor="ls")
        if base + desc > top + box_h:
            d.line([pad, top + box_h - 1, W - pad, top + box_h - 1], fill=(200, 0, 0), width=2)
        y = top + box_h + pad
    d.text((pad, H - 14), "灰框 = Roboto 行盒 1.171875 em；红线 = 该字体下降部超出行盒",
           fill=(120, 120, 120))
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    img.save(out_png)
    return infos


def check_name_semantics(orig, patched, suffix):
    """name 表语义校验：被改的记录必须是「插入一次后缀」，其余记录逐条相同。"""
    def recs(data):
        t = table_bytes(data)["name"]
        blob = data[t["offset"]:t["offset"] + t["length"]]
        _, records, _ = pm.parse_name(blob)
        return {(pid, eid, lid, nid): pm.decode_name(pid, eid, raw)
                for pid, eid, lid, nid, raw in records}

    old, new = recs(orig), recs(patched)
    lines = []
    ok = True
    if set(old) != set(new):
        return False, ["  ! name 记录集合不同"]
    tokens = [t for t in (suffix, "-" + suffix.strip()) if t]
    shown = set()
    for key in sorted(old):
        nid = key[3]
        o, n = old[key], new[key]
        if nid in pm.NAME_IDS_RENAME:
            hit = any(n.replace(tok, "", 1) == o for tok in tokens)
            if not hit:
                ok = False
                lines.append("  ! nameID %d (%d/%d) 改名规则不符: %r -> %r" % (nid, key[0], key[2], o, n))
            elif n != o and nid not in shown and key[0] == 3 and key[2] == 0x409:
                shown.add(nid)
                lines.append("  ok nameID %-2d %r -> %r" % (nid, o, n))
        else:
            if o != n:
                ok = False
                lines.append("  ! nameID %d 不应变化: %r -> %r" % (nid, o, n))
    if ok:
        lines.append("  ok name 语义校验通过（%d 条记录，%d 条被改名）" % (len(old), len(shown)))
    return ok, lines


def check_family_semantics(orig, patched, family, allow_extra_name_ids=False):
    """--set-family 语义校验：期望值由 patch_metrics.set_family_names 独立推导后逐条比对。"""
    def name_blob(data):
        t = table_bytes(data)["name"]
        return data[t["offset"]:t["offset"] + t["length"]]

    def recs(data):
        _, records, _ = pm.parse_name(name_blob(data))
        return {(pid, eid, lid, nid): pm.decode_name(pid, eid, raw)
                for pid, eid, lid, nid, raw in records}

    expected, meta = pm.set_family_names(name_blob(orig), family, None)
    _, exp_records, _ = pm.parse_name(expected)
    exp = {(pid, eid, lid, nid): pm.decode_name(pid, eid, raw)
           for pid, eid, lid, nid, raw in exp_records}
    old, new = recs(orig), recs(patched)
    if not allow_extra_name_ids and (set(old) != set(new) or set(old) != set(exp)):
        return False, ["  ! name 记录集合不同"]
    lines, ok, shown = [], True, set()
    for key in sorted(old):
        nid = key[3]
        o, n, e = old[key], new.get(key), exp[key]
        if n != e:
            ok = False
            lines.append("  ! nameID %d (%d/%d) 不符合推导值: %r（期望 %r）"
                         % (nid, key[0], key[2], n, e))
        elif n != o and nid not in shown and key[2] == 0x409:
            shown.add(nid)
            lines.append("  ok nameID %-2d %r -> %r" % (nid, o, n))
    minus = [t for t in new.values() if "Android" in t]
    if minus:
        ok = False
        lines.append("  ! name 表仍含 Android 字样: %r" % minus[:3])
    if ok:
        lines.append("  ok name 与 --set-family 推导一致（%d 条记录，%d 条被改名），无 Android 字样"
                     % (len(old), len(shown)))
    return ok, lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("orig", help="原字体目录/文件")
    ap.add_argument("patched", help="补丁后目录")
    ap.add_argument("--report", default=None)
    ap.add_argument("--png", default=None)
    ap.add_argument("--rename-suffix", default=None,
                    help="补丁版追加的字体名后缀，例如 \" Screen\"；给出时允许 name 表变化并做语义校验")
    ap.add_argument("--set-family", default=None,
                    help="补丁版直接设定的家族名，例如 \"Sarasa Ui VF PD Screen SC\"；"
                         "给出时按推导规则逐条校验 name 表")
    ap.add_argument("--match", default=None,
                    help="只处理文件名含该子串的字体（多地区目录配对用），如 \"-TC\"")
    ap.add_argument("--config", default=None, help="配置文档（TOML；默认仓库根 config.toml）")
    args = ap.parse_args()
    cfg = fontconfig.load(args.config) if (args.config or os.path.exists(fontconfig.DEFAULT_CONFIG)) else None
    variation_on = bool((cfg or {}).get("variation", {}).get("enabled", False))
    head_min = (cfg or {}).get("verify", {}).get("head_box_min_em", 1.0)
    head_max = (cfg or {}).get("verify", {}).get("head_box_max_em", 1.6)

    def pick(d, want_italic):
        if os.path.isfile(d):
            return d
        for nm in sorted(os.listdir(d)):
            if not nm.lower().endswith(".ttf"):
                continue
            if args.match and args.match not in nm:
                continue
            if ("Italic" in nm) == want_italic:
                return os.path.join(d, nm)
        return None

    pairs = []
    for want_italic, label in ((True, "斜体"), (False, "正体")):
        o = pick(args.orig, want_italic)
        p = pick(args.patched, want_italic)
        if o and p:
            pairs.append((label, o, p))
    if not pairs:
        raise SystemExit("找不到可配对的文件")

    report = ["# 度量补丁校验报告", ""]
    all_ok = True
    for label, o, p in pairs:
        print("=== %s" % label)
        ob, pb = load(o), load(p)
        allow_name = bool(args.rename_suffix or args.set_family)
        ignore = {"fvar", "STAT", "avar"} if variation_on else frozenset()
        ok1, dlines = diff_tables(ob, pb, label, allow_name, ignore_tables=ignore)
        bad = check_checksums(pb)
        ok2 = not bad
        mo, uo, lo_ = metrics_summary(ob)
        mp, up, lp = metrics_summary(pb)
        print("\n".join(dlines))
        print("  校验和: %s" % ("ok" if ok2 else "失败 %s" % bad))
        print("  行高: %.5f em -> %.5f em" % (lo_, lp))
        ok5, hlines, box_o, box_p = fm_check(ob, pb, head_min, head_max)
        print("\n".join(hlines))
        ok3, tlines = fonttools_checks(o, p, ["A", "0", "中", "文", "a", "g", "行"],
                                       variation_changed=variation_on)
        print("\n".join(tlines))
        nlines, ok4 = [], True
        if args.set_family:
            ok4, nlines = check_family_semantics(ob, pb, args.set_family,
                                                 allow_extra_name_ids=variation_on)
            print("\n".join(nlines))
        elif args.rename_suffix:
            ok4, nlines = check_name_semantics(ob, pb, args.rename_suffix)
            print("\n".join(nlines))
        all_ok = all_ok and ok1 and ok2 and ok5 and (ok3 is not False) and ok4
        report += ["## %s" % label, "",
                   "| 项目 | 原版 | 补丁后 |", "| --- | --- | --- |",
                   "| hhea asc/desc/gap | %s | %s |" % (mo["hhea"], mp["hhea"]),
                   "| OS/2 typo | %s | %s |" % (mo["typo"], mp["typo"]),
                   "| OS/2 win | %s | %s |" % (mo["win"], mp["win"]),
                   "| fsSelection | 0x%04X | 0x%04X |" % (mo["fs_sel"], mp["fs_sel"]),
                   "| UPM | %d | %d |" % (uo, up),
                   "| 行高 (hhea) | %.5f em | %.5f em |" % (lo_, lp),
                   "| head yMin / yMax | %d / %d | %d / %d |"
                   % (box_o["ymin"], box_o["ymax"], box_p["ymin"], box_p["ymax"]),
                   "| FontMetrics top / bottom | %.4f / %.4f em | %.4f / %.4f em |"
                   % (box_o["top"], box_o["bottom"], box_p["top"], box_p["bottom"]),
                   "| FontMetrics top+bottom | %.4f em | %.4f em |"
                   % (box_o["height"], box_p["height"]),
                   "", "结构校验: " + ("通过" if ok1 and ok2 else "失败"), ""]
        report += ["- " + l.strip() for l in dlines + hlines + tlines + nlines] + [""]

    refs = reference_rows(cfg)
    if refs:
        report += ["## FontMetrics 参照", "",
                   "| 字体 | 行高 (hhea) | top | bottom | top+bottom |", "| --- | --- | --- | --- | --- |"]
        for label, lh, box in refs:
            report.append("| %s | %.4f | %.4f | %.4f | %.4f |"
                          % (label, lh, box["top"], box["bottom"], box["height"]))
            print("  参照 %-32s 行高 %.4f  top %.4f  bottom %.4f  盒高 %.4f em"
                  % (label, lh, box["top"], box["bottom"], box["height"]))
        report.append("")

    report += ["## 结论", "", "补丁通过全部校验。" if all_ok else "存在失败项，见上。", ""]
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(report))
        print("[*] 报告 -> %s" % args.report)

    if args.png:
        infos = make_preview(pairs[0][1], pairs[0][2], args.png)
        if infos:
            print("[*] 预览图 -> %s" % args.png)
            for label, asc, desc in infos:
                print("    %s: PIL ascent=%d descent=%d (行盒高=%d)" % (label, asc, desc, (asc + abs(desc))))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
