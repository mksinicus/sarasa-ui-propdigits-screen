# Repository rules

- **Test builds:** build only the `SC` variant (`--variants SC`). Never build all six variants for a test.
- **No packaging in test:** test builds must not be zipped/packaged. Do not run `package_variants.py` or create `dist/` for test builds; packaging is for release only and is a separate step.
- **Do not rebuild needlessly:** avoid rebuilding fonts just to clean up outputs; delete extra files instead.
- **Config-driven data:** metric/naming/reference adjustments live in TOML config, not in Python code.
