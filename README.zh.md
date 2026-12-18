# Sarasa Ui PropDigits Screen

给 [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/) 打的垂直度量补丁，
让它在安卓手机上符合系统的排版假设。字形轮廓、字距、hinting 和全部可变字体数据一字未改，
只动了 8 个度量字段和 name 表。

> [!CAUTION]
>
> - 本产物在 macOS 上可能显示不佳；macOS 用户建议直接使用上游 [Sarasa Gothic](https://github.com/be5invis/sarasa-gothic) 或 [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/) 。
> - 考虑到现阶段与未来各大 Android 定制系统对第三方字体漏洞的修复力度，本产物可能失去应用价值并停止维护，请勿对其过度依赖。

English version: [README.md](README.md)

![原版与补丁对比](docs/preview.png)

## 问题

安卓不只看一组数字，它看两组，而大多数字体让这两组保持一致：

| 数据        | 字段                                                                            | 谁在读                                | 决定什么                                     |
| ----------- | ------------------------------------------------------------------------------- | ------------------------------------- | -------------------------------------------- |
| 行盒 / 基线 | `hhea.ascender/descender/lineGap`（开了 `USE_TYPO_METRICS` 时读 `OS/2.sTypo*`） | Minikin / FreeType 排版               | 行高、基线下移量                             |
| 墨迹盒      | `head.yMin / head.yMax`                                                         | Skia → `Paint.FontMetrics.top/bottom` | `includeFontPadding`、Compose 行高、自绘控件 |

`FontMetrics.top` **不是** ascender，它取自 `head.yMax`。安卓默认开启 `includeFontPadding`，
这个盒子会变成行内上下留白。于是字体可以 `hhea` 完全正确，却照样在用到 `getFontMetrics()`
的地方整体偏移。

实测（em，已按 UPM 归一）：

| 字体                            | hhea 行高 | head 盒         | FontMetrics（top+bottom） |
| ------------------------------- | --------- | --------------- | ------------------------- |
| Roboto（Google Fonts VF）       | 1.3188    | -0.271 / +1.056 | 1.327                     |
| 霞鹜文楷屏幕版（已修好的参照）  | 1.1719    | -0.310 / +1.108 | 1.418                     |
| Sarasa Ui PropDigits SC（原版） | 1.2100    | -0.549 / +1.323 | **1.872**                 |
| 本产物（六个变体）              | 1.1720    | -0.319 / +1.108 | **1.427**                 |

把原版的盒子撑到那么大只有三个字形：`U+3031`、`U+3032`（竖排假名重复符）和一个未编码字形
（gid 45802），高度都在 1.87 em 左右。其余汉字、拉丁、标点全部落在 -0.319 … +1.108 em，
和文楷屏幕版声明的盒子几乎一模一样。Roboto 和文楷的 head 盒都等于自己的真实墨迹，
只有 Sarasa 的比墨迹大了 0.445 em。这个思路沿用自 [霞鹜文楷屏幕版](https://github.com/lxgw/LxgwWenKai-Screen)，
它的屏幕版已经为同一套盒子做过修正。

## 修改内容

补丁是纯度量修改：轮廓、字距、hinting 全部未动，字体本身看起来和原版一致，只改下表中的字段。

| 字段                         | 原值                 | 新值                                             |
| ---------------------------- | -------------------- | ------------------------------------------------ |
| `hhea` 4/6/8（asc/desc/gap） | 969 / -241 / 0       | **928 / -244 / 0**（1.172 em ≈ Roboto 1.171875） |
| `OS/2` 68/70/72（typo）      | 968 / -241 / 0       | **928 / -244 / 0**                               |
| `head` 38/42（yMin/yMax）    | -549 / +1323         | **-319 / +1108**                                 |
| `head` 8                     | —                    | 重算 checksum adjustment                         |
| `name`                       | `Sarasa Ui VF PD SC` | **`Sarasa Ui VF PD Screen SC`**                  |

`usWinAscent/Descent` 保持不动（只影响 Windows GDI/Word）；需要覆盖墨迹盒时加 `--win-cover-ink`。
补丁是字节级的：重算 table directory、各表 checksum 和 `head.checkSumAdjustment`，其余原样复制。

## 变体

| 变体                                                | 状态      | 文件                                                                              |
| --------------------------------------------------- | --------- | --------------------------------------------------------------------------------- |
| SC / TC / HC / J / K / CL · 可变字体（正体 + 斜体） | ✅ 已发布 | `Sarasa-Ui-VF-PD-Screen-<变体>[wght].ttf`、`…-<变体>-Italic[wght].ttf`         |

六个变体均由上游可变字体构建（共 12 个 TTF，每个变体正体、斜体各一）。补丁本身与变体无关，
各变体之间只差家族名（见下表）：

| 变体       | 家族名                      | 代号     |
| ---------- | --------------------------- | -------- |
| 简体中文   | `Sarasa Ui VF PD Screen SC` | SC       |
| 繁体中文   | `Sarasa Ui VF PD Screen TC` | TC       |
| 香港       | `Sarasa Ui VF PD Screen HC` | HC       |
| 日文       | `Sarasa Ui VF PD Screen J`  | J        |
| 韩文       | `Sarasa Ui VF PD Screen K`  | K        |
| 古典（CL） | `Sarasa Ui VF PD Screen CL` | CL       |

斜体全名再加 ` Italic`，PostScript 名把空格换成连字符并以 `-Italic` 结尾。

## 装到安卓

系统可能没有更换主要字体的选项，请上网搜索可行的办法。
家族名是 `Sarasa Ui VF PD Screen <变体>`（例如 `Sarasa Ui VF PD Screen SC`，斜体全名
`Sarasa Ui VF PD Screen SC Italic`），与原版并存时在字体选择器里能一眼分清。
换完清字体缓存并重启；回滚就是换回原文件。

## 从源码构建

需要 [uv](https://docs.astral.sh/uv/)、Python 3.11+ 与 [Nushell](https://www.nushell.sh/)（构建编排脚本为 `.nu`，在 nu 0.117 上测试）。解释器版本由 `.python-version` 固定、由 uv 自动准备；
依赖声明在 `pyproject.toml`、锁定于 `uv.lock`。`scripts/patch_metrics.py` **零第三方依赖**；
`scripts/verify.py` 和 `scripts/preview.py` 使用 fontTools、Pillow。

只下载上游 **VF**（可变字体）包——不要静态包——从
[Releases 页面](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/releases) 保存为
`assets/upstream.zip`，然后一次构建六个变体：

```
uv sync
uv run python -m zipfile -e assets/upstream.zip assets/upstream
scripts/build_variants.nu assets/upstream --out out
```

`build_variants.nu` 逐变体编排独立脚本（`patch_metrics.py` -> `apply_variation_profile.py` ->
`verify.py` -> `preview.py`），并由 `merge_reports.py` 合并为 `out/metrics-report.md`，
同时写出 `out/SHA256SUMS.txt` 与 `out/preview-<变体>.png`。打包是独立步骤：
`uv run python scripts/package_variants.py assets/upstream --out out`
会在 `out/dist/` 生成每个变体一个 `Sarasa-Ui-VF-PD-Screen-<变体>-TTF-<version>.zip`
（含该变体 2 个 TTF、变体报告、预览图、`SHA256SUMS.txt` 与许可证），以及全变体合集包
`Sarasa-Ui-VF-PD-Screen-TTF-<version>.zip`，`<version>` 取自 `pyproject.toml`。
`--variants SC,TC` 可只构建部分变体。测试构建只用 `--variants SC`，且不打包。

单字体 / 手动方式：

```
uv run python scripts/patch_metrics.py <上游目录> --out out --bbox ink \
    --sha256 --set-family "Sarasa Ui VF PD Screen SC"
uv run python scripts/verify.py <上游目录> out --match=-SC --report out/metrics-report.md \
    --set-family "Sarasa Ui VF PD Screen SC"
uv run python scripts/preview.py <上游目录> out --match=-SC --png out/preview.png
```

常用参数：`--bbox ink|roboto|keep`（墨迹盒 / Roboto 盒 / 不动 head）、`--rename-suffix`
（旧做法：追加后缀而不是直接设家族名）、`--dry-run`、`--in-place`；verify/preview 的
`--match <子串>` 用于在多变体目录里只配对一个变体。

## 目录结构

```
scripts/   patch_metrics.py（零依赖补丁器）、verify.py、preview.py、build_variants.nu、package_variants.py
docs/      对比图
out/       构建产物与报告（被 git 忽略，见 Release）
assets/    参照字体 + 上游 VF 下载（被 git 忽略）
pyproject.toml / uv.lock  uv 工程与锁定依赖
```

## 授权与致谢

**本仓库的代码**采用 MIT 许可，见 [LICENSE](LICENSE)。Copyright (c) 2026 Marcus K. Zhong (mksinicus)。

**字体采用 SIL Open Font License 1.1。** 含全部上游版权行的完整许可原文见
[LICENSE-Sarasa](LICENSE-Sarasa)。

- 直接上游：[Mr-Drinking/Sarasa-Ui-PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/)
- 更上游：[Sarasa Gothic](https://github.com/be5invis/sarasa-gothic)（Renzhi Li / Belleve Invis）、
  Source Han Sans（Adobe，保留字体名 'Source'）、Inter、Google、Shanggu 字形 —— 版权行见
  `LICENSE-Sarasa` 开头部分。

**我们改了什么：** 只改了 `hhea`、`OS/2`、`head` 的度量字段和 `name` 表，没有改动任何轮廓。
家族名改为 `Sarasa Ui VF PD Screen SC`，遵循 OFL 的保留名称条款，并与上游构建区分。
这是非官方构建，与任何上游作者无隶属或背书关系。

`assets/` 里的字体（Roboto、霞鹜文楷屏幕版）只是 `verify.py` 的参照材料，不随本仓库分发，
授权归各自上游。
