#!/usr/bin/env nu
# 批量构建地区变体：只做编排，每一步调用独立脚本。
#   patch_metrics.py -> apply_variation_profile.py -> verify.py -> preview.py
# 打包不在这里，单独用 scripts/package_variants.py。

const SCRIPTS_DIR = (path self | path dirname)
const ROOT_DIR = ($SCRIPTS_DIR | path dirname)

def run-step [label: string, cmd: list<string>] {
  print $"$ ($cmd | str join ' ')"
  let r = (run-external ...$cmd | complete)
  if ($r.stdout | is-not-empty) {
    print ($r.stdout | str trim --right)
  }
  if ($r.stderr | is-not-empty) {
    print -e ($r.stderr | str trim --right)
  }
  $r.exit_code
}

def fail [msg: string] {
  error make { msg: $msg }
}

def config-field [py: list<string>, scripts: string, cfg_args: list<string>, region: string, field: string] {
  let cmd = ($py
    | append [($scripts | path join "fontconfig.py")]
    | append $cfg_args
    | append ["--region" $region "--field" $field])
  let r = (run-external ...$cmd | complete)
  if $r.exit_code != 0 {
    fail $"读取配置失败（region=($region), field=($field)）：($r.stderr | str trim)"
  }
  $r.stdout | str trim
}

