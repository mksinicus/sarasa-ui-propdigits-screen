"""Merge upright and italic Sarasa Ui PropDigits VFs into one wght+ital VF.

Inputs must preserve distinct glyph names (for example, build outputs whose
`post` table is format 2.0). The merged VF uses a second axis `ital` with
range 0..1, default 0. Shifted glyphs are selected with an `rvrn` lookup
controlled by GSUB FeatureVariations; GPOS and other GSUB features switch to
the italic-side lookups at ital > 0.
"""
from __future__ import annotations

import copy
import time
from pathlib import Path

from fontTools.misc.fixedTools import floatToFixedToFloat, otRound
from fontTools.otlLib.builder import buildSingleSubstSubtable, buildStatTable
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.ttLib.tables._f_v_a_r import NamedInstance
from fontTools.varLib.featureVars import (
    ShifterVisitor,
    buildConditionTable,
    buildFeatureRecord,
    buildFeatureTableSubstitutionRecord,
    buildFeatureVariationRecord,
    buildFeatureVariations,
    sortFeatureList,
)
from fontTools.varLib.hvar import add_HVAR

ITAL = "ital"
ITAL_FULL = (0.0, 1.0, 1.0)


def _norm_triple(triple):
    return tuple(floatToFixedToFloat(float(v), 14) for v in triple)


def _support_key(tv):
    return tuple(sorted((axis, _norm_triple(rng)) for axis, rng in tv.axes.items()))


def _glyph_topo(font, name):
    g = font["glyf"][name]
    if g.isComposite():
        comps = []
        for c in g.components:
            comps.append((c.glyphName, getattr(c, "transform", None), getattr(c, "flags", 0)))
        return ("C", tuple(comps))
    if g.numberOfContours == 0:
        return ("E",)
    coords, endPts, flags = g.getCoordinates(font["glyf"])
    counts = []
    prev = -1
    for e in endPts:
        counts.append(e - prev)
        prev = e
    return ("S", tuple(counts), bytes(flags))


def _glyph_compat(u, i, u_name, i_name):
    tu = _glyph_topo(u, u_name)
    ti = _glyph_topo(i, i_name)
    if tu[0] != ti[0]:
        return False
    if tu[0] == "C":
        if len(tu[1]) != len(ti[1]):
            return False
        return all(a == b for a, b in zip(tu[1], ti[1]))
    if tu[0] == "E":
        return True
    return tu[1] == ti[1] and tu[2] == ti[2]


def plan_glyphs(u, i):
    u_order = list(u.getGlyphOrder())
    i_order = list(i.getGlyphOrder())
    u_set = set(u_order)
    i_set = set(i_order)
    name_like = sum(1 for g in u_order if g.startswith("glyph") and g[5:].isdigit())
    if name_like > len(u_order) * 0.5:
        raise ValueError("输入 VF 缺少内部字形名（post 3?）；请使用保留字形名的构建输出")
    shared = u_set & i_set
    compat = {}
    for name in u_order:
        if name in i_set:
            compat[name] = _glyph_compat(u, i, name, name)
    used = set(u_order) | set(i_order)
    i_map = {}
    duplicates = []
    for name in i_order:
        if name not in u_set:
            i_map[name] = name
        elif compat.get(name):
            i_map[name] = name
        else:
            base = f"I.{name}"
            cand = base
            n = 1
            while cand in used:
                cand = f"{base}#{n}"
                n += 1
            used.add(cand)
            i_map[name] = cand
            duplicates.append((name, cand))
    merged_order = list(u_order)
    seen = set(merged_order)
    appended = []
    for name in i_order:
        m = i_map[name]
        if m not in seen:
            merged_order.append(m)
            seen.add(m)
            appended.append((name, m))
    info = {
        "u_glyphs": len(u_order),
        "i_glyphs": len(i_order),
        "shared": len(shared),
        "compatible_shared": sum(1 for n in shared if compat.get(n)),
        "duplicate_shared": len(duplicates),
        "u_only": len(u_set - i_set),
        "i_only": len(i_set - u_set),
        "merged_glyphs": len(merged_order),
        "appended": len(appended),
    }
    return {
        "u_order": u_order,
        "i_order": i_order,
        "merged_order": merged_order,
        "i_map": i_map,
        "compat": compat,
        "duplicates": duplicates,
        "appended": appended,
        "info": info,
    }


