"""从正常地区 VF（正体或斜体）派生 Mi 轴变体：只改写坐标与区域，不重建 gvar 轮廓。

映射锚点来自 spec.toml [mi]：Mi 轴用户值 -> 原 Sarasa wght 用户值。
旧 VF 的 gvar/VarStore 支持坐标都处于旧 fvar+avar 的归一化空间；这里按
锚点分段线性映射到新 fvar 归一化空间，并把映射需要的分段形状直接写进
支持坐标（必要时把一个旧 tuple 拆成两个并缩放 delta），不写 avar。
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any

from fontTools.misc.fixedTools import otRound
from fontTools.otlLib.builder import buildStatTable
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.ttLib.tables._f_v_a_r import NamedInstance
from fontTools.varLib.models import supportScalar

from .spec import MiSpec, Spec, load_spec

EPS = 1e-5
F2DOT14 = 16384.0


def _q(value: float) -> float:
    """量化到 F2Dot14 的可表示值，保证内存计算与写出后一致。"""
    return otRound(value * F2DOT14) / F2DOT14


def _snap_norm(value: float) -> float:
    """把 F2Dot14 量化误差内的端点/默认点吸附到 -1/0/1。"""
    for target in (-1.0, 0.0, 1.0):
        if abs(value - target) <= 1e-3:
            return target
    return _q(value)


def _piecewise(points: list[tuple[float, float]], x: float) -> float:
    pts = sorted(points)
    if len(pts) < 2:
        raise ValueError("分段线性映射至少需要两个点")
    if x <= pts[0][0]:
        (x0, y0), (x1, y1) = pts[0], pts[1]
    elif x >= pts[-1][0]:
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
    else:
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if x <= x1:
                break
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


@dataclass(frozen=True)
class AxisMap:
    """旧设计空间归一化坐标 -> 新设计空间归一化坐标。"""

    old_min: float
    old_default: float
    old_max: float
    old_avar: tuple[tuple[float, float], ...]
    new_min: float
    new_default: float
    new_max: float
    anchors: tuple[tuple[float, float], ...]
    forward_points: tuple[tuple[float, float], ...]
    inverse_points: tuple[tuple[float, float], ...]
    kink_new: tuple[float, float]

    @classmethod
    def build(cls, font: TTFont, mi: MiSpec) -> "AxisMap":
        axes = {a.axisTag: a for a in font["fvar"].axes}
        if "wght" not in axes or len(font["fvar"].axes) != 1:
            raise ValueError("Mi 变体要求源字体仅有 wght 单轴")
        axis = axes["wght"]
        if "avar" in font:
            seg = font["avar"].segments.get("wght", {})
            avar_pts = tuple(sorted((float(k), float(v)) for k, v in seg.items()))
            if not avar_pts:
                avar_pts = ((-1.0, -1.0), (0.0, 0.0), (1.0, 1.0))
        else:
            avar_pts = ((-1.0, -1.0), (0.0, 0.0), (1.0, 1.0))

        anchors = tuple((float(m), float(w)) for m, w in mi.anchors)
        if len(anchors) < 2:
            raise ValueError("Mi 锚点至少需要两个")
        for (m0, w0), (m1, w1) in zip(anchors, anchors[1:]):
            if not (m1 > m0 and w1 > w0):
                raise ValueError("Mi 锚点必须按 Mi 值与原 Sarasa 字重严格递增")
        if anchors[0][0] != mi.axis[0] or anchors[-1][0] != mi.axis[2]:
            raise ValueError("Mi 锚点两端必须覆盖 fvar 轴的最小/最大值")

        def old_norm(w: float) -> float:
            if w <= axis.defaultValue:
                return (w - axis.defaultValue) / (axis.defaultValue - axis.minValue)
            return (w - axis.defaultValue) / (axis.maxValue - axis.defaultValue)

        def new_norm(m: float) -> float:
            if m <= mi.axis[1]:
                return (m - mi.axis[1]) / (mi.axis[1] - mi.axis[0])
            return (m - mi.axis[1]) / (mi.axis[2] - mi.axis[1])

        fwd: list[tuple[float, float]] = []
        inv: list[tuple[float, float]] = []
        for m, w in anchors:
            a = _piecewise(list(avar_pts), old_norm(w))
            n = new_norm(m)
            fwd.append((a, n))
            inv.append((n, a))
        kink_new = tuple(new_norm(m) for m, _ in anchors[1:-1])
        return cls(
            old_min=float(axis.minValue),
            old_default=float(axis.defaultValue),
            old_max=float(axis.maxValue),
            old_avar=avar_pts,
            new_min=float(mi.axis[0]),
            new_default=float(mi.axis[1]),
            new_max=float(mi.axis[2]),
            anchors=anchors,
            forward_points=tuple(fwd),
            inverse_points=tuple(inv),
            kink_new=kink_new,  # type: ignore[arg-type]
        )

    def forward(self, a: float) -> float:
        return _piecewise(list(self.forward_points), a)

    def inverse(self, n: float) -> float:
        return _piecewise(list(self.inverse_points), n)


def _scale_deltas(
    coords: list[tuple[int, int] | None], factor: float
) -> list[tuple[int, int] | None]:
    if factor == 1:
        return [None if c is None else (int(c[0]), int(c[1])) for c in coords]
    return [
        None if c is None else (otRound(c[0] * factor), otRound(c[1] * factor))
        for c in coords
    ]


def _is_triple(triple: tuple[float, float, float], want: tuple[float, float, float]) -> bool:
    return all(abs(a - b) <= EPS for a, b in zip(triple, want))


def _transform_gvar(font: TTFont, amap: AxisMap) -> dict[str, int]:
    gvar = font["gvar"]
    axis_tag = "wght"
    if len(font["fvar"].axes) != 1:
        raise ValueError("Mi 变体只处理单轴 gvar")
    # 新空间里两个关键折点：Sarasa 600 与 300 对应的新归一化坐标
    n_anchor = [n for n, _ in amap.inverse_points]
    pos_kinks = [n for n in n_anchor if n > EPS]
    neg_kinks = [n for n in n_anchor if n < -EPS]
    if not pos_kinks or not neg_kinks:
        raise ValueError("Mi 轴至少需要正负各一个中间锚点")
    p_pos = float(pos_kinks[0])  # Sarasa 600 -> Mi 450
    p_neg = float(neg_kinks[-1])  # Sarasa 300 -> Mi 250

    c_pos_p = amap.inverse(p_pos)  # 旧空间中该折点的支持坐标
    c_pos_1 = amap.inverse(1.0)
    w2_pos = c_pos_1
    w1_pos = c_pos_p - w2_pos * p_pos

    c_neg_p = -amap.inverse(p_neg)
    w2_neg = 1.0
    w1_neg = c_neg_p + w2_neg * p_neg

    stats = {
        "tuples_in": 0,
        "tuples_out": 0,
        "tuples_split": 0,
        "tuples_dropped": 0,
        "glyphs": 0,
    }
    new_variations: dict[str, list[TupleVariation]] = {}
    for glyph_name, tuples in gvar.variations.items():
        if not tuples:
            continue
        stats["glyphs"] += 1
        out: list[TupleVariation] = []
        for tv in tuples:
            stats["tuples_in"] += 1
            triple = tv.axes.get(axis_tag)
            if triple is None:
                raise ValueError(f"{glyph_name}: gvar tuple 缺少 wght 坐标")
            start, peak, end = (float(x) for x in triple)
            coords = tv.coordinates
            if _is_triple((start, peak, end), (0.0, 1.0, 1.0)):
                # 旧默认->900 全范围 tuple，在新空间里 900 不可达：
                # c(N) = 原支持标量；用 1 个三角 + 1 个斜坡两段精确表示。
                stats["tuples_split"] += 1
                t1 = TupleVariation(
                    {axis_tag: (0.0, _q(p_pos), 1.0)},
                    _scale_deltas(coords, w1_pos),
                )
                t2 = TupleVariation(
                    {axis_tag: (0.0, 1.0, 1.0)},
                    _scale_deltas(coords, w2_pos),
                )
                out.extend((t1, t2))
                continue
            if _is_triple((start, peak, end), (-1.0, -1.0, 0.0)):
                stats["tuples_split"] += 1
                t1 = TupleVariation(
                    {axis_tag: (-1.0, _q(p_neg), 0.0)},
                    _scale_deltas(coords, w1_neg),
                )
                t2 = TupleVariation(
                    {axis_tag: (-1.0, -1.0, 0.0)},
                    _scale_deltas(coords, w2_neg),
                )
                out.extend((t1, t2))
                continue

            ns = amap.forward(start)
            npk = amap.forward(peak)
            ne = amap.forward(end)
            if npk > 1.0 + EPS or ns >= 1.0 - EPS:
                stats["tuples_dropped"] += 1
                continue
            ns = _snap_norm(max(-1.0, min(1.0, ns)))
            npk = _snap_norm(max(-1.0, min(1.0, npk)))
            ne = _snap_norm(max(npk, min(1.0, ne)))
            tv.axes = {axis_tag: (ns, npk, ne)}
            out.append(tv)
        if out:
            new_variations[glyph_name] = out
        stats["tuples_out"] += len(out)
    gvar.variations = new_variations
    return stats


def _region_scalar(triple: tuple[float, float, float], old_a: float) -> float:
    return float(supportScalar({"wght": old_a}, {"wght": triple}))


def _transform_varstore(varstore: Any, amap: AxisMap) -> dict[str, int]:
    old_regions = varstore.VarRegionList.Region
    if not old_regions:
        return {"regions_before": 0, "regions_after": 0}
    if len(old_regions[0].VarRegionAxis) != 1:
        raise ValueError("Mi 变体只处理单轴 VarStore")

    # 新空间里的所有折点：映射折点 + 旧区域支持坐标映射后的值 + 两端与 0。
    bps: set[float] = {-1.0, 0.0, 1.0}
    for n in amap.kink_new:
        bps.add(_snap_norm(float(n)))
    for reg in old_regions:
        ax = reg.VarRegionAxis[0]
        for c in (ax.StartCoord, ax.PeakCoord, ax.EndCoord):
            n = amap.forward(float(c))
            if -1.0 - EPS <= n <= 1.0 + EPS:
                bps.add(_snap_norm(max(-1.0, min(1.0, n))))
    ordered = sorted(bps)
    if 0.0 not in ordered:
        ordered.append(0.0)
        ordered.sort()

    # 帽基：负半轴与正半轴各自以 0 为边界，端点 -1/1 使用半坡。
    new_breakpoints: list[tuple[float, float, float]] = []
    for b in ordered:
        if b < 0:
            i = ordered.index(b)
            start = b if b == -1.0 else ordered[i - 1]
            end = ordered[i + 1]
            new_breakpoints.append((start, b, end))
    for b in ordered:
        if b > 0:
            i = ordered.index(b)
            start = ordered[i - 1]
            end = b if b == 1.0 else ordered[i + 1]
            new_breakpoints.append((start, b, end))

    # 每个旧区域在新折点上的标量系数，用于把旧 delta 投影到新的帽基。
    old_scalar_at: list[list[float]] = []
    for _start, b, _end in new_breakpoints:
        old_a = amap.inverse(b)
        coeffs = []
        for reg in old_regions:
            ax = reg.VarRegionAxis[0]
            triple = (float(ax.StartCoord), float(ax.PeakCoord), float(ax.EndCoord))
            coeffs.append(_region_scalar(triple, old_a))
        old_scalar_at.append(coeffs)

    # 重建 VarRegionList
    template = old_regions[0]
    new_regions = []
    for start, peak, end in new_breakpoints:
        reg = type(template)()
        reg.VarRegionAxis = []
        ax = type(template.VarRegionAxis[0])()
        ax.StartCoord = start
        ax.PeakCoord = peak
        ax.EndCoord = end
        reg.VarRegionAxis.append(ax)
        new_regions.append(reg)
    varstore.VarRegionList.Region = new_regions

    for vd in varstore.VarData:
        old_ridx = list(vd.VarRegionIndex)
        old_items = vd.Item
        new_items = []
        for row in old_items:
            new_row = []
            for bp_idx in range(len(new_breakpoints)):
                total = math.fsum(
                    float(row[j]) * old_scalar_at[bp_idx][old_ridx[j]]
                    for j in range(len(old_ridx))
                )
                new_row.append(otRound(total))
            new_items.append(new_row)
        vd.VarRegionIndex = list(range(len(new_breakpoints)))
        vd.VarRegionCount = len(new_breakpoints)
        vd.Item = new_items
        vd.ItemCount = len(new_items)
        max_abs = max((abs(v) for row in new_items for v in row), default=0)
        if max_abs > 0x7FFF:
            vd.NumShorts = 0x8000 | len(new_breakpoints)
        else:
            vd.NumShorts = len(new_breakpoints)
    if hasattr(varstore.VarRegionList, "RegionCount"):
        varstore.VarRegionList.RegionCount = len(new_regions)
    return {"regions_before": len(old_regions), "regions_after": len(new_breakpoints)}


def _set_name(font: TTFont, name_id: int, value: str) -> None:
    table = font["name"]
    existing = [r for r in table.names if r.nameID == name_id]
    if existing:
        for rec in existing:
            table.setName(value, name_id, rec.platformID, rec.platEncID, rec.langID)
    else:
        table.setName(value, name_id, 3, 1, 0x0409)


def _is_italic(font: TTFont) -> bool:
    style = font["name"].getDebugName(2) or ""
    return style.strip().lower().startswith("italic")


def _update_names_and_axes(
    font: TTFont, region: str, spec: Spec, *, italic: bool = False
) -> dict[str, Any]:
    from .spec import opentype_version

    mi = spec.mi
    r = spec.region(region)
    family = spec.mi_family(region)
    local_family = spec.mi_family_local(region)
    ps = spec.mi_ps_family(region)
    style = "Italic" if italic else "Regular"
    full_name = f"{family} Italic" if italic else family
    ps_name = f"{ps}-Italic" if italic else ps
    var_ps_prefix = "".join(ch for ch in ps_name if ch.isascii() and ch.isalnum())
    ver_str = (
        f"Version {opentype_version(spec.version)}; project {spec.version}; "
        f"{Path(r.source_han_vf).stem} + Inter VF; PD Mi"
    )
    for nid, val in (
        (1, family),
        (2, style),
        (4, full_name),
        (5, ver_str),
        (6, ps_name),
        (16, family),
        (17, style),
        (25, var_ps_prefix),
    ):
        _set_name(font, nid, val)
    font["name"].setName(f"{ps_name};{spec.version}", 3, 3, 1, 0x0409)
    local_full = f"{local_family} Italic" if italic else local_family
    for nid, val in (
        (1, local_family),
        (2, style),
        (4, local_full),
        (16, local_family),
        (17, style),
    ):
        font["name"].setName(val, nid, 3, 1, r.local_lang_id)

    axis = font["fvar"].axes[0]
    axis.minValue = float(mi.axis[0])
    axis.defaultValue = float(mi.axis[1])
    axis.maxValue = float(mi.axis[2])
    instances: list[NamedInstance] = []
    for inst_spec in mi.instances:
        inst = NamedInstance()
        inst.coordinates = {"wght": float(inst_spec.value)}
        inst.flags = 0
        inst.subfamilyNameID = font["name"].addName(
            ("Italic" if inst_spec.name == "Regular" else f"{inst_spec.name} Italic")
            if italic
            else inst_spec.name,
            platforms=((3, 1, 0x0409),),
        )
        if italic:
            inst_ps = ps_name if inst_spec.name == "Regular" else f"{ps}-{inst_spec.name}Italic"
        else:
            inst_ps = ps if inst_spec.name == "Regular" else f"{ps}-{inst_spec.name}"
        inst.postscriptNameID = font["name"].addName(
            inst_ps, platforms=((3, 1, 0x0409),)
        )
        instances.append(inst)
    font["fvar"].instances = instances

    weight_values = [
        {"value": float(inst.value), "name": inst.name, "flags": 0}
        for inst in mi.instances
    ]
    axes = [
        {"tag": "wght", "name": "Weight", "values": weight_values},
        {
            "tag": "ital",
            "name": "Italic",
            "values": (
                [{"value": 1.0, "name": "Italic", "flags": 0}]
                if italic
                else [{"value": 0.0, "name": "Roman", "flags": 0x2}]
            ),
        },
    ]
    buildStatTable(font, axes)
    # 只保留 Windows Unicode 名称记录
    font["name"].names = [rec for rec in font["name"].names if rec.platformID == 3]
    return {"family": family, "ps": ps, "instances": len(instances)}


def build_mi_vf(
    input_path: Path,
    output_path: Path,
    *,
    region: str = "SC",
    spec: Spec | None = None,
) -> dict[str, Any]:
    spec = spec or load_spec()
    font = TTFont(input_path, recalcTimestamp=False)
    try:
        italic = _is_italic(font)
        # 必须在删除 avar 之前读取旧设计空间（支持坐标在旧 avar 之后的归一化空间）
        amap = AxisMap.build(font, spec.mi)
        if "avar" in font:
            del font["avar"]
        gvar_stats = _transform_gvar(font, amap)
        var_stats = {}
        for tag in ("GDEF", "HVAR", "MVAR"):
            if tag in font and hasattr(font[tag].table, "VarStore"):
                var_stats[tag] = _transform_varstore(font[tag].table.VarStore, amap)
        name_stats = _update_names_and_axes(font, region, spec, italic=italic)
        # 清理旧正常 VF 遗留的未被 fvar/STAT 引用的名字
        from .vf.names import prune_unreferenced_variable_names

        pruned = prune_unreferenced_variable_names(font)
        font.save(output_path, reorderTables=True)
    finally:
        font.close()
    return {
        "input": str(input_path),
        "output": str(output_path),
        "gvar": gvar_stats,
        "varstores": var_stats,
        "names": name_stats,
        "pruned": pruned,
    }
