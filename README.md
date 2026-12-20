# Sarasa Ui PropDigits Screen

Android screen builds of [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/).

Font generation lives in the vendored fork at
[`vendor/Sarasa-Ui-PropDigits`](vendor/Sarasa-Ui-PropDigits/) (upstream 1.0.44). This repository
adds the `Screen` finishing step — tightening `head.yMin/yMax` to the real ink box and setting
the family name — and packages the results. `hhea`, `OS/2` typo and `usWin` metrics are left at
their upstream values. The `head` ink-box approach follows
[LXGW WenKai Screen](https://github.com/lxgw/LxgwWenKai-Screen), whose screen variant corrects the
same box.

> [!CAUTION]
>
> - May render poorly on macOS; use upstream [Sarasa Gothic](https://github.com/be5invis/sarasa-gothic)
>   or [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/) there.
> - Given how aggressively Android vendors patch third-party font vulnerabilities, this build may
>   lose usefulness and stop being maintained. Do not rely on it.

中文版：[README.zh.md](README.zh.md)

## 1.0.44 builds (all regions)

`{R}` is one of `SC`, `TC`, `HC`, `J`, `K`, `CL`.

| Variant | Single-axis upright / italic | Dual-axis |
| --- | --- | --- |
| Normal Screen | `Sarasa-Ui-VF-PD-Screen-{R}[wght].ttf` / `…-{R}-Italic[wght].ttf` | `Sarasa-Ui-VF-PD-Screen-{R}[wght,ital].ttf` |
| Mi-Screen | `Sarasa-Ui-VF-PD-Mi-Screen-{R}[wght].ttf` / `…-{R}-Italic[wght].ttf` | `Sarasa-Ui-VF-PD-Mi-Screen-{R}[wght,ital].ttf` |

Family names are `Sarasa Ui VF PD Screen {R}` and `Sarasa Ui VF PD Mi Screen {R}`. The normal
variant uses upstream `wght` 200–900; the Mi variant maps `wght` 150–700 to upstream Sarasa
weights based on the `wght` axis of MiSansVF, which is also the origin of the “Mi-Screen” name;
the dual-axis files add an `ital` 0–1 axis. Outputs are in `out/` (ignored by git).
These builds have only been tested on Xiaomi HyperOS, not on other Android variants.

Packages are in `out/dist/`, four per region:

- `Sarasa-Ui-VF-PD-Screen-{R}-TTF-1.0.44.zip` — normal upright + italic
- `Sarasa-Ui-VF-PD-Screen-{R}-2in1-TTF-1.0.44.zip` — normal dual-axis only
- `Sarasa-Ui-VF-PD-Mi-Screen-{R}-TTF-1.0.44.zip` — Mi upright + italic
- `Sarasa-Ui-VF-PD-Mi-Screen-{R}-2in1-TTF-1.0.44.zip` — Mi dual-axis only

## Layout

```
vendor/Sarasa-Ui-PropDigits/  font source + Mi / ital builders (subtree)
scripts/                      patch_metrics.py, verify.py, preview.py, package_variants.py, fontconfig.py
config.toml                   Screen metric / naming configuration
out/                          1.0.44 fonts and out/dist/ packages (git-ignored)
assets/                       upstream fonts and reference fonts (Roboto, LXGW WenKai Screen, MiSansVF; git-ignored)
```

## License & credits

Code in this repository is MIT (see [LICENSE](LICENSE)). Fonts are SIL Open Font License 1.1
(see [LICENSE-Sarasa](LICENSE-Sarasa) and `vendor/Sarasa-Ui-PropDigits/LICENSE`).

- Direct upstream: [Mr-Drinking/Sarasa-Ui-PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/)
- Further upstream: [Sarasa Gothic](https://github.com/be5invis/sarasa-gothic) (Renzhi Li / Belleve Invis),
  Source Han Sans (Adobe), Inter, Google, Shanggu glyphs.
- Screen-build reference: [LXGW WenKai Screen](https://github.com/lxgw/LxgwWenKai-Screen).
- Mi weight-scale reference: MiSansVF (basis of the Mi variant's `wght` 150–700 mapping).
  Roboto, LXGW WenKai Screen and MiSansVF are kept in `assets/` as reference material only and
  are not distributed with this repository.

This is an unofficial build, not affiliated with or endorsed by any upstream author.
