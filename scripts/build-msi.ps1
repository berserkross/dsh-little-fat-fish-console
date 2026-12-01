<#
.SYNOPSIS
  用便携 WiX 3.14 把装配好的 stage 打成 MSI（每用户安装，不需要管理员）。

.DESCRIPTION
  heat 收文件 -> candle 编译 -> light 链接。工具都在 .dsh-scratch\wix 下的便携二进制里，
  不装任何系统组件；stage 来自 scripts/pack.ps1 的产物（或直接指定 -StageDir）。
#>
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$StageDir,
    [string]$WixDir,
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if (-not $WixDir) { $WixDir = Join-Path $repo '.dsh-scratch\wix' }
if (-not $OutDir) { $OutDir = Join-Path $repo 'dist' }

if (-not $StageDir) {
    $found = Get-ChildItem -Path (Join-Path $repo '.dsh-scratch') -Directory -Filter "pack-$Version-*" |
        Sort-Object Name -Descending | Select-Object -First 1
    if (-not $found) { throw '找不到 stage：先跑 scripts/pack.ps1 -Version ' + $Version }
    $StageDir = Join-Path $found.FullName 'stage\DSHConsole'
}
if (-not (Test-Path (Join-Path $StageDir 'DSHConsoleLauncher.exe'))) {
    throw "stage 不对：$StageDir 里没有 DSHConsoleLauncher.exe"
}

$icon = Join-Path $repo 'DeepSeekChan [256x256].ico'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$work = Join-Path $repo ".dsh-scratch\msi-$Version-$stamp"
$objDir = Join-Path $work 'obj'
New-Item -ItemType Directory -Path $objDir -Force | Out-Null

# light 会拿 %TEMP% 去建带 ACL 的临时目录；受管 shell 里那一步会被拒（Win32Exception），
# 所以把 TMP/TEMP 指到草稿目录再调用工具。
$env:TMP = Join-Path $work 'tmp'
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Path $env:TMP -Force | Out-Null

Write-Host '== heat 收集文件清单'
$filesWxs = Join-Path $work 'files.wxs'
& (Join-Path $WixDir 'heat.exe') dir $StageDir -cg AppFiles -gg -g1 -sfrag -srd -dr INSTALLFOLDER -var var.SourceDir -out $filesWxs
if ($LASTEXITCODE -ne 0) { throw "heat 失败（exit $LASTEXITCODE）" }

Write-Host '== candle 编译'
$productWxs = Join-Path $repo 'installer\product.wxs'
# 中文文案放在 wxl 里（Codepage=936），wxs 保持纯 ASCII —— 否则 light 会按 1252 报 LGHT0311。
$locFile = Join-Path $repo 'installer\strings.wxl'
& (Join-Path $WixDir 'candle.exe') -nologo -arch x64 "-dVersion=$Version" "-dSourceDir=$StageDir" "-dIconPath=$icon" -out "$objDir\\" $productWxs $filesWxs
if ($LASTEXITCODE -ne 0) { throw "candle 失败（exit $LASTEXITCODE）" }

Write-Host '== light 链接'
$msi = Join-Path $OutDir "DSHConsole-$Version.msi"
if (Test-Path $msi) { Remove-Item -LiteralPath $msi -Force }
& (Join-Path $WixDir 'light.exe') -nologo -ext WixUIExtension -cultures:en-us -loc $locFile -sice:ICE38 -sice:ICE43 -sice:ICE59 -sice:ICE64 -sice:ICE91 -out $msi (Join-Path $objDir 'product.wixobj') (Join-Path $objDir 'files.wixobj')
if ($LASTEXITCODE -ne 0) { throw "light 失败（exit $LASTEXITCODE）" }

$item = Get-Item $msi
Write-Host ''
Write-Host ('MSI     : {0}' -f $item.FullName)
Write-Host ('SIZE    : {0:N0} B' -f $item.Length)
Write-Host ('SHA256  : {0}' -f (Get-FileHash -Path $msi -Algorithm SHA256).Hash)
Write-Host ('STAGE   : {0}' -f $StageDir)
Write-Host ('WORK    : {0}' -f $work)