# 将 openclaw 源码同步到 Windows 引擎 staging workspace（对齐 Mac sync-engine-to-bundle.sh）
param(
    [string]$StageRoot = (Join-Path $PSScriptRoot "staging\engine_workspace")
)

if (Test-Path (Join-Path (Join-Path $PSScriptRoot "..") "installer\mac\launcher.py")) {
    $OpenClawRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
} else {
    $OpenClawRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\openclaw")).Path
}

$ErrorActionPreference = "Stop"
$dirs = @(
    "centers/tasks", "centers/intent", "centers/accounts", "centers/vocab",
    "platforms/xiaohongshu", "platforms/douyin",
    "skills/account_ops", "skills/library"
)

New-Item -ItemType Directory -Force -Path $StageRoot | Out-Null

function Sync-Tree($rel) {
    $src = Join-Path $OpenClawRoot $rel
    if (-not (Test-Path $src)) { return }
    $dst = Join-Path $StageRoot $rel
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    robocopy $src $dst /MIR /XD __pycache__ venv data /XF *.pyc | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed for $rel" }
}

Write-Host "==> 同步引擎 workspace 到 $StageRoot"
foreach ($d in $dirs) { Sync-Tree $d }

$sharedDst = Join-Path $StageRoot "..\shared"
New-Item -ItemType Directory -Force -Path $sharedDst | Out-Null
Copy-Item (Join-Path $OpenClawRoot "installer\shared\platform_chrome.py") $sharedDst -Force
Copy-Item (Join-Path $OpenClawRoot "installer\mac\shared\app_runtime.py") $sharedDst -Force
Copy-Item (Join-Path $OpenClawRoot "installer\mac\launcher.py") (Join-Path $StageRoot "..\launcher.py") -Force
Write-Host "==> 完成"
