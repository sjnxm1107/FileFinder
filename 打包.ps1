# 文件快找 —— 一键打包成单个 exe
# 用法（仓库根目录）：
#   powershell -ExecutionPolicy Bypass -File 打包.ps1
#   powershell -ExecutionPolicy Bypass -File 打包.ps1 -Shortcut   # 另外建一个桌面快捷方式
#
# 产物：.\dist\文件快找.exe
# 构建中间文件放在 .\_build\，失败时留在那儿方便看。

param(
    [switch]$Shortcut
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $here

$py = 'C:\Windows\py.exe'
if (-not (Test-Path -LiteralPath $py)) { $py = 'py' }

$work = Join-Path $here '_build'
$dist = Join-Path $here 'dist'
# 不清 _build：PyInstaller 带 --noconfirm 会自己覆盖；失败时中间文件正好留着看。

& $py -m PyInstaller `
    --noconfirm --clean --onefile --noconsole `
    --name '文件快找' `
    --icon (Join-Path $here 'icon.ico') `
    --version-file (Join-Path $here '版本信息.txt') `
    --add-data ((Join-Path $here 'web') + ';web') `
    --collect-all pywebview `
    --collect-all clr_loader `
    --collect-all pythonnet `
    --hidden-import clr `
    --workpath $work --distpath $dist --specpath $work `
    (Join-Path $here 'desktop.py')

$exe = Join-Path $dist '文件快找.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    Write-Host "打包失败，请检查上方日志。中间文件留在：$work"
    exit 1
}

Write-Host "打包完成：$exe"

if ($Shortcut) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $lnk = Join-Path $desktop '文件快找.lnk'
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($lnk)
    $sc.TargetPath = $exe
    $sc.WorkingDirectory = $dist
    $sc.IconLocation = "$exe,0"
    $sc.Description = '文件快找 · 本地文件检索'
    $sc.Save()
    Write-Host "桌面快捷方式已创建：$lnk"
}