def _copy_glyph_into(font, src_font, src_name, dst_name, i_map, glyf_dst, glyf_src):
    g = glyf_src[src_name]
    g.expand(glyf_src)
    ng = copy.deepcopy(g)
    if ng.isComposite():
        for comp in ng.components:
            comp.glyphName = i_map.get(comp.glyphName, comp.glyphName)
    if hasattr(ng, "data"):
        ng.data = None
    glyf_dst.glyphs[dst_name] = ng
    font["hmtx"].metrics[dst_name] = src_font["hmtx"].metrics[src_name]
    if "vmtx" in font and "vmtx" in src_font and src_name in src_font["vmtx"].metrics:
        font["vmtx"].metrics[dst_name] = src_font["vmtx"].metrics[src_name]


def _expand_tuple(font, gname, coords, ends, tv):
    v = copy.deepcopy(tv)
    if v.coordinates and any(p is None for p in v.coordinates):
        v.calcInferredDeltas(coords, ends)
        v.roundDeltas()
    return [(int(otRound(x)), int(otRound(y))) for x, y in v.coordinates]


def _group_tuples(font, gname, coords, ends):
    groups = {}
    for tv in font["gvar"].variations.get(gname, []):
        key = _support_key(tv)
        deltas = _expand_tuple(font, gname, coords, ends, tv)
        if key not in groups:
            groups[key] = [[d[0], d[1]] for d in deltas]
        else:
            acc = groups[key]
            for idx, (dx, dy) in enumerate(deltas):
                acc[idx][0] += dx
                acc[idx][1] += dy
    return groups


def _coords_for(font, gname):
    coords, controls = font["glyf"]._getCoordinatesAndControls(
        gname, font["hmtx"].metrics, font["vmtx"].metrics if "vmtx" in font else None
    )
    ends = controls.endPts if controls.numberOfContours >= 1 else list(range(len(controls.endPts)))
    return [(int(otRound(x)), int(otRound(y))) for x, y in coords], ends


def merge_glyphs_and_gvar(font, u, i, plan):
    glyf = font["glyf"]
    # append I-only / incompatible italic copies
    for src_name, dst_name in plan["appended"]:
        _copy_glyph_into(font, i, src_name, dst_name, plan["i_map"], glyf, i["glyf"])
    order = plan["merged_order"]
    font.setGlyphOrder(order)
    glyf.glyphOrder = list(order)
    font["maxp"].numGlyphs = len(order)
    gvar = font["gvar"]
    old_vars = gvar.variations
    new_vars = {}
    u_order = plan["u_order"]
    # U-only/kept base tuples
    for name in u_order:
        if plan["compat"].get(name):
            continue
        if name in old_vars:
            new_vars[name] = copy.deepcopy(old_vars[name])
    # shared compatible glyphs: upright wght tuples + ital ramp per support
    for name in u_order:
        if name not in plan["compat"] or plan["compat"][name] is False:
            continue
        uc, uends = _coords_for(u, name)
        ic, iends = _coords_for(i, name)
        if len(uc) != len(ic):
            raise ValueError(f"兼容字形坐标长度不一致：{name}")
        ug = _group_tuples(u, name, uc, uends)
        ig = _group_tuples(i, name, ic, iends)
        out = []
        for key in sorted(set(ug) | set(ig)):
            ud = ug.get(key)
            idl = ig.get(key)
            axes = dict(key)
            if ud is not None and any(x or y for x, y in ud):
                out.append(TupleVariation(copy.deepcopy(axes), [(x, y) for x, y in ud]))
            n = len(uc)
            if ud is None:
                ramp = idl
            elif idl is None:
                ramp = [[-x, -y] for x, y in ud]
            else:
                ramp = [[idl[k][0] - ud[k][0], idl[k][1] - ud[k][1]] for k in range(n)]
            if any(x or y for x, y in ramp):
                axes2 = dict(axes)
                axes2[ITAL] = ITAL_FULL
                out.append(TupleVariation(copy.deepcopy(axes2), [(x, y) for x, y in ramp]))
        base = [[ic[k][0] - uc[k][0], ic[k][1] - uc[k][1]] for k in range(len(uc))]
        if any(x or y for x, y in base):
            out.append(TupleVariation({ITAL: ITAL_FULL}, [(x, y) for x, y in base]))
        new_vars[name] = out
    # I appended glyphs (including duplicates and I-only)
    for src_name, dst_name in plan["appended"]:
        if src_name in i["gvar"].variations:
            new_vars[dst_name] = copy.deepcopy(i["gvar"].variations[src_name])
    gvar.variations = new_vars


