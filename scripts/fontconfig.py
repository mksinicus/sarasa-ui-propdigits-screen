#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取本仓库的配置文档（TOML），把需要调整的字体数据从 Python 代码里搬出去。

配置里的度量值可以是：
  - 数字：直接使用，单位由所在小节决定（见下）
  - "source"：从 [metrics] reference_font 的对应字段读取，再按 UPM 归一化到目标字体

单位约定：
  [metrics.hhea] / [metrics.os2_typo] / [metrics.os2_win] 用 em 比例（如 1.044）
  [metrics.head_box] 的 ymin/ymax 也是 em 比例
"""
import os
import struct
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CONFIG = os.path.join(ROOT, "config.toml")


def load(path=None):
    p = path or DEFAULT_CONFIG
    if not os.path.exists(p):
        raise SystemExit("配置文件不存在: %s" % p)
    with open(p, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_path"] = os.path.abspath(p)
    cfg["_dir"] = os.path.dirname(cfg["_path"])
    return cfg


def resolve_path(rel, cfg):
    if not rel:
        return rel
    p = os.path.expanduser(rel)
    if os.path.isabs(p):
        return p
    # 先按当前目录找，再按配置文件目录、仓库根目录找
    for base in (os.getcwd(), cfg["_dir"], ROOT):
        cand = os.path.join(base, p)
        if os.path.exists(cand):
            return cand
    return os.path.join(cfg["_dir"], p)


def read_font_facts(path):
    """零依赖读取 head/hhea/OS-2 的关键数据与 UPM（数值均为字体单位）。"""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 12:
        raise ValueError("不是有效字体: %s" % path)
    num_tables = struct.unpack(">H", data[4:6])[0]
    tables = {}
    for i in range(num_tables):
        rec = 12 + 16 * i
        tag = data[rec:rec + 4].decode("latin-1")
        off, length = struct.unpack(">II", data[rec + 8:rec + 16])
        tables[tag] = (off, length)
    for need in ("head", "hhea", "OS/2"):
        if need not in tables:
            raise ValueError("%s 缺少 %s 表" % (path, need))
    ho = tables["head"][0]
    upem = struct.unpack(">H", data[ho + 18:ho + 20])[0]
    ymin = struct.unpack(">h", data[ho + 38:ho + 40])[0]
    ymax = struct.unpack(">h", data[ho + 42:ho + 44])[0]
    hh = tables["hhea"][0]
    hhea = struct.unpack(">hhh", data[hh + 4:hh + 10])
    oo = tables["OS/2"][0]
    typo = struct.unpack(">hhh", data[oo + 68:oo + 74])
    win = struct.unpack(">HH", data[oo + 74:oo + 78])
    return {
        "upem": upem,
        "hhea": {"ascender": hhea[0], "descender": hhea[1], "lineGap": hhea[2]},
        "os2_typo": {"ascender": typo[0], "descender": typo[1], "lineGap": typo[2]},
        "os2_win": {"ascent": win[0], "descent": win[1]},
        "head_box": {"ymin": ymin, "ymax": ymax},
    }


def metric_em(cfg, section, key, target_upem, source_facts=None):
    """取配置里的度量，返回 em 比例。支持数字或 "source"。"""
    metrics = cfg.get("metrics", {})
    raw = metrics.get(section, {}).get(key)
    if raw is None:
        return None
    if raw == "source":
        if source_facts is None:
            ref = metrics.get("reference_font")
            if not ref:
                raise SystemExit("[metrics] 需要 reference_font 才能使用 \"source\"")
            source_facts = read_font_facts(resolve_path(ref, cfg))
        val = source_facts[section][key] / float(source_facts["upem"])
        return val
    return float(raw)


def source_font_facts(cfg, target_upem, section, key, source_cache={}):
    metrics = cfg.get("metrics", {})
    ref = metrics.get("reference_font")
    if not ref:
        raise SystemExit("[metrics] 需要 reference_font 才能使用 \"source\"")
    path = resolve_path(ref, cfg)
    facts = source_cache.get(path)
    if facts is None:
        facts = read_font_facts(path)
        source_cache[path] = facts
    return facts[section][key] / float(facts["upem"]) * target_upem


def family_for(region, cfg=None):
    tpl = (cfg or {}).get("names", {}).get("family_template",
                                                   "Sarasa Ui VF PD Screen {region}")
    return tpl.format(region=region)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="从配置文档取名（供 shell 构建脚本调用）")
    ap.add_argument("--config", default=None)
    ap.add_argument("--region", required=True)
    ap.add_argument("--field", choices=("family", "ps"), default="family")
    a = ap.parse_args()
    cfg = load(a.config) if (a.config or os.path.exists(DEFAULT_CONFIG)) else {}
    fam = family_for(a.region.upper(), cfg)
    print(fam if a.field == "family" else fam.replace(" ", "-"))
