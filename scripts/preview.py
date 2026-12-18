#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画行盒对比图：把四份字体按下同一个基线渲染，再叠加各自的 hhea 行盒与
FontMetrics 盒（来自 head 表）——Android 的怪基线就是这两套盒子不一致造成的。

用法：
    python scripts/preview.py ORIG_DIR OUT_DIR [--png out/preview.png]

需要 Pillow（仅用于出图，补丁本身不需要）。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_metrics as pm
import fontconfig

TARGET_ASC = 1900 / 2048.0   # Android Roboto 的 ascent 比例
TARGET_DESC = 500 / 2048.0
TARGET_LINE = TARGET_ASC + TARGET_DESC  # 1.171875 em

WENKAI_STYLE = (60, 90, 200)   # 文楷 Screen 的 FontMetrics 盒，作为参照


def load(path):
    with open(path, "rb") as f:
        d = f.read()
    t = pm.read_directory(d)[2]
    upem = pm.upem_of(d, t)
    m = pm.read_metrics(d, t)
    asc, desc, gap = m["hhea"]
    ho = t["head"]["offset"]
    ymin = int.from_bytes(d[ho + 38:ho + 40], "big", signed=True)
    ymax = int.from_bytes(d[ho + 42:ho + 44], "big", signed=True)
    return dict(upem=upem, asc=asc, desc=desc, gap=gap, m=m,
                top=ymax / upem, bottom=-ymin / upem)


def pick(d, want_italic, match=None):
    for nm in sorted(os.listdir(d)):
        if match and match not in nm:
            continue
        if nm.lower().endswith(".ttf") and (("Italic" in nm) == want_italic) and "[wght]" in nm:
            return os.path.join(d, nm)
    for nm in sorted(os.listdir(d)):
        if match and match not in nm:
            continue
        if nm.lower().endswith(".ttf") and (("Italic" in nm) == want_italic):
            return os.path.join(d, nm)
    return None


def dashed(draw, x0, x1, y, color, dash=6, gap=5, width=1):
    x = x0
    while x < x1:
        draw.line([x, y, min(x + dash, x1), y], fill=color, width=width)
        x += dash + gap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("orig")
    ap.add_argument("patched")
    ap.add_argument("--png", default="out/preview.png")
    ap.add_argument("--size", type=int, default=40)
    ap.add_argument("--match", default=None,
                    help="只处理文件名含该子串的字体（多地区目录配对用），如 \"-TC\"")
    ap.add_argument("--config", default=None, help="配置文档（TOML；默认仓库根 config.toml）")
    args = ap.parse_args()
    cfg = fontconfig.load(args.config) if (args.config or os.path.exists(fontconfig.DEFAULT_CONFIG)) else None
    pv = (cfg or {}).get("preview", {})
    ref_label = pv.get("reference_label", "文楷 Screen")
    ref_top = float(pv.get("reference_top_em", 1.1079))
    ref_bottom = float(pv.get("reference_bottom_em", 0.3101))

    from PIL import Image, ImageDraw, ImageFont

    rows = []
    for want_italic, style in ((False, "正体"), (True, "斜体")):
        o = pick(args.orig, want_italic, args.match)
        p = pick(args.patched, want_italic, args.match)
        if o and p:
            rows.append(("原版" + style, o, False))
            rows.append(("补丁后" + style, p, True))
    if not rows:
        raise SystemExit("找不到字体")

    label_font = ImageFont.truetype(rows[1][1], 15)
    size = args.size
    # 行盒按"最夸张的原版 FontMetrics 盒"给足高度，所有行共用同一条基线
    box_h = int(round(1.90 * size))
    base_y = int(round(1.33 * size))          # 基线在行盒内的位置
    pad, label_h, gap_y = 14, 22, 16
    W = 1240
    H = pad + len(rows) * (label_h + box_h + gap_y) + 60
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    text = "Hamburgefonstiv 汉字行盒 0123 gjpq"

    y = pad
    for label, path, patched in rows:
        info = load(path)
        col = (30, 130, 60) if patched else (200, 60, 60)
        d.text((pad, y), label, font=label_font, fill=col)
        top = y + label_h
        base = top + base_y
        d.rectangle([pad, top, W - pad, top + box_h - 1], outline=(225, 225, 225))

        # 自身 FontMetrics 盒（红/绿）：Android includeFontPadding 与 Compose 用的就是它
        fm_top = base - int(round(info["top"] * size))
        fm_bot = base + int(round(info["bottom"] * size))
        d.rectangle([pad + 1, fm_top, W - pad - 1, fm_bot],
                    fill=(255, 238, 238) if not patched else (236, 250, 240),
                    outline=col if not patched else col, width=2)

        # 自身 hhea 行盒（灰虚线）：baseline 由 ascender 决定
        dashed(d, pad, W - pad, base - int(round(info["asc"] * size / info["upem"])), (150, 150, 150))
        dashed(d, pad, W - pad, base + int(round(-info["desc"] * size / info["upem"])), (150, 150, 150))

        # 参照字体的 FontMetrics 盒（蓝色虚线）
        dashed(d, pad, W - pad, base - int(round(ref_top * size)), WENKAI_STYLE, dash=3, gap=4)
        dashed(d, pad, W - pad, base + int(round(ref_bottom * size)), WENKAI_STYLE, dash=3, gap=4)

        d.line([pad, base, W - pad, base], fill=(0, 0, 0))
        f = ImageFont.truetype(path, size)
        d.text((pad + 14, base), text, font=f, fill=(0, 0, 0), anchor="ls")

        note = "hhea %.4f em  FontMetrics %.4f em (%.4f/-%.4f)" % (
            (info["asc"] - info["desc"] + info["gap"]) / info["upem"],
            info["top"] + info["bottom"], info["top"], info["bottom"])
        d.text((pad + 170, y), note, font=label_font, fill=(100, 100, 100))
        y = top + box_h + gap_y

    d.text((pad, H - 46),
           "四行共用同一条基线（黑线）：文字落点完全相同，唯一的差别是盒子。",
           font=label_font, fill=(110, 110, 110))
    d.text((pad, H - 26),
           "红/绿粗框 = 该字体 FontMetrics(top+bottom)，即 includeFontPadding / Compose 用的盒；"
           "灰虚线 = hhea 行盒；蓝点线 = " + ref_label + " 的 FontMetrics 盒。",
           font=label_font, fill=(110, 110, 110))
    os.makedirs(os.path.dirname(os.path.abspath(args.png)), exist_ok=True)
    img.save(args.png)
    print("[*] %s" % args.png)
    for label, path, _ in rows:
        i = load(path)
        print("    %-12s hhea %.4f em  FontMetrics %.4f em (%.4f/-%.4f)  head=%s"
              % (label, (i["asc"] - i["desc"] + i["gap"]) / i["upem"],
                 i["top"] + i["bottom"], i["top"], i["bottom"], i["head"] if "head" in i else ""))


if __name__ == "__main__":
    main()