def _add_axis_to_region(region, axis_index=1):
    while len(region.VarRegionAxis) <= axis_index:
        ax = type(region.VarRegionAxis[0])()
        ax.StartCoord = 0.0
        ax.PeakCoord = 0.0
        ax.EndCoord = 0.0
        region.VarRegionAxis.append(ax)


def _region_triple(region):
    ax = region.VarRegionAxis[0]
    return (float(ax.StartCoord), float(ax.PeakCoord), float(ax.EndCoord))


def merge_gdef(font, u, i, plan):
    gdef_u = font["GDEF"].table
    gdef_i = i["GDEF"].table
    gdef_u.ensureDecompiled(recurse=True)
    gdef_i.ensureDecompiled(recurse=True)
    i_map = plan["i_map"]

    def merge_classdefs(du, di):
        if du is None and di is None:
            return None
        if du is None:
            du = type(di)()
            du.classDefs = {}
        if di is not None:
            for gname, cls in di.classDefs.items():
                mg = i_map.get(gname, gname)
                if mg in du.classDefs and du.classDefs[mg] != cls:
                    raise ValueError(f"GDEF class mismatch for {gname}: {du.classDefs[mg]} vs {cls}")
                du.classDefs[mg] = cls
        return du

    gdef_u.GlyphClassDef = merge_classdefs(gdef_u.GlyphClassDef, gdef_i.GlyphClassDef)
    gdef_u.MarkAttachClassDef = merge_classdefs(gdef_u.MarkAttachClassDef, gdef_i.MarkAttachClassDef)
    if gdef_i.MarkGlyphSetsDef is not None:
        index = {g: i for i, g in enumerate(plan["merged_order"])}
        if gdef_u.MarkGlyphSetsDef is None:
            gdef_u.MarkGlyphSetsDef = gdef_i.MarkGlyphSetsDef
            for cov in gdef_u.MarkGlyphSetsDef.Coverage:
                cov.glyphs = sorted({i_map.get(g, g) for g in cov.glyphs}, key=index.__getitem__)
        else:
            mu = gdef_u.MarkGlyphSetsDef
            mi = gdef_i.MarkGlyphSetsDef
            if len(mu.Coverage) != len(mi.Coverage):
                raise ValueError("GDEF MarkGlyphSets 数量不一致")
            for cu, ci in zip(mu.Coverage, mi.Coverage):
                merged = set(cu.glyphs) | {i_map.get(g, g) for g in ci.glyphs}
                cu.glyphs = sorted(merged, key=index.__getitem__)
    # VarStore: keep U VarData at same outer indices; append I VarData with region union.
    vs_u = gdef_u.VarStore
    vs_i = gdef_i.VarStore
    regions = []
    reg_map_u = {}
    reg_map_i = {}
    for idx, reg in enumerate(vs_u.VarRegionList.Region):
        triple = _region_triple(reg)
        if triple not in regions:
            regions.append(triple)
        reg_map_u[idx] = regions.index(triple)
    for idx, reg in enumerate(vs_i.VarRegionList.Region):
        triple = _region_triple(reg)
        if triple not in regions:
            regions.append(triple)
        reg_map_i[idx] = regions.index(triple)
    template = vs_u.VarRegionList.Region[0]
    new_regions = []
    for triple in regions:
        reg = type(template)()
        reg.VarRegionAxis = []
        ax = type(template.VarRegionAxis[0])()
        ax.StartCoord, ax.PeakCoord, ax.EndCoord = triple
        reg.VarRegionAxis.append(ax)
        ax2 = type(template.VarRegionAxis[0])()
        ax2.StartCoord = ax2.PeakCoord = ax2.EndCoord = 0.0
        reg.VarRegionAxis.append(ax2)
        new_regions.append(reg)
    new_var_datas = []
    for vd in list(vs_u.VarData):
        vd.VarRegionIndex = [reg_map_u[x] for x in vd.VarRegionIndex]
        new_var_datas.append(vd)
    offset = len(new_var_datas)
    for vd in vs_i.VarData:
        nvd = copy.deepcopy(vd)
        nvd.VarRegionIndex = [reg_map_i[x] for x in nvd.VarRegionIndex]
        new_var_datas.append(nvd)
    vs_u.Format = 1
    vs_u.VarRegionList.Region = new_regions
    if hasattr(vs_u.VarRegionList, "RegionCount"):
        vs_u.VarRegionList.RegionCount = len(new_regions)
    vs_u.VarData = new_var_datas
    if hasattr(vs_u, "VarDataCount"):
        vs_u.VarDataCount = len(new_var_datas)
    return offset


