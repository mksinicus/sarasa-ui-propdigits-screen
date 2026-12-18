#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把各地区 verify.py 生成的 metrics-report-<region>.md 合并成 metrics-report.md。"""
import argparse
import os
import sys


def _project_version():
    import tomllib
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "pyproject.toml"), "rb") as f:
        return tomllib.load(f)["project"]["version"]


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


def merge_reports(out_dir, regions, version):
    merged = ["# 度量补丁校验报告（%d 地区 VF，上游 v%s）" % (len(regions), version), ""]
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="合并各地区校验报告")
    ap.add_argument("out", help="构建输出目录")
    ap.add_argument("--variants", default="SC,TC,HC,J,K,CL")
    ap.add_argument("--version", default=None, help="版本号（默认取 pyproject.toml）")
    args = ap.parse_args(argv)
    regions = tuple(r.strip().upper() for r in args.variants.split(",") if r.strip())
    version = args.version or _project_version()
    return 0 if merge_reports(args.out, regions, version) else 1


if __name__ == "__main__":
    sys.exit(main())
