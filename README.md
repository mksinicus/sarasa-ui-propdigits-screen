# Sarasa Ui PropDigits Screen

A vertical-metrics patch for [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/),
so that it lines up with Android's layout assumptions on phones. Glyph outlines, kerning, hinting and all
variable-font data are untouched — only eight metric fields and the name table change.

> [!CAUTION]
>
> - This build may not render well on macOS; macOS users should use the upstream
>   [Sarasa Gothic](https://github.com/be5invis/sarasa-gothic) or
>   [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/) instead.
> - Given how aggressively Android vendors are patching third-party font vulnerabilities, now and in
>   future releases, this build may lose its usefulness and stop being maintained. Please do not rely on it.

Chinese version: [README.zh.md](README.zh.md)

![Original vs patched](docs/preview.png)

## The problem

Android does not read one set of numbers, it reads two, and most fonts keep them in agreement:

| What | Fields | Who reads it | Controls |
| --- | --- | --- | --- |
| Line box / baseline | `hhea.ascender/descender/lineGap` (or `OS/2.sTypo*` when `USE_TYPO_METRICS` is set) | Minikin / FreeType layout | Line height, baseline offset |
| Ink box | `head.yMin / head.yMax` | Skia → `Paint.FontMetrics.top/bottom` | `includeFontPadding`, Compose line height, custom-drawn widgets |

`FontMetrics.top` is **not** the ascender: it is derived from `head.yMax`. With `includeFontPadding`
(the Android default) that box becomes extra padding inside the line. So a font can have a perfect
`hhea` and still sit visibly off-centre wherever `getFontMetrics()` is involved.

Measured in em units (UPM normalised):

| Font | hhea line height | head box | FontMetrics (top+bottom) |
| --- | --- | --- | --- |
| Roboto (Google Fonts VF) | 1.3188 | -0.271 / +1.056 | 1.327 |
| LXGW WenKai Screen (fixed reference) | 1.1719 | -0.310 / +1.108 | 1.418 |
| Sarasa Ui PropDigits SC (original) | 1.2100 | -0.549 / +1.323 | **1.872** |
| This build (all six variants) | 1.1720 | -0.319 / +1.108 | **1.427** |

Only three glyphs push the original box that far: `U+3031`, `U+3032` (vertical kana repeat marks) and one
unencoded glyph (gid 45802), all about 1.87 em tall. Every other glyph — Chinese, Latin, punctuation —
stays within -0.319 … +1.108 em, which is almost exactly what WenKai Screen declares. Roboto and WenKai
both declare a box equal to their real ink; Sarasa's was 0.445 em larger. The approach follows
[LXGW WenKai Screen](https://github.com/lxgw/LxgwWenKai-Screen), whose screen variant already
corrects the same box.

## What the patch changes

The patch is metric-only: outlines, kerning and hinting are untouched, so the typeface itself looks the
same — only the fields below change.

| Field | Before | After |
| --- | --- | --- |
| `hhea` 4/6/8 (asc/desc/gap) | 969 / -241 / 0 | **928 / -244 / 0** (1.172 em ≈ Roboto 1.171875) |
| `OS/2` 68/70/72 (typo) | 968 / -241 / 0 | **928 / -244 / 0** |
| `head` 38/42 (yMin/yMax) | -549 / +1323 | **-319 / +1108** |
| `head` 8 | — | checksum adjustment recomputed |
| `name` | `Sarasa Ui VF PD SC` | **`Sarasa Ui VF PD Screen SC`** |

`usWinAscent/Descent` are left alone (they only affect Windows GDI/Word); pass `--win-cover-ink` if you
need them to cover the ink box. The patch is byte-level: table directory, per-table checksums and
`head.checkSumAdjustment` are recomputed, everything else is copied verbatim.

## Variants

| Variant | Status | File |
| --- | --- | --- |
| SC / TC / HC / J / K / CL · variable (upright + italic) | ✅ released | `Sarasa-Ui-VF-PD-Screen-<variant>[wght].ttf`, `…-<variant>-Italic[wght].ttf` |

Six variants are built from the upstream variable fonts: 12 TTFs in total, upright and italic
for each. The patch itself is variant-agnostic — each build differs only in the family name
(see the table below):

| Variant | Family name | Code |
| --- | --- | --- |
| Simplified Chinese | `Sarasa Ui VF PD Screen SC` | SC |
| Traditional Chinese | `Sarasa Ui VF PD Screen TC` | TC |
| Hong Kong | `Sarasa Ui VF PD Screen HC` | HC |
| Japanese | `Sarasa Ui VF PD Screen J` | J |
| Korean | `Sarasa Ui VF PD Screen K` | K |
| Classical | `Sarasa Ui VF PD Screen CL` | CL |

Italic full names append ` Italic`; PostScript names replace spaces with hyphens and append `-Italic`.

## Install on Android

Your system may not offer a way to replace the main font; search online for a viable method. Family
names are `Sarasa Ui VF PD Screen <variant>` (e.g. `Sarasa Ui VF PD Screen SC`; italic full name
`Sarasa Ui VF PD Screen SC Italic`), so they sit next to the original in the font picker without
confusion. Clear the font cache and reboot afterwards; rolling back is just restoring the original file.

## Building from source

Requirements: [uv](https://docs.astral.sh/uv/), Python 3.11+ and [Nushell](https://www.nushell.sh/) (the build orchestrator is a `.nu` script, tested on nu 0.117). The interpreter is pinned in
`.python-version` and provisioned by uv; dependencies are declared in `pyproject.toml` and locked in
`uv.lock`. `scripts/patch_metrics.py` has **no third-party dependencies**; `scripts/verify.py` and
`scripts/preview.py` use fontTools and Pillow.

Download the upstream **VF** (variable-font) package — not the static ones — from the
[releases page](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/releases) and save it as
`assets/upstream.zip`, then build all six variants in one go:

```
uv sync
uv run python -m zipfile -e assets/upstream.zip assets/upstream
scripts/build_variants.nu assets/upstream --out out
```

`build_variants.nu` orchestrates the independent steps per variant
(`patch_metrics.py` -> `apply_variation_profile.py` -> `verify.py` -> `preview.py`), and
`merge_reports.py` merges the reports into `out/metrics-report.md`; `out/SHA256SUMS.txt` and
per-variant `out/preview-<variant>.png` are written as well. Packaging is a separate step:
run `uv run python scripts/package_variants.py assets/upstream --out out` to create `out/dist/`
with one zip per variant (`Sarasa-Ui-VF-PD-Screen-<variant>-TTF-<version>.zip`, containing the two
TTFs, that variant's report, preview, `SHA256SUMS.txt` and licenses) plus the all-variants combined
`Sarasa-Ui-VF-PD-Screen-TTF-<version>.zip`, where `<version>` comes from `pyproject.toml`. Use
`--variants SC,TC` to build a subset. Test builds use `--variants SC` only and are never packaged.

Single font / manual use:

```
uv run python scripts/patch_metrics.py <upstream dir> --out out --bbox ink \
    --sha256 --set-family "Sarasa Ui VF PD Screen SC"
uv run python scripts/verify.py <upstream dir> out --match=-SC --report out/metrics-report.md \
    --set-family "Sarasa Ui VF PD Screen SC"
uv run python scripts/preview.py <upstream dir> out --match=-SC --png out/preview.png
```

Useful flags: `--bbox ink|roboto|keep` (ink box, Roboto box, or leave `head` alone), `--rename-suffix`
(old style: append a suffix instead of setting a family), `--dry-run`, `--in-place`; verify/preview
also take `--match <substring>` to pair one variant out of a multi-variant directory.

## Repository layout

```
scripts/   patch_metrics.py (zero-dep patcher), verify.py, preview.py, build_variants.nu, package_variants.py
docs/      preview image
out/       built fonts + reports (git-ignored, see Releases)
assets/    reference fonts + upstream VF download (git-ignored)
pyproject.toml / uv.lock  uv project + locked dependencies
```

## License & credits

**Code in this repository** is MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Marcus K. Zhong (mksinicus).

**The fonts are SIL Open Font License 1.1.** The full license text, with every upstream copyright line,
is included verbatim as [LICENSE-Sarasa](LICENSE-Sarasa).

- Direct upstream: [Mr-Drinking/Sarasa-Ui-PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/)
- Further upstream: [Sarasa Gothic](https://github.com/be5invis/sarasa-gothic) (Renzhi Li / Belleve Invis),
  Source Han Sans (Adobe, Reserved Font Name 'Source'), Inter, Google, Shanggu glyphs — see the copyright
  block at the top of `LICENSE-Sarasa`.

**What we changed:** metric fields in `hhea`, `OS/2` and `head`, plus the `name` table. No outlines are
modified. The family is renamed to `Sarasa Ui VF PD Screen SC`, following the OFL reserved-name rule and
keeping these builds distinguishable from upstream. This is an unofficial build, not affiliated with or
endorsed by any upstream author.

The fonts in `assets/` (Roboto, LXGW WenKai Screen) are reference material for `verify.py` only; they are
not distributed with this repository and remain under their own upstream licenses.
