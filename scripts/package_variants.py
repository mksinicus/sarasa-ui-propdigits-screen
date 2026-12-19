#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立打包脚本：把构建好的字体打成发布用 zip。

构建和打包（本脚本）是分开的两件事：
  - 构建：只生成字体/校验报告/预览，不产生 zip
  - 打包：只在明确发布时单独运行

每个地区产出四个包：
  - 正常单轴（正体 + 斜体）
  - 正常双轴（2in1）
  - Mi 单轴（正体 + 斜体）
  - Mi 双轴（2in1）

用法：
    uv run python scripts/package_variants.py assets/upstream --out out [--config config.toml]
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
NORMAL_FAMILY = "Sarasa Ui VF PD Screen {region}"
MI_FAMILY = "Sarasa Ui PD VF Mi Screen {region}"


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


def family_stem(template, region):
    family = template.format(region=region)
    return family, family.replace(" ", "-")


def make_zip(out_dir, regions, upstream, cfg=None, version=None):
    """每个地区、每个家族产出单轴包和双轴（2in1）包。"""
    version = version or _project_version()
    dist = os.path.join(out_dir, "dist")
    os.makedirs(dist, exist_ok=True)
    normal_template = (cfg or {}).get("names", {}).get("family_template", NORMAL_FAMILY)
    mi_template = (cfg or {}).get("names", {}).get("mi_family_template", MI_FAMILY)
    notice = os.path.join(upstream, "NOTICE.md")
    licenses = [(nm, os.path.join(ROOT, nm)) for nm in ("LICENSE", "LICENSE-Sarasa")
                if os.path.exists(os.path.join(ROOT, nm))]

    def add_common(z):
        for nm, p in licenses:
            z.write(p, nm)
        if os.path.exists(notice):
            z.write(notice, "NOTICE.md")

    def write_package(path, files):
        missing = [nm for nm in files if not os.path.exists(os.path.join(out_dir, nm))]
        if missing:
            print("  ! 跳过 %s，缺少 %s" % (path, ", ".join(missing)), file=sys.stderr)
            return None
        sums = "".join("%s  %s\n" % (sha256(os.path.join(out_dir, nm)), nm) for nm in files)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for nm in files:
                z.write(os.path.join(out_dir, nm), nm)
            z.writestr("SHA256SUMS.txt", sums)
            add_common(z)
        print("[*] %s" % path)
        return path

    made = []
    for region in regions:
        for template in (normal_template, mi_template):
            _, stem = family_stem(template, region)
            for tag, files in (("TTF", [stem + "[wght].ttf", stem + "-Italic[wght].ttf"]),
                               ("2in1-TTF", [stem + "[wght,ital].ttf"])):
                path = os.path.join(dist, "%s-%s-%s.zip" % (stem, tag, version))
                result = write_package(path, files)
                if result:
                    made.append(result)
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
