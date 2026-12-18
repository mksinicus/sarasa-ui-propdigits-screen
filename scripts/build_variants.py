#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量构建 Sarasa Ui VF PD Screen 的地区变体。

上游 v1.0.43.5 的 VF 合集包解压后是 12 个 TTF（6 地区 × 正/斜体），本脚本负责：
  1. 按文件名把字体分组（每个地区必须恰好 1 正体 + 1 斜体）；
  2. 逐地区调用 patch_metrics.py 写入 out/（--bbox ink，家族名 Sarasa Ui VF PD Screen <地区>）；
  3. 逐地区调用 verify.py（--match 只配对同地区文件），产出 out/metrics-report-<地区>.md
     与 out/preview-<地区>.png；
  4. 合并报告到 out/metrics-report.md，重算 out/SHA256SUMS.txt；
  5. 可选（--zip）打包 out/dist/Sarasa-Ui-VF-PD-Screen-TTF-<版本>.zip。

用法：
    uv run python scripts/build_variants.py assets/upstream-1.0.43.5 --out out
    uv run python scripts/build_variants.py assets/upstream-1.0.43.5 --out out --zip
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PATCH = os.path.join(HERE, "patch_metrics.py")
VERIFY = os.path.join(HERE, "verify.py")
PREVIEW = os.path.join(HERE, "preview.py")
VARIATION = os.path.join(HERE, "apply_variation_profile.py")

import fontconfig

REGIONS = ("SC", "TC", "HC", "J", "K", "CL")


def _project_version():
    """版本号以 pyproject.toml 为唯一来源，与上游 release 保持一致。"""
    import tomllib
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
        return tomllib.load(f)["project"]["version"]


VERSION = _project_version()
FAMILY = "Sarasa Ui VF PD Screen {region}"
PATTERN = re.compile(r"-(CL|SC|TC|HC|J|K)(-Italic)?\[wght\]\.ttf$")
CONFIG = None


def family_of(region):
    tpl = FAMILY
    if CONFIG:
        tpl = CONFIG.get("names", {}).get("family_template", tpl)
    return tpl.format(region=region)


def discover(upstream, regions):
    groups = {r: {"upright": [], "italic": []} for r in regions}
    for nm in sorted(os.listdir(upstream)):
        if not nm.lower().endswith(".ttf"):
            continue
        m = PATTERN.search(nm)
        if not m or m.group(1) not in groups:
            continue
        bucket = "italic" if m.group(2) else "upright"
        groups[m.group(1)][bucket].append(os.path.join(upstream, nm))
    return groups


def check_groups(groups):
    bad = []
    for r, files in groups.items():
        if len(files["upright"]) != 1 or len(files["italic"]) != 1:
            bad.append("%s: 正体 %d 个, 斜体 %d 个" % (r, len(files["upright"]), len(files["italic"])))
    if bad:
        raise SystemExit("上游目录分组不完整，拒绝继续：\n  " + "\n  ".join(bad))


def run(cmd):
    print("$ " + " ".join(cmd))
    return subprocess.run(cmd).returncode


def expected_names(region):
    ps = family_of(region).replace(" ", "-")
    return [ps + "[wght].ttf", ps + "-Italic[wght].ttf"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_sums(out_dir):
    names = sorted(nm for nm in os.listdir(out_dir)
                   if nm.lower().endswith(".ttf") and os.path.isfile(os.path.join(out_dir, nm)))
    path = os.path.join(out_dir, "SHA256SUMS.txt")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for nm in names:
            f.write("%s  %s\n" % (sha256(os.path.join(out_dir, nm)), nm))
    print("[*] %s（%d 个 TTF）" % (path, len(names)))
    return names


def split_report(text):
    lines = [ln.rstrip() for ln in text.splitlines()]
    while lines and (not lines[0].strip() or lines[0].startswith("# ")):
        lines.pop(0)
    order, sections, cur = [], {}, None
    for ln in lines:
        if ln.startswith("## "):
            cur = ln[3:].strip()
            order.append(cur)
            sections[cur] = []
        elif cur is not None:
            sections[cur].append(ln)
    return order, sections


def merge_reports(out_dir, regions):
    merged = ["# 度量补丁校验报告（六地区 VF，上游 v%s）" % VERSION, ""]
    ref_lines = None
    per_region_ok = []
    for region in regions:
        path = os.path.join(out_dir, "metrics-report-%s.md" % region)
        if not os.path.exists(path):
            per_region_ok.append(False)
            merged += ["## %s" % region, "", "_缺少校验报告_", ""]
            continue
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        order, sections = split_report(text)
        per_region_ok.append("补丁通过全部校验。" in text)
        merged += ["## %s" % region, ""]
        for name in order:
            if name in ("FontMetrics 参照", "结论"):
                if ref_lines is None and name == "FontMetrics 参照":
                    ref_lines = sections[name]
                continue
            merged += ["### %s" % name, ""]
            body = sections[name]
            while body and not body[-1].strip():
                body.pop()
            merged += body + [""]
    if ref_lines is not None:
        merged += ["## FontMetrics 参照", ""] + ref_lines + [""]
    ok = all(per_region_ok)
    merged += ["## 结论", "",
               ("全部 %d 个变体通过。" % len(regions)) if ok
               else "存在失败项，见各变体小节。", ""]
    path = os.path.join(out_dir, "metrics-report.md")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(merged))
    print("[*] %s（%d 个变体，%s）" % (path, len(regions), "全部通过" if ok else "有失败"))
    return ok