def _remap_ot(obj, glyph_map, lookup_offset=0, var_outer_offset=0, seen=None):
    if seen is None:
        seen = set()
    if isinstance(obj, str):
        return glyph_map.get(obj, obj)
    if isinstance(obj, (int, float, bool, type(None), bytes)):
        return obj
    oid = id(obj)
    if oid in seen:
        return obj
    if isinstance(obj, list):
        seen.add(oid)
        for idx, v in enumerate(obj):
            obj[idx] = _remap_ot(v, glyph_map, lookup_offset, var_outer_offset, seen)
        return obj
    if isinstance(obj, tuple):
        return tuple(_remap_ot(v, glyph_map, lookup_offset, var_outer_offset, seen) for v in obj)
    if isinstance(obj, dict):
        seen.add(oid)
        new = {}
        for k, v in obj.items():
            nk = glyph_map.get(k, k) if isinstance(k, str) else k
            new[nk] = _remap_ot(v, glyph_map, lookup_offset, var_outer_offset, seen)
        return new
    if hasattr(obj, "__dict__"):
        seen.add(oid)
        if isinstance(obj, ot.Device) and getattr(obj, "DeltaFormat", 0) == 0x8000 and var_outer_offset:
            obj.StartSize = int(obj.StartSize) + int(var_outer_offset)
        if lookup_offset and hasattr(obj, "LookupListIndex"):
            obj.LookupListIndex = int(obj.LookupListIndex) + lookup_offset
        for k, v in list(obj.__dict__.items()):
            setattr(obj, k, _remap_ot(v, glyph_map, lookup_offset, var_outer_offset, seen))
        return obj
    return obj


def _deep_remap(obj, glyph_map, lookup_offset=0, var_outer_offset=0):
    return _remap_ot(copy.deepcopy(obj), glyph_map, lookup_offset, var_outer_offset, set())


