# test 分支阶段记录（2026-12-19）

测试目标：用 MiSansVF 的可变字体数据实验小米澎湃OS 的字重滑条与默认最细字重问题；只构建 SC、只构建正体、不打包。字体名带 `test`。本分支暂不合并，等上游 fork 后在生成 VF 阶段做裁剪。

## 配置化

- `config.toml`：所有度量/命名/参考字体/校验阈值/字重映射数据，运行时读取；`config/main.toml` 保留主线配置。
- 名称：`Sarasa Ui VF PD Screen SC test`。
- 垂直度量：恢复上游原值（hhea `969/-241/0`、OS/2 typo `968/-241/0`、usWin `968/241` 未动）；只保留 `head` 墨迹盒收紧：`yMin=-319, yMax=1108`（上游 `-549/1323` → SC 实际墨迹）。
- 构建编排：`scripts/build_variants.nu`（Nushell，删除旧 `build_variants.sh`）；`--upright-only` 可只构建正体。构建与打包分离，打包仍用 `scripts/package_variants.py`。

## 字重轴映射（最终方案）

- `fvar wght`：`150 / 330 / 700`（默认 330），10 个命名实例和 STAT（Format 1）来自 MiSansVF。
- 锚点：`[[150, 200], [200, 200], [250, 300], [330, 400], [450, 600], [700, 700]]`
  - 150–200 → 原版 Sarasa 200
  - ExtraLight 200 → 原 200
  - Light 250 → 原 300
  - Regular 330 → 原 400（默认）
  - Demibold 450 → 原 600（原 SemiBold 移作 Demibold）
  - Heavy 700 → 原 700（原 Bold；原 900 Heavy 不再可达）
  - 其余实例按锚点间线性插值：Normal 305 → ~369、Medium 380 → ~483、Semibold 520 → ~628、Bold 630 → ~672。
- **关键发现**：系统/渲染端（实测 Pillow/FreeType）不应用 `avar`；最初用 `avar remap` 的方案在 700 时会按线性归一化直接落到原版 900。Pillow 墨迹测试证明：改 avar 无效，而 fontTools instancer 按规范得到原 700。
- 因此把映射烘焙进 `gvar/HVAR`，不再写 `avar`：`scripts/bake_weight_axis.py` 从原版按采样刻度（150、200、250、290、330、390、450、700）并行实例化静态母版（7 个旧刻度，约 35s），再用 `varLib.build` 重建 VF（约 5–6 分钟）；`apply_variation_profile.py` 在 `bake_axis = true` 时自动调用。
- 验证结果：Pillow 渲染测试版 700 墨迹像素 23255 ≈ 原版 700 的 23257，原版 900 为 27405；330=原 400、450=原 600、150≈原 200，默认轮廓逐点一致。
- 重新烘焙后体积从 ~34MB 涨到 ~76MB：主要是 `gvar` 19MB → 61.7MB（8 套母版全点差分，`varLib` 未做稀疏/IUP 优化）。后续计划：fork 上游，在其“从静态生成 VF”阶段做裁剪。

## 打包/构建

- 测试只构建 SC、只构建正体；`out-test/` 当前仅保留正体 TTF、报告、预览与 `SHA256SUMS.txt`；不进 git（`.gitignore`）。
- 产物已拷到 `~/Nutstore Files/SYNC/Sarasa-Ui-VF-PD-Screen-SC-test[wght].ttf`（sha256 `e446ccf4…`）。
- 烘焙缓存：`assets/baked-cache/` 下保留了原始无 avar 母版与最终烘焙产物（assets 被 git 忽略，仅本机）。

## 相关提交

- `6c99087` test: rewrite build orchestrator in Nushell (build_variants.nu)
- `e2edfd7` test: restore upstream hhea/typo metrics (keep head ink box only)
- `0befdab` test: per-name wght anchors (150-200 clamped, Light->300, Demibold->600, Heavy->700)
- `c6922a2` test: bake wght axis mapping into gvar (no avar): 150/330/700, 150-200->200, Heavy=700

## 待办

- 等师父 fork 上游后，在上游生成 VF 的阶段做裁剪，替代当前 `varLib` 重建的体积膨胀方案。
- test 分支暂不合并。
