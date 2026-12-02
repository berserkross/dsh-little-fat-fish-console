<#
装配免安装包（portable zip）。

产物结构（和正式版一样）：

    DSHConsole\\
      DSHConsoleLauncher.exe      <- 用户双击这个
      current.txt                 <- 指向 app-<版本>
      app-<版本>\\DSHConsole.exe    <- 整套 onedir 运行时

为什么这么摆：升级＝再放一份 app-<新版本> 再改指针，回滚＝把指针改回去；
两份版本目录可以并存，升级失败不会把能用的那版覆盖掉。
#>
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$OutDir,
    [string]$NodeVersion = '22.14.0',
    [switch]$SkipNode
)

$ErrorActionPreference = 'Stop'

# PyInstaller 自己也会跑 PyInstaller：内存紧张时 OpenBLAS 会抢线程把子进程搞死
# （Child process died calling discover_hook_directories），所以在这里先钉死单线程。
# 同时按掉 TCL_LIBRARY / TK_LIBRARY —— 它们会把 tk 的库路径指到别的 Python 上。
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
Remove-Item Env:\TCL_LIBRARY -ErrorAction SilentlyContinue
Remove-Item Env:\TK_LIBRARY -ErrorAction SilentlyContinue

$repo = Split-Path -Parent $PSScriptRoot
if (-not $OutDir) { $OutDir = Join-Path $repo 'dist' }

$appExe = Join-Path $repo 'dist\\DSHConsole\\DSHConsole.exe'
if (-not (Test-Path $appExe)) {
    throw '还没有构建产物：先跑 py -3.11 -m PyInstaller --noconfirm DSHConsole.spec'
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$work = Join-Path $repo ".dsh-scratch\\pack-$Version-$stamp"
$stageRoot = Join-Path $work 'stage\\DSHConsole'
$appDir = Join-Path $stageRoot "app-$Version"
New-Item -ItemType Directory -Path $appDir -Force | Out-Null

Write-Host "== 复制 onedir 运行时 -> app-$Version"
Copy-Item -Path (Join-Path $repo 'dist\\DSHConsole\\*') -Destination $appDir -Recurse -Force

# 便携 node：装 DSH 时用它跑 npm，用户机器上没 node 也能装（离线包的前提）。
# 只挑 node.exe 与 npm 那一棵树，整包里的 corepack / npx 之类不进来。
if (-not $SkipNode) {
    $nodeDir = Join-Path $appDir 'tools\node'
    # 34 MB 的 zip 跨轮次复用，别每次重下（CI 上仍然是首次下载）。
    $cacheDir = Join-Path $repo '.dsh-scratch\node-cache'
    New-Item -ItemType Directory -Path $cacheDir -Force | Out-Null
    $nodeZip = Join-Path $cacheDir "node-v$NodeVersion-win-x64.zip"
    if ((Test-Path $nodeZip) -and ((Get-Item $nodeZip).Length -gt 30MB)) {
        Write-Host "== 便携 node v$NodeVersion（用缓存 $nodeZip）"
    } else {
        Write-Host "== 下载便携 node v$NodeVersion"
        # 用 curl 而不是 Invoke-WebRequest：PS 5.1 的 IE 引擎拉 34 MB 会超时。
        & curl.exe -sSL --retry 3 -o $nodeZip "https://nodejs.org/dist/v$NodeVersion/node-v$NodeVersion-win-x64.zip"
        if ($LASTEXITCODE -ne 0) { throw "下载便携 node 失败（curl exit $LASTEXITCODE）" }
    }
    $expanded = Join-Path $work 'node'
    # Expand-Archive 在内存紧张时会抛 OutOfMemoryException；ZipFile 是流式的。
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path $expanded) { Remove-Item -LiteralPath $expanded -Recurse -Force }
    [System.IO.Compression.ZipFile]::ExtractToDirectory($nodeZip, $expanded)
    $src = Join-Path $expanded "node-v$NodeVersion-win-x64"
    New-Item -ItemType Directory -Path $nodeDir -Force | Out-Null
    Copy-Item -Path (Join-Path $src 'node.exe') -Destination $nodeDir -Force
    $npmSrc = Join-Path $src 'node_modules\npm'
    if (-not (Test-Path $npmSrc)) { throw "node 包里没有 npm：$npmSrc" }
    $npmDst = Join-Path $nodeDir 'node_modules\npm'
    New-Item -ItemType Directory -Path $npmDst -Force | Out-Null
    Copy-Item -Path (Join-Path $npmSrc '*') -Destination $npmDst -Recurse -Force
    Write-Host ("便携 node: {0:N0} B（node.exe + npm）" -f ((Get-ChildItem $nodeDir -Recurse -File | Measure-Object Length -Sum).Sum))
}

Write-Host '== 构建启动器'
$launcherDist = Join-Path $work 'launcher-dist'
$launcherArgs = @(
    '-3.11', '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed',
    '--name', 'DSHConsoleLauncher', '--hidden-import', 'dshconsole.packaging',
    '--distpath', $launcherDist,
    '--workpath', (Join-Path $work 'launcher-build'),
    '--specpath', $work,
    (Join-Path $repo 'packaging\\launcher.py')
)
if (Get-Command py -ErrorAction SilentlyContinue) { $pyCmd = 'py' } else { $pyCmd = 'python' }
if ($pyCmd -eq 'python') { $launcherArgs = $launcherArgs | Where-Object { $_ -ne '-3.11' } }
& $pyCmd @launcherArgs
if ($LASTEXITCODE -ne 0) { throw "启动器构建失败（exit $LASTEXITCODE）" }
Copy-Item -Path (Join-Path $launcherDist 'DSHConsoleLauncher.exe') -Destination $stageRoot -Force

Write-Host "== 写指针 current.txt -> app-$Version"
Set-Content -Path (Join-Path $stageRoot 'current.txt') -Value "app-$Version" -Encoding ascii

$pointer = (Get-Content -Path (Join-Path $stageRoot 'current.txt') -Raw).Trim()
if (-not (Test-Path (Join-Path $stageRoot "$pointer\\DSHConsole.exe"))) {
    throw "指针写错了：$pointer 下面没有 DSHConsole.exe"
}

$zip = Join-Path $OutDir "DSHConsole-$Version-portable.zip"
if (Test-Path $zip) { Remove-Item -LiteralPath $zip -Force }
Write-Host "== 打包 $zip"
# 不用 Compress-Archive：它把整包读进内存，内存紧张时直接 OutOfMemoryException。
# ZipFile.CreateFromDirectory 走流式写入，同样的目录、同样的压缩级别。
Add-Type -AssemblyName System.IO.Compression.FileSystem
# includeBaseDirectory = $true：包内根目录是 DSHConsole\，与旧版 Compress-Archive 行为一致
[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $stageRoot, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)
if (-not (Test-Path $zip)) { throw "打包失败：没有生成 $zip" }

$item = Get-Item $zip
$hash = (Get-FileHash -Path $zip -Algorithm SHA256).Hash
Write-Host ''
Write-Host ('ZIP     : {0}' -f $item.FullName)
Write-Host ('SIZE    : {0:N0} B' -f $item.Length)
Write-Host ('SHA256  : {0}' -f $hash)
Write-Host ('STAGE   : {0}' -f $stageRoot)
Write-Host ('STAMP   : {0}' -f $stamp)
