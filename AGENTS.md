# Repository rules

- **Builds:** release builds cover all six regions (SC/TC/HC/J/K/CL), normal Screen and Mi-Screen,
  single-axis (upright/italic) and dual-axis (`wght`+`ital`). Font generation lives in
  `vendor/Sarasa-Ui-PropDigits/`; finish with `scripts/patch_metrics.py`.
- **Packaging is separate:** packaging is a separate step from building. Do not package unless
  explicitly requested; packages go in `out/dist/`.
- **Do not rebuild needlessly:** avoid rebuilding fonts just to clean up outputs; delete extra files instead.
- **Config-driven data:** metric/naming/reference adjustments live in TOML config, not in Python code.
