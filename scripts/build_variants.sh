#!/usr/bin/env bash
# 批量构建地区变体：只做编排，每一步调用独立脚本。
#   patch_metrics.py -> apply_variation_profile.py -> verify.py -> preview.py
# 打包不在这里，单独用 scripts/package_variants.py。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS="$ROOT/scripts"
if [ -x "$ROOT/.venv/bin/python" ]; then
  PY=("$ROOT/.venv/bin/python")
else
  PY=(uv run python)
fi

usage() {
  cat <<'EOF'
Usage: build_variants.sh UPSTREAM [options]
  --out DIR            输出目录（默认 out）
  --config FILE        配置文档（默认仓库根 config.toml）
  --variants A,B       只构建指定地区（默认 SC,TC,HC,J,K,CL；测试只用 SC）
  --bbox MODE          覆盖配置里的 head 盒模式
  --no-verify          跳过 verify/报告/预览
  --no-preview         校验但不出预览图
EOF
}

UPSTREAM=""
OUT="out"
CONFIG=""
VARIANTS="SC,TC,HC,J,K,CL"
BBOX=""
NO_VERIFY=0
NO_PREVIEW=0

if [ $# -lt 1 ]; then usage; exit 2; fi
UPSTREAM="$1"; shift

while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --config) CONFIG="$2"; shift 2 ;;
    --variants|--regions) VARIANTS="$2"; shift 2 ;;
    --bbox) BBOX="$2"; shift 2 ;;
    --no-verify) NO_VERIFY=1; shift ;;
    --no-preview) NO_PREVIEW=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

if [ ! -d "$UPSTREAM" ]; then
  echo "上游目录不存在: $UPSTREAM" >&2
  exit 1
fi
mkdir -p "$OUT"

CFG_ARGS=()
if [ -n "$CONFIG" ]; then
  CFG_ARGS=(--config "$CONFIG")
fi

IFS=',' read -ra REGIONS <<< "$VARIANTS"
shopt -s nullglob

failed=0
built=()
for raw in "${REGIONS[@]}"; do
  region="$(printf '%s' "$raw" | tr '[:lower:]' '[:upper:]')"
  case "$region" in SC|TC|HC|J|K|CL) ;; *) echo "未知变体: $region" >&2; exit 2 ;; esac

  up_files=("$UPSTREAM"/*-"$region"[[]wght[]].ttf)
  it_files=("$UPSTREAM"/*-"$region"-Italic[[]wght[]].ttf)
  if [ "${#up_files[@]}" -ne 1 ] || [ "${#it_files[@]}" -ne 1 ]; then
    echo "上游 $region 分组不完整：正体 ${#up_files[@]} 个, 斜体 ${#it_files[@]} 个" >&2
    exit 1
  fi

  family="$("${PY[@]}" "$SCRIPTS/fontconfig.py" "${CFG_ARGS[@]}" --region "$region" --field family)"
  ps_name="$("${PY[@]}" "$SCRIPTS/fontconfig.py" "${CFG_ARGS[@]}" --region "$region" --field ps)"

  echo "$ ${PY[*]} patch_metrics.py ${up_files[0]} ${it_files[0]} --out $OUT --set-family \"$family\""
  patch_args=("${up_files[0]}" "${it_files[0]}" --out "$OUT" --set-family "$family")
  [ -n "$BBOX" ] && patch_args+=(--bbox "$BBOX")
  patch_args+=("${CFG_ARGS[@]}")
  if ! "${PY[@]}" "$SCRIPTS/patch_metrics.py" "${patch_args[@]}"; then
    echo "  ! $region: patch 失败" >&2
    failed=$((failed + 1))
    continue
  fi

  for nm in "${ps_name}[wght].ttf" "${ps_name}-Italic[wght].ttf"; do
    if [ ! -f "$OUT/$nm" ]; then
      echo "  ! $region: 缺少 $nm" >&2
      failed=$((failed + 1))
      continue 2
    fi
    "${PY[@]}" "$SCRIPTS/apply_variation_profile.py" "$OUT/$nm" "${CFG_ARGS[@]}"
  done

  if [ "$NO_VERIFY" -eq 0 ]; then
    verify_args=("$UPSTREAM" "$OUT" "--match=-$region" --set-family "$family"
                 --report "$OUT/metrics-report-$region.md" "${CFG_ARGS[@]}")
    if "${PY[@]}" "$SCRIPTS/verify.py" "${verify_args[@]}"; then
      if [ "$NO_PREVIEW" -eq 0 ]; then
        if ! "${PY[@]}" "$SCRIPTS/preview.py" "$UPSTREAM" "$OUT" "--match=-$region" \
             --png "$OUT/preview-$region.png" "${CFG_ARGS[@]}"; then
          echo "  ! $region: preview 失败" >&2
          failed=$((failed + 1))
        fi
      fi
    else
      echo "  ! $region: verify 失败" >&2
      failed=$((failed + 1))
    fi
  fi

  built+=("${ps_name}[wght].ttf" "${ps_name}-Italic[wght].ttf")
done

# SHA256SUMS.txt
(
  cd "$OUT"
  shopt -s nullglob
  files=(*.ttf)
  if [ "${#files[@]}" -gt 0 ]; then
    printf '%s\n' "${files[@]}" | LC_ALL=C sort | while IFS= read -r f; do
      sha256sum -- "$f"
    done > SHA256SUMS.txt
  fi
)
echo "[*] $OUT/SHA256SUMS.txt"

if [ "$NO_VERIFY" -eq 0 ]; then
  "${PY[@]}" "$SCRIPTS/merge_reports.py" "$OUT" --variants "$VARIANTS" || true
fi

echo ""
echo "== 汇总：${#REGIONS[@]} 个变体 =="
for nm in "${built[@]}"; do echo "   $nm"; done
if [ "$failed" -gt 0 ]; then
  echo "有 $failed 项失败" >&2
  exit 1
fi