def _sort_coverages(font, glyph_index):
    """Sort all layout Coverage tables by merged GID, reordering parallel arrays.

    Italic lookups are remapped into the merged glyph order. Shared glyphs keep
    their upright GIDs while duplicate/italic-only glyphs are appended, so an
    italic Coverage list is generally not monotonic. HarfBuzz binary-searches
    Coverage, so the glyph list and arrays indexed by coverage order must move
    together.
    """

    def perm_for(cov):
        glyphs = cov.glyphs
        perm = sorted(range(len(glyphs)), key=lambda i: glyph_index[glyphs[i]])
        if any(perm[i] != i for i in range(len(perm))):
            cov.glyphs = [glyphs[i] for i in perm]
            return perm
        return None

    def apply(cov, parallel=None):
        if cov is None:
            return
        perm = perm_for(cov)
        if perm is not None and parallel is not None and len(parallel) == len(perm):
            parallel[:] = [parallel[i] for i in perm]

    def sort_records_by_glyph(records, attr):
        if records and hasattr(records[0], attr):
            records.sort(key=lambda r: glyph_index[getattr(r, attr)])

    def sort_subtable(st, lookup_type):
        if lookup_type in (7, 9) and hasattr(st, "ExtSubTable"):
            sort_subtable(st.ExtSubTable, st.ExtensionLookupType)
            return
        name = type(st).__name__
        fmt = getattr(st, "Format", None)
        if name.endswith("ContextSubst") or name.endswith("ContextPos"):
            if name.startswith("Chain"):
                if fmt == 3:
                    for lst in (st.BacktrackCoverage, st.InputCoverage, st.LookAheadCoverage):
                        for cov in lst or []:
                            apply(cov)
                elif fmt == 1:
                    apply(st.Coverage, getattr(st, "ChainSubRuleSet", None))
                elif fmt == 2:
                    apply(st.Coverage)
            else:
                if fmt == 3:
                    for cov in st.Coverage or []:
                        apply(cov)
                elif fmt == 1:
                    apply(st.Coverage, getattr(st, "SubRuleSet", None))
                elif fmt == 2:
                    apply(st.Coverage)
            return
        if name == "SingleSubst":
            return
        if name in ("MultipleSubst", "AlternateSubst", "LigatureSubst"):
            return
        if name == "ReverseChainSingleSubst":
            apply(st.Coverage, st.Substitute)
            for cov in st.BacktrackCoverage or []:
                apply(cov)
            for cov in st.LookAheadCoverage or []:
                apply(cov)
            return
        if name == "SinglePos":
            if fmt == 2:
                apply(st.Coverage, st.Value)
            else:
                apply(st.Coverage)
            return
        if name == "PairPos":
            if fmt == 1:
                apply(st.Coverage, st.PairSet)
                for ps in st.PairSet or []:
                    sort_records_by_glyph(ps.PairValueRecord, "SecondGlyph")
            else:
                apply(st.Coverage)
            return
        if name == "CursivePos":
            apply(st.Coverage, st.EntryExitRecord)
            return
        if name == "MarkBasePos":
            apply(st.MarkCoverage, st.MarkArray.MarkRecord)
            apply(st.BaseCoverage, st.BaseArray.BaseRecord)
            return
        if name == "MarkLigPos":
            apply(st.MarkCoverage, st.MarkArray.MarkRecord)
            apply(st.LigatureCoverage, st.LigatureArray.LigatureAttach)
            return
        if name == "MarkMarkPos":
            apply(st.Mark1Coverage, st.Mark1Array.MarkRecord)
            apply(st.Mark2Coverage, st.Mark2Array.Mark2Record)
            return
        raise ValueError(f"unhandled lookup subtable type for coverage sorting: {name} fmt={fmt}")

    for tag in ("GSUB", "GPOS"):
        if tag not in font:
            continue
        table = font[tag].table
        table.ensureDecompiled(recurse=True)
        for lookup in table.LookupList.Lookup:
            for st in lookup.SubTable:
                sort_subtable(st, lookup.LookupType)


def _append_feature_index(langsys, feature_index):
    if feature_index not in langsys.FeatureIndex:
        langsys.FeatureIndex.append(feature_index)
        langsys.FeatureIndex.sort()
        langsys.FeatureCount = len(langsys.FeatureIndex)


def register_rvrn_required(font):
    """Make rvrn (lookup 0) the required feature of every LanguageSystem."""
    gsub = font["GSUB"].table
    rvrn_index = next(
        i for i, rec in enumerate(gsub.FeatureList.FeatureRecord) if rec.FeatureTag == "rvrn"
    )

    def register(langsys):
        if getattr(langsys, "ReqFeatureIndex", 0xFFFF) in (None, 0xFFFF):
            langsys.ReqFeatureIndex = rvrn_index
        else:
            _append_feature_index(langsys, rvrn_index)

    for script_rec in gsub.ScriptList.ScriptRecord:
        script = script_rec.Script
        if script.DefaultLangSys is not None:
            register(script.DefaultLangSys)
        for lang in script.LangSysRecord:
            register(lang.LangSys)


def _align_features(u_feats, i_feats):
    mapping = {}
    j = 0
    for ui, ur in enumerate(u_feats):
        if j < len(i_feats) and i_feats[j].FeatureTag == ur.FeatureTag:
            mapping[ui] = j
            j += 1
        else:
            mapping[ui] = None
    if j != len(i_feats):
        utags = [r.FeatureTag for r in u_feats]
        itags = [r.FeatureTag for r in i_feats]
        raise ValueError(f"GSUB/GPOS features mismatch U={utags} I={itags}")
    return mapping


def build_feature_variations(font, axis_index, entries):
    cond_min = floatToFixedToFloat(1 / 16384.0, 14)
    cond = buildConditionTable(axis_index, cond_min, 1.0)
    records = [buildFeatureTableSubstitutionRecord(fi, lks) for fi, lks in entries]
    return buildFeatureVariations([buildFeatureVariationRecord([cond], records)])