def make_zip(out_dir, regions, upstream):
    """按上游的打包方式：每个地区一个包，外加一个全地区合集包。

    地区包：该地区正/斜体 2 个 TTF + 该地区报告 + 预览图 + SHA256SUMS.txt + 许可证/NOTICE。
    合集包：全部地区的 TTF + 合并报告 + 全部预览 + SHA256SUMS.txt + 许可证/NOTICE。
    """
    root = os.path.dirname(HERE)
    dist = os.path.join(out_dir, "dist")
    os.makedirs(dist, exist_ok=True)
    prefix = "Sarasa-Ui-VF-PD-Screen"
    if CONFIG:
        prefix = CONFIG.get("package", {}).get("name_prefix", prefix)
    notice = os.path.join(upstream, "NOTICE.md")
    licenses = [(nm, os.path.join(root, nm)) for nm in ("LICENSE", "LICENSE-Sarasa")
                if os.path.exists(os.path.join(root, nm))]

    def add_common(z):
        for nm, p in licenses:
            z.write(p, nm)
        if os.path.exists(notice):
            z.write(notice, "NOTICE.md")

    selected = []
    for region in regions:
        for nm in expected_names(region):
            if os.path.exists(os.path.join(out_dir, nm)):
                selected.append(nm)
    sums = "".join("%s  %s\n" % (sha256(os.path.join(out_dir, nm)), nm) for nm in selected)

    combined = os.path.join(dist, "%s-TTF-%s.zip" % (prefix, VERSION))
    with zipfile.ZipFile(combined, "w", zipfile.ZIP_DEFLATED) as z:
        for nm in selected:
            z.write(os.path.join(out_dir, nm), nm)
        p = os.path.join(out_dir, "metrics-report.md")
        if os.path.exists(p):
            z.write(p, "metrics-report.md")
        z.writestr("SHA256SUMS.txt", sums)
        for region in regions:
            png = os.path.join(out_dir, "preview-%s.png" % region)
            if os.path.exists(png):
                z.write(png, os.path.basename(png))
        add_common(z)
    print("[*] %s" % combined)

    made = [combined]
    for region in regions:
        files = expected_names(region)
        missing = [nm for nm in files if not os.path.exists(os.path.join(out_dir, nm))]
        if missing:
            print("  ! 跳过 %s 变体包，缺少 %s" % (region, ", ".join(missing)), file=sys.stderr)
            continue
        path = os.path.join(dist, "%s-%s-TTF-%s.zip" % (prefix, region, VERSION))
        region_sums = "".join("%s  %s\n" % (sha256(os.path.join(out_dir, nm)), nm)
                              for nm in files)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for nm in files:
                z.write(os.path.join(out_dir, nm), nm)
            for extra in ("metrics-report-%s.md" % region, "preview-%s.png" % region):
                p = os.path.join(out_dir, extra)
                if os.path.exists(p):
                    z.write(p, extra)
            z.writestr("SHA256SUMS.txt", region_sums)
            add_common(z)
        print("[*] %s" % path)
        made.append(path)
    return made


