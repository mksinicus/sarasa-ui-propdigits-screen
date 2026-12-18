#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立打包脚本：把 out 目录里构建好的字体打成发布用 zip。

构建（build_variants.nu）和打包（本脚本）是分开的两件事：
  - 构建：只生成字体/校验报告/预览，不产生 zip
  - 打包：只在明确发布时单独运行

用法：
    uv run python scripts/package_variants.py assets/upstream --out out [--config config/main.toml]
"""
import argparse
import hashlib
import os
import sys
import zipfile

import fontconfig

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REGIONS = ("SC", "TC", "HC", "J", "K", "CL")
FAMILY = "Sarasa Ui VF PD Screen {region}"


def _project_version():
    import tomllib
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
        return tomllib.load(f)["project"]["version"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def expected_names(cfg, region):
    tpl = (cfg or {}).get("names", {}).get("family_template", FAMILY)
    family = tpl.format(region=region)
    ps = family.replace(" ", "-")
    return [ps + "[wght].ttf", ps + "-Italic[wght].ttf"]


def make_zip(out_dir, regions, upstream, cfg=None, version=None):
    """每个地区一个包，外加一个全地区合集包。"""
    version = version or _project_version()
    dist = os.path.join(out_dir, "dist")
    os.makedirs(dist, exist_ok=True)
    prefix = (cfg or {}).get("package", {}).get("name_prefix", "Sarasa-Ui-VF-PD-Screen")
    notice = os.path.join(upstream, "NOTICE.md")
    licenses = [(nm, os.path.join(ROOT, nm)) for nm in ("LICENSE", "LICENSE-Sarasa")
                if os.path.exists(os.path.join(ROOT, nm))]

    def add_common(z):
        for nm, p in licenses:
            z.write(p, nm)
        if os.path.exists(notice):
            z.write(notice, "NOTICE.md")

    selected = []
    for region in regions:
        for nm in expected_names(cfg, region):
            if os.path.exists(os.path.join(out_dir, nm)):
                selected.append(nm)
    sums = "".join("%s  %s\n" % (sha256(os.path.join(out_dir, nm)), nm) for nm in selected)

    combined = os.path.join(dist, "%s-TTF-%s.zip" % (prefix, version))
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
        files = expected_names(cfg, region)
        missing = [nm for nm in files if not os.path.exists(os.path.join(out_dir, nm))]
        if missing:
            print("  ! 跳过 %s 变体包，缺少 %s" % (region, ", ".join(missing)), file=sys.stderr)
            continue
        path = os.path.join(dist, "%s-%s-TTF-%s.zip" % (prefix, region, version))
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
    ap = argparse.ArgumentParser(description="打包构建好的地区变体字体（独立于构建）")
    ap.add_argument("upstream", help="上游目录（用于取 NOTICE.md）")
    ap.add_argument("--out", default="out", help="构建输出目录（默认 out）")
    ap.add_argument("--config", default=None, help="配置文档（TOML）")
    ap.add_argument("--variants", default=",".join(REGIONS),
                    help="打包的地区，逗号分隔（默认全部）")
    args = ap.parse_args(argv)
    cfg = fontconfig.load(args.config) if args.config else None
    regions = tuple(r.strip().upper() for r in args.variants.split(",") if r.strip())
    unknown = [r for r in regions if r not in REGIONS]
    if unknown:
        raise SystemExit("未知变体: %s" % ", ".join(unknown))
    make_zip(args.out, regions, args.upstream, cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