def merge_gsub(font, u, i, plan, u_lookups_count, i_lookups_count):
    gsub_u = font["GSUB"].table
    gsub_i = i["GSUB"].table
    gsub_u.ensureDecompiled(recurse=True)
    gsub_i.ensureDecompiled(recurse=True)
    u_feats = list(gsub_u.FeatureList.FeatureRecord)
    i_feats = list(gsub_i.FeatureList.FeatureRecord)
    feat_map = _align_features(u_feats, i_feats)
    pairs = {uname: icopy for uname, icopy in plan["duplicates"]}
    rvrn_lookup = ot.Lookup()
    rvrn_lookup.LookupType = 1
    rvrn_lookup.LookupFlag = 0
    rvrn_lookup.SubTable = [buildSingleSubstSubtable(pairs)] if pairs else []
    rvrn_lookup.SubTableCount = len(rvrn_lookup.SubTable)
    ShifterVisitor(1).visit(gsub_u.FeatureList.FeatureRecord)
    ShifterVisitor(1).visit(gsub_u.LookupList.Lookup)
    off_i = 1 + len(gsub_u.LookupList.Lookup)
    i_lookups = _deep_remap(list(gsub_i.LookupList.Lookup), plan["i_map"], lookup_offset=off_i)
    gsub_u.LookupList.Lookup = [rvrn_lookup] + list(gsub_u.LookupList.Lookup) + list(i_lookups)
    gsub_u.LookupList.LookupCount = len(gsub_u.LookupList.Lookup)
    rvrn_feat = buildFeatureRecord("rvrn", [])
    gsub_u.FeatureList.FeatureRecord.append(rvrn_feat)
    gsub_u.FeatureList.FeatureCount = len(gsub_u.FeatureList.FeatureRecord)
    sortFeatureList(gsub_u)
    entries = []
    for new_idx, rec in enumerate(gsub_u.FeatureList.FeatureRecord):
        if rec is rvrn_feat:
            entries.append((new_idx, [0]))
            continue
        old_idx = next(idx for idx, old in enumerate(u_feats) if old is rec)
        ii = feat_map.get(old_idx)
        if ii is None:
            entries.append((new_idx, []))
        else:
            lks = [off_i + int(x) for x in i_feats[ii].Feature.LookupListIndex]
            entries.append((new_idx, lks))
    gsub_u.FeatureVariations = build_feature_variations(font, 1, entries)
    gsub_u.Version = 0x00010001
    return {
        "lookups_u": u_lookups_count,
        "lookups_i": i_lookups_count,
        "rvrn_pairs": len(pairs),
        "feature_variations": len(entries),
    }


def merge_gpos(font, u, i, plan, gdef_outer_offset, u_lookups_count, i_lookups_count):
    gpos_u = font["GPOS"].table
    gpos_i = i["GPOS"].table
    gpos_u.ensureDecompiled(recurse=True)
    gpos_i.ensureDecompiled(recurse=True)
    u_feats = list(gpos_u.FeatureList.FeatureRecord)
    i_feats = list(gpos_i.FeatureList.FeatureRecord)
    feat_map = _align_features(u_feats, i_feats)
    off_i = len(gpos_u.LookupList.Lookup)
    i_lookups = _deep_remap(
        list(gpos_i.LookupList.Lookup),
        plan["i_map"],
        lookup_offset=off_i,
        var_outer_offset=gdef_outer_offset,
    )
    gpos_u.LookupList.Lookup = list(gpos_u.LookupList.Lookup) + list(i_lookups)
    gpos_u.LookupList.LookupCount = len(gpos_u.LookupList.Lookup)
    entries = []
    for ui, rec in enumerate(u_feats):
        ii = feat_map.get(ui)
        if ii is None:
            entries.append((ui, []))
        else:
            lks = [off_i + int(x) for x in i_feats[ii].Feature.LookupListIndex]
            entries.append((ui, lks))
    gpos_u.FeatureVariations = build_feature_variations(font, 1, entries)
    gpos_u.Version = 0x00010001
    return {
        "lookups_u": u_lookups_count,
        "lookups_i": i_lookups_count,
        "feature_variations": len(entries),
    }


def merge_mvar(font, u, i):
    if "MVAR" not in font:
        return
    mvar = font["MVAR"].table
    for region in mvar.VarStore.VarRegionList.Region:
        _add_axis_to_region(region, 1)