def main [
  upstream: string                       # 解压后的上游 VF 目录
  --out (-o): string = "out"             # 输出目录
  --config (-c): string = ""             # 配置文档；空则用仓库根 config.toml
  --variants (-v): string = "SC,TC,HC,J,K,CL"  # 逗号分隔；测试只用 SC
  --bbox: string = ""                    # 覆盖配置里的 head 盒模式
  --no-verify                            # 跳过 verify/报告/预览
  --no-preview                           # 校验但不出预览图
  --upright-only                         # 只构建正体，不构建 Italic
] {
  let scripts = $SCRIPTS_DIR
  let root = $ROOT_DIR
  let py = (if (($root | path join ".venv" "bin" "python") | path exists) {
    [($root | path join ".venv" "bin" "python")]
  } else {
    ["uv" "run" "python"]
  })

  # ---- 前置检查：所有参数先验证，再开始写任何输出 ----
  if not ($upstream | path exists) {
    fail $"上游目录不存在: ($upstream)"
  }
  let upstream = ($upstream | path expand)
  if ($upstream | path type) != "dir" {
    fail $"上游不是目录: ($upstream)"
  }
  let cfg_file = (if ($config | is-empty) {
    ($root | path join "config.toml")
  } else {
    ($config | path expand)
  })
  if not ($cfg_file | path exists) {
    fail $"配置文档不存在: ($cfg_file)"
  }
  let cfg_args = if ($config | is-empty) { [] } else { ["--config" ($config | path expand)] }

  let regions = ($variants | split row ',' | each {|r| $r | str trim | str uppercase } | where {|r| ($r | is-not-empty)})
  if ($regions | is-empty) {
    fail "没有指定任何变体"
  }
  let allowed = ["SC" "TC" "HC" "J" "K" "CL"]
  for region in $regions {
    if $region not-in $allowed {
      fail $"未知变体: ($region)（可选 SC/TC/HC/J/K/CL）"
    }
  }
  if not ($bbox | is-empty) and ($bbox not-in ["ink" "roboto" "keep" "source_font"]) {
    fail $"未知 --bbox: ($bbox)（可选 ink/roboto/keep/source_font）"
  }

  let upstream_files = (ls $upstream | where type == "file" | get name)
  let out = ($out | path expand)
  mkdir $out

  mut built = []
  mut failed = 0

  for region in $regions {
    let re_up = ('-' + $region + '\[wght\]\.ttf$')
    let re_it = ('-' + $region + '-Italic\[wght\]\.ttf$')
    let up_files = ($upstream_files | where ($it | path basename) =~ $re_up)
    let it_files = ($upstream_files | where ($it | path basename) =~ $re_it)
    let need_italic = (not $upright_only)
    if (($up_files | length) != 1) or ($need_italic and (($it_files | length) != 1)) {
      fail $"上游 ($region) 分组不完整：正体 ($up_files | length) 个, 斜体 ($it_files | length) 个"
    }
    let up_file = ($up_files | first)
    let it_file = (if $need_italic { $it_files | first } else { "" })

    let family = (config-field $py $scripts $cfg_args $region "family")
    let ps_name = (config-field $py $scripts $cfg_args $region "ps")

    let patch_cmd = ($py
      | append [($scripts | path join "patch_metrics.py") $up_file]
      | append (if $upright_only { [] } else { [$it_file] })
      | append ["--out" $out "--set-family" $family]
      | append (if ($bbox | is-empty) { [] } else { ["--bbox" $bbox] })
      | append $cfg_args)
    if (run-step $"patch ($region)" $patch_cmd) != 0 {
      print -e $"  ! ($region): patch 失败"
      $failed += 1
      continue
    }

    let names = (if $upright_only {
      [$"($ps_name)[wght].ttf"]
    } else {
      [$"($ps_name)[wght].ttf" $"($ps_name)-Italic[wght].ttf"]
    })
    let missing = ($names | where {|nm| not (($out | path join $nm) | path exists) })
    if not ($missing | is-empty) {
      print -e $"  ! ($region): patch 后缺少 ($missing | str join ', ')"
      $failed += 1
      continue
    }
    mut var_ok = true
    for nm in $names {
      let var_cmd = ($py
        | append [($scripts | path join "apply_variation_profile.py") ($out | path join $nm)]
        | append $cfg_args)
      if (run-step $"variation ($region) ($nm)" $var_cmd) != 0 {
        print -e $"  ! ($region): variation 失败（($nm)）"
        $failed += 1
        $var_ok = false
      }
    }
    if not $var_ok {
      continue
    }

    if not $no_verify {
      let report = ($out | path join $"metrics-report-($region).md")
      let verify_cmd = ($py
        | append [($scripts | path join "verify.py") $upstream $out $"--match=-($region)" "--set-family" $family "--report" $report]
        | append $cfg_args)
      let vrc = (run-step $"verify ($region)" $verify_cmd)
      if $vrc == 0 {
        if not $no_preview {
          let png = ($out | path join $"preview-($region).png")
          let preview_cmd = ($py
            | append [($scripts | path join "preview.py") $upstream $out $"--match=-($region)" "--png" $png]
            | append $cfg_args)
          if (run-step $"preview ($region)" $preview_cmd) != 0 {
            print -e $"  ! ($region): preview 失败"
            $failed += 1
          }
        }
      } else {
        print -e $"  ! ($region): verify 失败"
        $failed += 1
      }
    }

    for nm in $names {
      $built = ($built | append $nm)
    }
  }

  # SHA256SUMS.txt
  let ttf_files = (
    ls $out
    | where type == "file"
    | get name
    | where {|f| ($f | path basename) =~ '\.ttf$'}
    | sort-by {|f| $f | path basename}
  )
  if not ($ttf_files | is-empty) {
    let lines = ($ttf_files | each {|f|
      let h = (open --raw $f | hash sha256)
      $"($h)  ($f | path basename)"
    })
    (($lines | str join (char nl)) + (char nl)) | save --force ($out | path join "SHA256SUMS.txt")
  }
  print $"[*] ($out)/SHA256SUMS.txt"

  if not $no_verify {
    let merge_cmd = ($py
      | append [($scripts | path join "merge_reports.py") $out "--variants" ($regions | str join ',')])
    if (run-step "merge reports" $merge_cmd) != 0 {
      print -e "  ! 合并报告失败（各变体报告仍保留）"
    }
  }

  print ""
  print $"== 汇总：($regions | length) 个变体 =="
  for nm in $built {
    print $"   ($nm)"
  }
  if $failed > 0 {
    fail $"有 ($failed) 项失败"
  }
}
