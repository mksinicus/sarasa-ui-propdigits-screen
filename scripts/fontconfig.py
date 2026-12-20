#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取本仓库的配置文档（TOML），把需要调整的字体数据从 Python 代码里搬出去。

[metrics.hhea] / [metrics.os2_typo] 用 em 比例（如 0.969）；
[metrics.head_box] 的 mode / max_height_em 控制 head 墨迹盒。
"""
import os
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CONFIG = os.path.join(ROOT, "config.toml")


def load(path=None):
    p = path or DEFAULT_CONFIG
    if not os.path.exists(p):
        raise SystemExit("配置文件不存在: %s" % p)
    with open(p, "rb") as f:
        return tomllib.load(f)


def metric_em(cfg, section, key):
    """取配置里的度量，返回 em 比例。"""
    metrics = cfg.get("metrics", {})
    raw = metrics.get(section, {}).get(key)
    if raw is None:
        return None
    if isinstance(raw, str):
        raise SystemExit("[metrics.%s].%s 必须是数字" % (section, key))
    return float(raw)