def _set_name(font, nid, val):
    from .vf.names import set_name_record

    set_name_record(font, nid, val)


def apply_metadata(font, u, i, plan, *, mi=False, region="SC", spec=None):
    from .spec import opentype_version
    from .vf.names import prune_unreferenced_variable_names, remove_mac_name_records

    name = font["name"]
    u_name = u["name"]
    i_name = i["name"]
    u_inst = []
    for inst in u["fvar"].instances:
        u_inst.append(
            (
                float(inst.coordinates["wght"]),
                u_name.getDebugName(inst.subfamilyNameID),
                u_name.getDebugName(inst.postscriptNameID),
            )
        )
    i_inst = []
    for inst in i["fvar"].instances:
        i_inst.append(
            (
                float(inst.coordinates["wght"]),
                i_name.getDebugName(inst.subfamilyNameID),
                i_name.getDebugName(inst.postscriptNameID),
            )
        )
    wght_axis = font["fvar"].axes[0]
    if mi:
        wght_axis.minValue = float(spec.mi.axis[0])
        wght_axis.defaultValue = float(spec.mi.axis[1])
        wght_axis.maxValue = float(spec.mi.axis[2])
    ital_axis = type(wght_axis)()
    ital_axis.axisTag = ITAL
    ital_axis.minValue = 0.0
    ital_axis.defaultValue = 0.0
    ital_axis.maxValue = 1.0
    ital_axis.flags = 0
    ital_axis.axisNameID = name.addName("Italic", platforms=((3, 1, 0x0409),))
    font["fvar"].axes = [wght_axis, ital_axis]
    font["fvar"].axisCount = 2

    r = spec.region(region)
    if mi:
        family = spec.mi_family(region)
        local_family = spec.mi_family_local(region)
        ps = spec.mi_ps_family(region)
        var_ps_prefix = "".join(ch for ch in ps if ch.isascii() and ch.isalnum())
        ver_str = (
            f"Version {opentype_version(spec.version)}; project {spec.version}; "
            f"{Path(r.source_han_vf).stem} + Inter VF; PD Mi"
        )
        for nid, val in (
            (1, family),
            (2, "Regular"),
            (4, family),
            (5, ver_str),
            (6, ps),
            (16, family),
            (17, "Regular"),
            (25, var_ps_prefix),
        ):
            _set_name(font, nid, val)
        name.setName(f"{ps};{spec.version}", 3, 3, 1, 0x0409)
        for nid, val in (
            (1, local_family),
            (2, "Regular"),
            (4, local_family),
            (16, local_family),
            (17, "Regular"),
        ):
            name.setName(val, nid, 3, 1, r.local_lang_id)

    instances = []
    if mi:
        entries = []
        for inst_spec in spec.mi.instances:
            w = float(inst_spec.value)
            up_sub = inst_spec.name
            up_ps = ps if inst_spec.name == "Regular" else f"{ps}-{inst_spec.name}"
            it_sub = "Italic" if inst_spec.name == "Regular" else f"{inst_spec.name} Italic"
            it_ps = f"{ps}-Italic" if inst_spec.name == "Regular" else f"{ps}-{inst_spec.name}Italic"
            entries.append((w, 0.0, up_sub, up_ps))
            entries.append((w, 1.0, it_sub, it_ps))
    else:
        entries = [(w, 0.0, sub, psn) for w, sub, psn in u_inst]
        entries.extend((w, 1.0, sub, psn) for w, sub, psn in i_inst)
    entries.sort(key=lambda x: (x[0], x[1]))
    for w, ital, sub, psn in entries:
        inst = NamedInstance()
        inst.coordinates = {"wght": w, ITAL: ital}
        inst.flags = 0
        inst.subfamilyNameID = name.addName(sub, platforms=((3, 1, 0x0409),))
        inst.postscriptNameID = name.addName(psn, platforms=((3, 1, 0x0409),))
        instances.append(inst)
    font["fvar"].instances = instances

    if mi:
        if "avar" in font:
            del font["avar"]
    elif "avar" in font:
        font["avar"].segments[ITAL] = {-1.0: -1.0, 0.0: 0.0, 1.0: 1.0}

    if mi:
        weight_values = [
            {"value": float(inst.value), "name": inst.name, "flags": 0}
            for inst in spec.mi.instances
        ]
    else:
        weight_values = [
            {
                "nominalValue": w.value,
                "rangeMinValue": w.range_min,
                "rangeMaxValue": w.range_max,
                "name": w.name,
                "flags": w.flags,
            }
            for w in spec.weights
        ]
    ital_values = [
        {"value": 0.0, "name": "Roman", **({} if mi else {"linkedValue": 1.0}), "flags": 0x2},
        {"value": 1.0, "name": "Italic", "flags": 0},
    ]
    buildStatTable(
        font,
        [
            {"tag": "wght", "name": "Weight", "values": weight_values},
            {"tag": ITAL, "name": "Italic", "values": ital_values},
        ],
    )
    remove_mac_name_records(font)

    # default upright style bits
    font["post"].italicAngle = 0.0
    font["post"].formatType = 3.0
    font["post"].extraNames = []
    font["post"].mapping = {}
    font["head"].macStyle &= ~0b11
    font["OS/2"].fsSelection |= 1 << 7
    font["OS/2"].fsSelection &= ~((1 << 0) | (1 << 5))
    font["OS/2"].fsSelection |= 1 << 6
    font["hhea"].caretSlopeRise = 1000
    font["hhea"].caretSlopeRun = 0
    font["hhea"].caretOffset = 0
    font["OS/2"].usWeightClass = 400

    prune_unreferenced_variable_names(font)
    return {"instances": len(instances)}


