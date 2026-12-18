#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""改字体垂直度量（并对齐 Android 默认字体 Roboto），可选改字体名。

度量部分
--------
Android（Minikin/FreeType）用 hhea 的 ascender/descender/lineGap 决定行盒高度，
很多 App 又按 Roboto 的 1.171875 em 行高（1900/-500/0 @ UPM 2048）做布局。
字体自身行高偏大时（如 Sarasa Ui VF 为 1.21 em），文字在固定行盒里会偏下、
底部被裁，表现为"基线不对/显示异常"。霞鹜文楷屏幕阅读版用的就是这个 trick。

只做字节级改写，不重新编译轮廓：
    hhea : ascender(4) descender(6) lineGap(8)
    OS/2 : sTypoAscender(68) sTypoDescender(70) sTypoLineGap(72)
           [可选] usWinAscent(74) usWinDescent(76)
再重算 hhea/OS-2 的 checksum、table directory 记录、head.checkSumAdjustment。

改名部分（--rename-suffix）
--------------------------
重写 name 表里的家族名/全名/PostScript 名（ID 1/3/4/6/16/17/21/22）并重建
sfnt 容器（表内容不变，只是偏移与校验和重算），这样补丁版可以和原版共存、
在字体选择器里一眼分清。
"""
import argparse
import hashlib
import os
import struct
import sys
from array import array

import fontconfig

ROBOTO_UPEM = 2048
ROBOTO_ASC = 1900
ROBOTO_DESC = -500
ROBOTO_GAP = 0

HEAD_MAGIC = 0xB1B0AFBA
NAME_IDS_RENAME = (1, 3, 4, 6, 16, 17, 21, 22)
NAME_IDS_PS = (6,)


def checksum(buf):
    n = len(buf)
    pad = b"\0" * ((4 - n % 4) % 4)
    a = array("I")
    a.frombytes(bytes(buf) + pad)
    if sys.byteorder == "little":
        a.byteswap()
    return sum(a) & 0xFFFFFFFF


def read_directory(data):
    if len(data) < 12:
        raise ValueError("文件太短，不是 sfnt 字体")
    version = struct.unpack(">I", data[0:4])[0]
    if version not in (0x00010000, 0x4F54544F, 0x74727565):
        raise ValueError("不支持的 sfnt 版本 0x%08X" % version)
    num_tables = struct.unpack(">H", data[4:6])[0]
    tables = {}
    for i in range(num_tables):
        rec = 12 + 16 * i
        tag = data[rec:rec + 4].decode("latin-1")
        csum, off, length = struct.unpack(">III", data[rec + 4:rec + 16])
        tables[tag] = {"rec": rec, "checksum": csum, "offset": off, "length": length}
    return version, num_tables, tables


def split_tables(data):
    version, _, tables = read_directory(data)
    out = {}
    for tag, t in tables.items():
        out[tag] = bytes(data[t["offset"]:t["offset"] + t["length"]])
    return version, out


def build_sfnt(version, tables):
    tags = sorted(tables)
    n = len(tags)
    if n == 0:
        raise ValueError("没有表")
    maxpow = 1 << (n.bit_length() - 1)
    search_range = 16 * maxpow
    entry_selector = maxpow.bit_length() - 1
    range_shift = 16 * n - search_range
    header = struct.pack(">IHHHH", version, n, search_range, entry_selector, range_shift)
    offset = 12 + 16 * n
    records = []
    body = bytearray()
    for tag in tags:
        blob = tables[tag]
        if tag == "head":
            b = bytearray(blob)
            b[8:12] = b"\0\0\0\0"
            csum = checksum(bytes(b))
        else:
            csum = checksum(blob)
        records.append(struct.pack(">4sIII", tag.encode("latin-1"), csum,
                                   offset + len(body), len(blob)))
        body += blob
        body += b"\0" * ((4 - len(blob) % 4) % 4)
    out = bytearray(header)
    for r in records:
        out += r
    out += body
    hd = tables["head"]
    adj_off = 12 + 16 * [t for t in tags].index("head")
    hd_off = struct.unpack(">I", out[adj_off + 8:adj_off + 12])[0]
    out[hd_off + 8:hd_off + 12] = b"\0\0\0\0"
    out[hd_off + 8:hd_off + 12] = struct.pack(">I", (HEAD_MAGIC - checksum(bytes(out))) & 0xFFFFFFFF)
    return bytes(out)


def upem_of(data, tables):
    return struct.unpack(">H", data[tables["head"]["offset"] + 18:][:2])[0]


def ink_box(data, tables, upem, max_height=1.5):
    """真实墨迹包围盒（跳过高度 > max_height em 的字形，如竖排假名重复符）。"""
    if "glyf" not in tables or "loca" not in tables:
        return None
    ho = tables["head"]["offset"]
    fmt = struct.unpack(">h", data[ho + 50:ho + 52])[0]
    ng = struct.unpack(">H", data[tables["maxp"]["offset"] + 4:tables["maxp"]["offset"] + 6])[0]
    lo = tables["loca"]["offset"]
    go = tables["glyf"]["offset"]
    if fmt:
        offs = [struct.unpack(">I", data[lo + 4 * i:lo + 4 * i + 4])[0] for i in range(ng + 1)]
    else:
        offs = [struct.unpack(">H", data[lo + 2 * i:lo + 2 * i + 2])[0] * 2 for i in range(ng + 1)]
    limit = int(max_height * upem)
    ymin, ymax = 0, 0
    for g in range(ng):
        a, c = offs[g], offs[g + 1]
        if c <= a:
            continue
        n = struct.unpack(">h", data[go + a:go + a + 2])[0]
        if n < 0:
            continue
        bb = struct.unpack(">hhhh", data[go + a + 2:go + a + 10])
        if bb[3] - bb[1] > limit:
            continue
        ymin = min(ymin, bb[1])
        ymax = max(ymax, bb[3])
    return ymin, ymax


def target_metrics(upem, asc, desc, gap):
    if asc is None:
        asc = int(round(ROBOTO_ASC * upem / ROBOTO_UPEM))
    if desc is None:
        desc = int(round(ROBOTO_DESC * upem / ROBOTO_UPEM))
    if gap is None:
        gap = int(round(ROBOTO_GAP * upem / ROBOTO_UPEM))
    return asc, desc, gap


def read_metrics(data, tables):
    h = tables["hhea"]["offset"]
    hhea = struct.unpack(">hhh", data[h + 4:h + 10])
    o = tables["OS/2"]["offset"]
    fs_sel = struct.unpack(">H", data[o + 62:o + 64])[0]
    typo = struct.unpack(">hhh", data[o + 68:o + 74])
    win = struct.unpack(">HH", data[o + 74:o + 78])
    return {"hhea": hhea, "typo": typo, "win": win, "fs_sel": fs_sel}


# ---------------- name 表 ----------------

def decode_name(platform_id, encoding_id, raw):
    if platform_id in (0, 3):
        return raw.decode("utf-16-be", "replace")
    if platform_id == 1:
        return raw.decode("mac-roman", "replace")
    return raw.decode("latin-1", "replace")


def encode_name(platform_id, text):
    if platform_id in (0, 3):
        return text.encode("utf-16-be")
    if platform_id == 1:
        return text.encode("mac-roman", "ignore")
    return text.encode("latin-1", "ignore")


def parse_name(blob):
    fmt, count, string_off = struct.unpack(">HHH", blob[0:6])
    records = []
    for i in range(count):
        p = 6 + 12 * i
        pid, eid, lid, nid, length, off = struct.unpack(">HHHHHH", blob[p:p + 12])
        records.append([pid, eid, lid, nid, blob[string_off + off:string_off + off + length]])
    lang_tags = []
    if fmt == 1:
        lc = struct.unpack(">H", blob[6 + 12 * count:8 + 12 * count])[0]
        p = 8 + 12 * count
        for i in range(lc):
            length, off = struct.unpack(">HH", blob[p + 4 * i:p + 4 * i + 4])
            lang_tags.append([length, blob[string_off + off:string_off + off + length]])
    return fmt, records, lang_tags


def build_name(fmt, records, lang_tags):
    strings = bytearray()
    index = {}
    rec_bytes = []
    for pid, eid, lid, nid, raw in records:
        if raw in index:
            off = index[raw]
        else:
            off = len(strings)
            index[raw] = off
            strings += raw
            if len(strings) % 2:
                strings += b"\0"
        rec_bytes.append(struct.pack(">HHHHHH", pid, eid, lid, nid, len(raw), off))
    tag_bytes = []
    if fmt == 1:
        for length, raw in lang_tags:
            off = len(strings)
            strings += raw
            tag_bytes.append(struct.pack(">HH", length, off))
    head_len = 6 + 12 * len(records) + (2 + 4 * len(lang_tags) if fmt == 1 else 0)
    header = struct.pack(">HHH", fmt, len(records), head_len)
    out = bytearray(header)
    for r in rec_bytes:
        out += r
    if fmt == 1:
        out += struct.pack(">H", len(lang_tags))
        for r in tag_bytes:
            out += r
    out += strings
    return bytes(out)


def set_family_names(blob, family, log):
    """把家族名直接设成 family（而不是追加后缀），其余记录按固定规则推导：

        ID 1/16/21/22 -> family
        ID 4          -> family（斜体再加 " Italic"）
        ID 6          -> family 空格换连字符（斜体加 "-Italic"）
        ID 3          -> ID6 的值 + ";" + 原版本串
        ID 2/17       -> 不动（样式名必须保持 Regular/Italic）
    """
    family = (family or "").strip()
    if not family:
        raise ValueError("--set-family 不能为空")
    fmt, records, lang_tags = parse_name(blob)
    styles = {}
    for pid, eid, lid, nid, raw in records:
        if nid in (2, 17):
            styles.setdefault((pid, eid, lid), decode_name(pid, eid, raw))
    if not styles:
        raise ValueError("name 表缺少 nameID 2（样式名），无法判断正体/斜体")
    ps = family.replace(" ", "-")
    meta = {"family": family, "ps": ps, "italic": None, "version": None,
            "old_family": None}
    for rec in records:
        pid, eid, lid, nid, raw = rec
        text = decode_name(pid, eid, raw)
        if nid not in (1, 3, 4, 6, 16, 21, 22):
            continue
        style = styles.get((pid, eid, lid), "")
        italic = style.strip().lower().startswith("italic")
        if meta["italic"] is None:
            meta["italic"] = italic
        elif meta["italic"] != italic:
            raise ValueError("同一文件里正/斜体判定不一致，拒绝改名")
        if nid == 1 and meta["old_family"] is None:
            meta["old_family"] = text
        if nid in (1, 16, 21, 22):
            new = family
        elif nid == 4:
            new = family + (" Italic" if italic else "")
        elif nid == 6:
            new = ps + ("-Italic" if italic else "")
        else:
            version = text.split(";", 1)[1] if ";" in text else ""
            if version and meta["version"] is None:
                meta["version"] = version
            new = ps + ("-Italic" if italic else "")
            if version:
                new += ";" + version
        if not new or new == text:
            continue
        rec[4] = encode_name(pid, new)
        if log is not None:
            log.append((nid, lid, text, new))
    return build_name(fmt, records, lang_tags), meta


def filename_for_family(orig_name, stem, old_family, italic):
    """把原文件名里的地区记号之后的尾巴（[wght] / -Italic[wght] / -Static）接到新 stem 上。"""
    base, ext = os.path.splitext(orig_name)
    region = (old_family or "").split()[-1] if old_family else ""
    if not region:
        raise ValueError("无法从原家族名推断地区记号，请用 --no-filename-suffix")
    token = "-" + region
    idx = base.find(token)
    if idx < 0:
        raise ValueError("文件名 %r 里找不到地区记号 %r，请用 --no-filename-suffix"
                         % (orig_name, token))
    tail = base[idx + len(token):]
    if tail and not tail.startswith(("-", "[")):
        raise ValueError("文件名尾部不符合预期: %r" % tail)
    return stem + tail + ext


def insert_before_style(text, style, suffix, sep):
    """把 suffix 插到样式词之前：'Family Italic' -> 'Family<sep>suffix<sep>Italic'。"""
    if style:
        token = (sep + style) if sep == "-" else style
        if text.endswith(token):
            head = text[:-len(token)].rstrip(" -_")
            if head:
                return head + suffix + sep + style
    return text + suffix


def rename_name_table(blob, suffix, log):
    fmt, records, lang_tags = parse_name(blob)
    styles = {}
    for want_typographic in (False, True):
        for pid, eid, lid, nid, raw in records:
            if nid == (17 if want_typographic else 2):
                styles[(pid, eid, lid)] = decode_name(pid, eid, raw)
    ps_suffix = "-" + suffix.strip()
    for rec in records:
        pid, eid, lid, nid, raw = rec
        if nid not in NAME_IDS_RENAME:
            continue
        text = decode_name(pid, eid, raw)
        style = styles.get((pid, eid, lid), "")
        if nid in (1, 16, 21):
            new = text + suffix
        elif nid == 4:
            new = insert_before_style(text, style, suffix, " ")
        elif nid == 6:
            new = insert_before_style(text, style, ps_suffix, "-")
        elif nid == 3:
            new = text + ps_suffix
        else:
            continue
        if not new or new == text:
            continue
        rec[4] = encode_name(pid, new)
        if log is not None:
            log.append((nid, lid, text, new))
    return build_name(fmt, records, lang_tags)


# ---------------- 主流程 ----------------

def patch_bytes(data, asc=None, desc=None, gap=None, win_cover_ink=False,
                rename_suffix=None, dry_run=False, bbox="keep", set_family=None,
                typo=None, win=None, bbox_box=None):
    version, num_tables, tables = read_directory(data)
    for need in ("head", "hhea", "OS/2"):
        if need not in tables:
            raise ValueError("缺少 %s 表，无法安全修改" % need)
    upem = upem_of(data, tables)
    before = read_metrics(data, tables)
    tasc, tdesc, tgap = target_metrics(upem, asc, desc, gap)
    if typo is not None:
        ty_asc, ty_desc, ty_gap = typo
    else:
        ty_asc, ty_desc, ty_gap = tasc, tdesc, tgap
    if not (-32768 <= tasc <= 32767 and -32768 <= tdesc <= 32767 and -32768 <= tgap <= 32767):
        raise ValueError("目标度量超出 int16 范围")

    changes = []
    out = bytearray(data)
    h = tables["hhea"]["offset"]

    def put16(off, value, label):
        old = struct.unpack(">h", out[off:off + 2])[0]
        if old != value:
            changes.append((label, old, value))
        out[off:off + 2] = struct.pack(">h", value)

    put16(h + 4, tasc, "hhea.ascender")
    put16(h + 6, tdesc, "hhea.descender")
    put16(h + 8, tgap, "hhea.lineGap")

    ho = tables["head"]["offset"]
    if bbox != "keep":
        if bbox == "box":
            ymin, ymax = bbox_box
        elif bbox == "roboto":
            ymin = int(round(-555 * upem / 2048))
            ymax = int(round(2163 * upem / 2048))
        elif bbox == "ink":
            got = ink_box(data, tables, upem)
            if not got:
                raise ValueError("没有 glyf 表，--bbox ink 不可用")
            ymin, ymax = got
        else:
            raise ValueError("未知 --bbox 模式: %s" % bbox)
        put16(ho + 38, ymin, "head.yMin")
        put16(ho + 42, ymax, "head.yMax")

    o = tables["OS/2"]["offset"]
    os2_len = tables["OS/2"]["length"]
    rename_log = []
    if os2_len >= 78:
        put16(o + 68, ty_asc, "OS/2.sTypoAscender")
        put16(o + 70, ty_desc, "OS/2.sTypoDescender")
        put16(o + 72, ty_gap, "OS/2.sTypoLineGap")
        if win is not None:
            win_asc, win_desc = win
            old = struct.unpack(">HH", data[o + 74:o + 78])
            if old != (win_asc, win_desc):
                changes.append(("OS/2.usWinAscent/Descent", old, (win_asc, win_desc)))
            out[o + 74:o + 78] = struct.pack(">HH", win_asc, win_desc)
        elif win_cover_ink:
            ymax_w, ymin_w = struct.unpack(">hh", out[ho + 42:ho + 46])
            win_asc = max(0, ymax_w)
            win_desc = max(0, -ymin_w)
            old = struct.unpack(">HH", data[o + 74:o + 78])
            if old != (win_asc, win_desc):
                changes.append(("OS/2.usWinAscent/Descent", old, (win_asc, win_desc)))
            out[o + 74:o + 78] = struct.pack(">HH", win_asc, win_desc)
    else:
        print("  ! OS/2 长度 %d < 78，跳过 typo/win 字段" % os2_len, file=sys.stderr)

    after = read_metrics(out, tables)
    line_before = (before["hhea"][0] - before["hhea"][1] + before["hhea"][2]) / upem
    line_after = (tasc - tdesc + tgap) / upem

    family_meta = None
    if not dry_run:
        if rename_suffix or set_family:
            v2, tbl = split_tables(bytes(out))
            if "name" not in tbl:
                raise ValueError("缺少 name 表，无法改名")
            if set_family:
                tbl["name"], family_meta = set_family_names(tbl["name"], set_family,
                                                            rename_log)
            else:
                tbl["name"] = rename_name_table(tbl["name"], rename_suffix, rename_log)
            out = bytearray(build_sfnt(v2, tbl))
        else:
            for tag in ("hhea", "OS/2"):
                t = tables[tag]
                blob = bytes(out[t["offset"]:t["offset"] + t["length"]])
                out[t["rec"] + 4:t["rec"] + 8] = struct.pack(">I", checksum(blob))
            hd = tables["head"]
            adj_off = hd["offset"] + 8
            out[adj_off:adj_off + 4] = b"\0\0\0\0"
            total = checksum(bytes(out))
            out[adj_off:adj_off + 4] = struct.pack(">I", (HEAD_MAGIC - total) & 0xFFFFFFFF)
    elif rename_suffix or set_family:
        v2, tbl = split_tables(bytes(out))
        if set_family:
            _, family_meta = set_family_names(tbl["name"], set_family, rename_log)
        else:
            rename_name_table(tbl["name"], rename_suffix, rename_log)

    return bytes(out), {
        "upem": upem,
        "before": before,
        "after": after,
        "changes": changes,
        "line_before": line_before,
        "line_after": line_after,
        "dry_run": dry_run,
        "rename": rename_log,
        "family": family_meta,
    }


def describe(info, name):
    b, a = info["before"], info["after"]
    upem = info["upem"]
    print("  %s  (UPM %d)" % (name, upem))
    print("    hhea      %s  ->  %s" % (b["hhea"], a["hhea"]))
    print("    OS/2 typo %s  ->  %s" % (b["typo"], a["typo"]))
    print("    OS/2 win  %s  ->  %s   fsSelection=0x%04X (USE_TYPO_METRICS=%s)"
          % (b["win"], a["win"], a["fs_sel"], "on" if a["fs_sel"] & 0x80 else "off"))
    print("    行高      %.4f em  ->  %.4f em"
          % (info["line_before"], info["line_after"]))
    if info["changes"]:
        for label, old, new in info["changes"]:
            print("    改动      %s: %s -> %s" % (label, old, new))
    else:
        print("    改动      无（已经是目标值）")
    shown = set()
    for nid, lid, old, new in info["rename"]:
        if nid not in shown:
            shown.add(nid)
            print("    改名      nameID %d: %r -> %r" % (nid, old, new))
    fm = info.get("family")
    if fm:
        print("    家族名    %r -> %r   (斜体=%s, 版本=%s)"
              % (fm.get("old_family"), fm.get("family"),
                 "是" if fm.get("italic") else "否", fm.get("version")))


def add_filename_suffix(name, token):
    """把 -Android 之类的 token 插在 -Italic 与 [wght] 之前。"""
    stem, ext = os.path.splitext(name)
    if not token or token in stem:
        return name
    tail = ""
    if "[" in stem:
        i = stem.index("[")
        stem, tail = stem[:i], stem[i:]
    if stem.endswith("-Italic"):
        stem = stem[:-len("-Italic")] + token + "-Italic"
    else:
        stem += token
    return stem + tail + ext


def collect(inputs):
    files = []
    for p in inputs:
        if os.path.isdir(p):
            for nm in sorted(os.listdir(p)):
                full = os.path.join(p, nm)
                if os.path.isfile(full) and nm.lower().endswith((".ttf", ".otf")):
                    files.append(full)
        elif os.path.isfile(p):
            files.append(p)
        else:
            raise SystemExit("输入不存在: %s" % p)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description="改字体垂直度量为 Android Roboto 比例（可选改名）")
    ap.add_argument("inputs", nargs="+", help="ttf/otf 文件或目录")
    ap.add_argument("--config", default=None, help="配置文档（TOML；默认仓库根 config.toml）")
    ap.add_argument("--out", default="out", help="输出目录（默认 out）")
    ap.add_argument("--in-place", action="store_true", help="直接覆盖原文件（会先写 .bak 备份）")
    ap.add_argument("--suffix", default="", help="额外追加到文件名末尾的字符串，例如 -v1")
    ap.add_argument("--no-filename-suffix", action="store_true",
                    help="改字体名但不改输出文件名")
    ap.add_argument("--rename-suffix", default=None,
                    help="追加到字体名后的字符串，例如 \" Screen\"；会重写 name 表")
    ap.add_argument("--set-family", default=None,
                    help="直接把家族名设成给定值（如 \"Sarasa Ui VF PD Screen SC\"），"
                         "全名/PostScript 名/唯一 ID 与文件名按固定规则推导；与 --rename-suffix 互斥")
    ap.add_argument("--filename-stem", default=None,
                    help="配合 --set-family：输出文件名的主干（默认 = 家族名去空格换连字符）")
    ap.add_argument("--asc", type=int, default=None, help="覆盖 ascender（字体单位）")
    ap.add_argument("--desc", type=int, default=None, help="覆盖 descender（负数）")
    ap.add_argument("--gap", type=int, default=None, help="覆盖 lineGap")
    ap.add_argument("--win-cover-ink", action="store_true",
                    help="把 usWinAscent/Descent 改成 head 包围盒（仅 Windows 排版需要）")
    ap.add_argument("--bbox", choices=("ink", "roboto", "keep", "source_font"), default=None,
                    help="重写 head 的 yMin/yMax（Skia 的 FontMetrics.top/bottom 来源）："
                         "ink=真实墨迹、排除竖排假名重复符；"
                         "roboto=与 Google Roboto 同比例；source_font=用配置参考字体的 head 盒；"
                         "keep=不动；未给时读配置 [metrics.head_box].mode")
    ap.add_argument("--dry-run", action="store_true", help="只计算并打印，不写文件")
    ap.add_argument("--sha256", action="store_true", help="同时输出 SHA-256 清单")
    args = ap.parse_args(argv)
    if args.set_family and args.rename_suffix:
        raise SystemExit("--set-family 与 --rename-suffix 不能同时使用")
    if args.filename_stem and not args.set_family:
        raise SystemExit("--filename-stem 只能配合 --set-family 使用")

    cfg = fontconfig.load(args.config) if (args.config or os.path.exists(fontconfig.DEFAULT_CONFIG)) else None

    files = collect(args.inputs)
    if not files:
        raise SystemExit("没有找到可处理的字体文件")

    if not args.in_place:
        os.makedirs(args.out, exist_ok=True)
    manifest = []
    for path in files:
        name = os.path.basename(path)
        print("[*] %s" % name)
        with open(path, "rb") as f:
            data = f.read()

        # 从配置文档取目标度量（字体单位），CLI 参数优先
        upem = upem_of(data, read_directory(data)[2])

        def cfg_metric(section, key):
            if not cfg:
                return None
            em = fontconfig.metric_em(cfg, section, key, upem)
            return None if em is None else int(round(em * upem))

        asc = args.asc if args.asc is not None else cfg_metric("hhea", "ascender")
        desc = args.desc if args.desc is not None else cfg_metric("hhea", "descender")
        gap = args.gap if args.gap is not None else cfg_metric("hhea", "lineGap")
        typo_vals = [cfg_metric("os2_typo", k) for k in ("ascender", "descender", "lineGap")]
        typo = tuple(typo_vals) if all(v is not None for v in typo_vals) else None
        win_vals = [cfg_metric("os2_win", k) for k in ("ascent", "descent")]
        win = tuple(win_vals) if all(v is not None for v in win_vals) else None

        bbox = args.bbox
        if bbox is None:
            bbox = (cfg or {}).get("metrics", {}).get("head_box", {}).get("mode", "ink")
        bbox_box = None
        if bbox == "source_font":
            ymin_em = fontconfig.metric_em(cfg, "head_box", "ymin", upem) if cfg else None
            ymax_em = fontconfig.metric_em(cfg, "head_box", "ymax", upem) if cfg else None
            if ymin_em is None or ymax_em is None:
                raise SystemExit("bbox=source_font 需要配置 [metrics.head_box] ymin/ymax")
            bbox_box = (int(round(ymin_em * upem)), int(round(ymax_em * upem)))
            bbox = "box"

        try:
            out, info = patch_bytes(data, asc, desc, gap,
                                    args.win_cover_ink or bool((cfg or {}).get("metrics", {}).get("set_win", False)),
                                    args.rename_suffix, args.dry_run,
                                    bbox, args.set_family,
                                    typo=typo, win=win, bbox_box=bbox_box)
        except ValueError as e:
            print("    ! 跳过: %s" % e, file=sys.stderr)
            continue
        describe(info, name)
        out_name = name
        try:
            if args.no_filename_suffix:
                pass
            elif args.set_family:
                fm = info.get("family") or {}
                stem = args.filename_stem or fm.get("ps")
                if not stem:
                    raise ValueError("给了 --set-family 但没算出文件名主干")
                out_name = filename_for_family(name, stem, fm.get("old_family"),
                                               fm.get("italic"))
            elif args.rename_suffix:
                out_name = add_filename_suffix(name, "-" + args.rename_suffix.strip())
        except ValueError as e:
            print("    ! 跳过: %s" % e, file=sys.stderr)
            continue
        if args.dry_run:
            stem, ext = os.path.splitext(out_name)
            print("    (dry-run，未写入) -> %s"
                  % os.path.join(args.out, stem + args.suffix + ext))
            continue
        if args.in_place:
            dst = path
            bak = path + ".bak"
            if not os.path.exists(bak):
                with open(bak, "wb") as f:
                    f.write(data)
        else:
            stem, ext = os.path.splitext(out_name)
            dst = os.path.join(args.out, stem + args.suffix + ext)
        with open(dst, "wb") as f:
            f.write(out)
        digest = hashlib.sha256(out).hexdigest()
        print("    -> %s  (%d bytes, sha256 %s...)" % (dst, len(out), digest[:16]))
        manifest.append((os.path.basename(dst), digest))

    if args.sha256 and manifest and not args.dry_run:
        sums = os.path.join(args.out, "SHA256SUMS.txt")
        with open(sums, "w", encoding="utf-8") as f:
            for nm, dg in manifest:
                f.write("%s  %s\n" % (dg, nm))
        print("[*] 写出 %s" % sums)
    return 0


if __name__ == "__main__":
    sys.exit(main())
