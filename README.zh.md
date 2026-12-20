# Sarasa Ui PropDigits Screen

面向 Android 的 [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/) Screen 构建。

字体生成本身已经放在 fork 出来的 vendor 仓库 [`vendor/Sarasa-Ui-PropDigits`](vendor/Sarasa-Ui-PropDigits/)
（上游 1.0.44）。本仓库只做 Screen 收尾——把 `head.yMin/yMax` 收紧到实际墨迹盒并设置家族名——以及打包。
`hhea`、`OS/2` typo 与 `usWin` 保持上游原值。`head` 墨迹盒的做法沿用
[LXGW WenKai Screen](https://github.com/lxgw/LxgwWenKai-Screen)，其 Screen 变体同样修正了这一包围盒。

> [!CAUTION]
>
> - 在 macOS 上可能显示不佳；macOS 用户请使用上游 [Sarasa Gothic](https://github.com/be5invis/sarasa-gothic)
>   或 [Sarasa Ui PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/)。
> - 考虑到现阶段与未来各大 Android 定制系统对第三方字体漏洞的修复力度，本产物可能失去应用价值并停止维护，请勿对其过度依赖。

English version: [README.md](README.md)

## 1.0.44 产物（全部地区）

`{R}` 为 `SC`、`TC`、`HC`、`J`、`K`、`CL` 之一。

| 变体 | 单轴正体 / 斜体 | 双轴 |
| --- | --- | --- |
| 正常 Screen | `Sarasa-Ui-VF-PD-Screen-{R}[wght].ttf` / `…-{R}-Italic[wght].ttf` | `Sarasa-Ui-VF-PD-Screen-{R}[wght,ital].ttf` |
| Mi-Screen | `Sarasa-Ui-VF-PD-Mi-Screen-{R}[wght].ttf` / `…-{R}-Italic[wght].ttf` | `Sarasa-Ui-VF-PD-Mi-Screen-{R}[wght,ital].ttf` |

家族名为 `Sarasa Ui VF PD Screen {R}` 与 `Sarasa Ui VF PD Mi Screen {R}`。正常版使用上游
`wght` 200–900；Mi 版依据 MiSansVF 的 `wght` 轴，把 `wght` 150–700 映射到上游 Sarasa 字重，
这也是 Mi-Screen 名字的来历；双轴文件另加 `ital` 0–1 轴。产物位于 `out/`（不进 git）。
目前仅在 Xiaomi HyperOS 上测试过，未在其他 Android 系统上测试。

验收包位于 `out/dist/`，每个地区四个：

- `Sarasa-Ui-VF-PD-Screen-{R}-TTF-1.0.44.zip` —— 正常版单轴正体 + 斜体
- `Sarasa-Ui-VF-PD-Screen-{R}-2in1-TTF-1.0.44.zip` —— 正常版仅双轴
- `Sarasa-Ui-VF-PD-Mi-Screen-{R}-TTF-1.0.44.zip` —— Mi 版单轴正体 + 斜体
- `Sarasa-Ui-VF-PD-Mi-Screen-{R}-2in1-TTF-1.0.44.zip` —— Mi 版仅双轴

## 目录结构

```
vendor/Sarasa-Ui-PropDigits/  字体源码 + Mi / ital 派生工具（subtree）
scripts/                      patch_metrics.py、verify.py、preview.py、package_variants.py、fontconfig.py
config.toml                   Screen 度量 / 命名配置
out/                          1.0.44 字体与 out/dist/ 验收包（被 git 忽略）
assets/                       上游字体与参考字体（Roboto、LXGW WenKai Screen、MiSansVF；被 git 忽略）
```

## 授权与致谢

本仓库代码采用 MIT 许可（见 [LICENSE](LICENSE)）。字体采用 SIL Open Font License 1.1
（见 [LICENSE-Sarasa](LICENSE-Sarasa) 及 `vendor/Sarasa-Ui-PropDigits/LICENSE`）。

- 直接上游：[Mr-Drinking/Sarasa-Ui-PropDigits](https://github.com/Mr-Drinking/Sarasa-Ui-PropDigits/)
- 更上游：[Sarasa Gothic](https://github.com/be5invis/sarasa-gothic)（Renzhi Li / Belleve Invis）、
  Source Han Sans（Adobe）、Inter、Google、Shanggu 字形。
- Screen 构建参考：[LXGW WenKai Screen](https://github.com/lxgw/LxgwWenKai-Screen)。
- Mi 字重刻度参考：MiSansVF（Mi 版 `wght` 150–700 映射的依据）。
  `assets/` 中的 Roboto、LXGW WenKai Screen 与 MiSansVF 仅作参考，不随本仓库分发。

这是非官方构建，与任何上游作者无隶属或背书关系。