def finalize_tables(font, plan, *, mi=False, region="SC", spec=None):
    from .vf.metrics import recalculate_head_bounds_and_lsb
    from .vf.variations import merge_same_support_gvar_tuples, reoptimize_gvar_iup

    merge_same_support_gvar_tuples(font)
    reoptimize_gvar_iup(font, tolerance=0.0)
    if "HVAR" in font:
        del font["HVAR"]
    for gname in font.getGlyphOrder():
        font["gvar"].variations.setdefault(gname, [])
    add_HVAR(font)
    recalculate_head_bounds_and_lsb(font)
    font["maxp"].recalc(font)
    return {}


def merge_ital_vfs(
    upright_path,
    italic_path,
    out_path,
    *,
    mi=False,
    region="SC",
    spec=None,
):
    from .spec import load_spec

    spec = spec or load_spec()
    t0 = time.perf_counter()
    u = TTFont(str(upright_path))
    i = TTFont(str(italic_path))
    try:
        # Decompile all tables while both fonts still have their original glyph
        # orders (gvar decompile asserts against maxp glyph count / glyph order).
        for tag in list(u.keys()):
            u[tag]
        for tag in list(i.keys()):
            i[tag]
        plan = plan_glyphs(u, i)
        font = u
        merge_glyphs_and_gvar(font, u, i, plan)
        outer_offset = merge_gdef(font, u, i, plan)
        meta = apply_metadata(font, u, i, plan, mi=mi, region=region, spec=spec)
        u_lookups = len(u["GSUB"].table.LookupList.Lookup)
        i_lookups = len(i["GSUB"].table.LookupList.Lookup)
        gsub_stats = merge_gsub(font, u, i, plan, u_lookups, i_lookups)
        register_rvrn_required(font)
        u_gpos = len(u["GPOS"].table.LookupList.Lookup)
        i_gpos = len(i["GPOS"].table.LookupList.Lookup)
        gpos_stats = merge_gpos(font, u, i, plan, outer_offset, u_gpos, i_gpos)
        _sort_coverages(font, {n: idx for idx, n in enumerate(plan["merged_order"])})
        merge_mvar(font, u, i)
        fin = finalize_tables(font, plan, mi=mi, region=region, spec=spec)
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        font.save(str(out_path), reorderTables=True)
        stats = {
            "input_u": str(upright_path),
            "input_i": str(italic_path),
            "output": str(out_path),
            "size_bytes": out_path.stat().st_size,
            "elapsed_sec": round(time.perf_counter() - t0, 2),
            "plan": plan["info"],
            "gdef_outer_offset": outer_offset,
            "gsub": gsub_stats,
            "gpos": gpos_stats,
            "meta": meta,
            "final": fin,
        }
        return stats
    finally:
        u.close()
        i.close()


def main():
    raise SystemExit("use `python -m sarasa_pd ital`")