def main(argv=None):
    global CONFIG
    ap = argparse.ArgumentParser(description="批量构建六个变体 VF 度量补丁字体")
    ap.add_argument("upstream", help="解压后的上游 VF 目录（含 *[wght].ttf）")
    ap.add_argument("--config", default=None, help="配置文档（TOML；默认仓库根 config.toml）")
    ap.add_argument("--out", default="out", help="输出目录（默认 out）")
    ap.add_argument("--variants", dest="variants", default=",".join(REGIONS),
                    help="只构建指定变体，逗号分隔（默认全部）")
    ap.add_argument("--regions", dest="variants", default=argparse.SUPPRESS,
                    help=argparse.SUPPRESS)
    ap.add_argument("--bbox", choices=("ink", "roboto", "keep", "source_font"), default=None)
    ap.add_argument("--no-verify", action="store_true", help="跳过 verify/报告/预览")
    ap.add_argument("--no-preview", action="store_true", help="校验但不出预览图")
    ap.add_argument("--zip", action="store_true", help="额外打包 out/dist/*.zip")
    args = ap.parse_args(argv)

    CFG_PATH = args.config
    if CFG_PATH or os.path.exists(fontconfig.DEFAULT_CONFIG):
        CONFIG = fontconfig.load(CFG_PATH)
        CFG_PATH = CONFIG["_path"]
    cfg_args = ["--config", CFG_PATH] if CFG_PATH else []
    variation = (CONFIG or {}).get("variation", {})
    variation_on = bool(variation.get("enabled", False))
    variation_ref = variation.get("reference_font") or (CONFIG or {}).get("metrics", {}).get("reference_font")
    variation_ref = fontconfig.resolve_path(variation_ref, CONFIG) if (variation_on and CONFIG) else None

    regions = tuple(r.strip().upper() for r in args.variants.split(",") if r.strip())
    unknown = [r for r in regions if r not in REGIONS]
    if unknown:
        raise SystemExit("未知变体: %s（可选 %s）" % (", ".join(unknown), "/".join(REGIONS)))
    if not os.path.isdir(args.upstream):
        raise SystemExit("上游目录不存在: %s" % args.upstream)

    groups = discover(args.upstream, regions)
    check_groups(groups)
    os.makedirs(args.out, exist_ok=True)

    failed = []
    for region in regions:
        files = [groups[region]["upright"][0], groups[region]["italic"][0]]
        family = family_of(region)
        rc = run([sys.executable, PATCH] + files + [
            "--out", args.out, "--set-family", family]
            + (["--bbox", args.bbox] if args.bbox else [])
            + cfg_args)
        missing = [nm for nm in expected_names(region)
                   if not os.path.exists(os.path.join(args.out, nm))]
        if rc != 0 or missing:
            failed.append("%s: patch 失败%s" % (region, ("，缺少 " + ", ".join(missing)) if missing else ""))
            print("  ! %s" % failed[-1], file=sys.stderr)
            continue
        if variation_on:
            from apply_variation_profile import apply_profile
            for nm in expected_names(region):
                apply_profile(os.path.join(args.out, nm), variation_ref, variation)
        if not args.no_verify:
            cmd = [sys.executable, VERIFY, args.upstream, args.out,
                   "--match=-" + region, "--set-family", family,
                   "--report", os.path.join(args.out, "metrics-report-%s.md" % region)] + cfg_args
            rc = run(cmd)
            if rc == 0 and not args.no_preview:
                # 用 preview.py 出与 docs/preview.png 同版的四行对比图（正/斜体 + 文楷参照）
                rc = run([sys.executable, PREVIEW, args.upstream, args.out,
                          "--match=-" + region,
                          "--png", os.path.join(args.out, "preview-%s.png" % region)] + cfg_args)
            if rc != 0:
                failed.append("%s: verify 失败" % region)
                print("  ! %s" % failed[-1], file=sys.stderr)

    names = write_sums(args.out)
    if not args.no_verify:
        merge_reports(args.out, regions)
    if args.zip:
        make_zip(args.out, regions, args.upstream)

    print("")
    print("== 汇总：%d 个变体，%d 个 TTF ==" % (len(regions), len(names)))
    for nm in names:
        print("   %s" % nm)
    if failed:
        print("失败项：", file=sys.stderr)
        for item in failed:
            print("  - " + item, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
