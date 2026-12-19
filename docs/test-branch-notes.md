# test 分支阶段记录（2026-12-19）

测试目标：构建 Sarasa Ui PropDigits 1.0.44 的 Screen 版，并基于 vendor 中的派生工具加入 Mi-Screen 与 `wght`+`ital` 双轴版本。六地区（SC/TC/HC/J/K/CL）全部变体完成后，本分支合并回 master；不推送、不发布 release。

## vendor 与本仓库分工

- `vendor/Sarasa-Ui-PropDigits/`：上游 1.0.44 的 subtree（fork）。字重轴 Mi 派生（`sarasa_pd/mi.py`）、正/斜体双轴合并（`sarasa_pd/ital.py`）与新的 CLI 子命令都在这里。
- 本仓库：对 vendor 产出的字体做 Screen 收尾（`scripts/patch_metrics.py`：只收紧 `head` 墨迹盒并设定家族名），以及独立打包（`scripts/package_variants.py`）。

## 产出

每个地区（SC/TC/HC/J/K/CL）三种单轴/双轴文件：

| 变体 | 单轴正体 | 单轴斜体 | 双轴 |
| --- | --- | --- | --- |
| 正常 Screen | `Sarasa-Ui-VF-PD-Screen-{R}[wght].ttf` | `Sarasa-Ui-VF-PD-Screen-{R}-Italic[wght].ttf` | `Sarasa-Ui-VF-PD-Screen-{R}[wght,ital].ttf` |
| Mi-Screen | `Sarasa-Ui-PD-VF-Mi-Screen-{R}[wght].ttf` | `Sarasa-Ui-PD-VF-Mi-Screen-{R}-Italic[wght].ttf` | `Sarasa-Ui-PD-VF-Mi-Screen-{R}[wght,ital].ttf` |

- 共 36 个 TTF 位于 `out/`；24 个 zip 位于 `out/dist/`（每地区：正常/Mi × 单轴/2in1）。
- 内部家族名：`Sarasa Ui VF PD Screen {R}`、`Sarasa Ui PD VF Mi Screen {R}`。
- 版本号：1.0.44。
- `head`：`yMin=-319, yMax=1108`；`hhea`/`OS/2 typo`/`usWin` 保持上游原值（`969/-241/0`、`968/-241/0`、`968/241`）。
- 最终字体为 `post` 3.0，保持原始字形顺序。

## 字重与双轴

- 正常版：`wght 200–900`，默认 400，6 个命名实例；双轴加 `ital 0–1`，共 12 个实例。
- Mi 版：`wght 150–700`，默认 330，10 个命名实例；锚点 `[[150,200],[200,200],[250,300],[330,400],[450,600],[700,700]]`；映射烘焙在 `gvar/HVAR`，无 `avar`。双轴共 20 个实例。
- `STAT`：正常版单轴/双轴的 wght 为 Format 2，Roman 为 Format 3（`LinkedValue=1`）；Mi 版全为 Format 1。
- 双轴合并：同名字形共享；不兼容的斜体字形复制为 `I.<name>`；`rvrn` 经 FeatureVariations 在 `ital ≥ 1/16384` 时切换；GSUB/GPOS/GDEF/MVAR/HVAR 合并后重建 STAT。

## 验证结果

- 36 个最终字体元数据逐项核对通过：名称（含本地化记录）、`fvar` 轴范围与实例数、`STAT` 格式与值、`head` 墨迹盒、垂直度量、`post`、Mi 无 `avar`。
- 双轴合并抽样（8 段文本、每地区正/斜体）：
  - 正常版：6 字重 × 8 段 = 1026 字形/地区，单轴与双轴 `ital=0/1` 的 GID、advance、offset 完全一致（6 地区全过）。
  - Mi 版：10 字重 × 8 段 = 1710 字形/地区；插值字重个别字形 advance 差 1 单位。SC/TC/HC 各 4/80 个文本样本有差异，J/K/CL 各 5/80；GID 与 offset 一致。
- 单轴最终字体相对 vendor 中间产物仅做 `post` 3.0、`head`/名称收尾。

## 相关提交

- `7d01123` test: update Sarasa-Ui-PropDigits to 1.0.44 and add Mi wght variant builder
- `6ccff56` test: add wght+ital VF merger and CLI
