$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtime = Join-Path $root 'runtime-verified\electron.exe'
$icon = Join-Path $root 'home.ico'
$desktop = './home/ (2)'
$shortcutPath = Join-Path $desktop 'living-pet Room.lnk'
$legacy = Join-Path $desktop 'living-pet Room.url'
$backup = Join-Path $root '旧网页快捷方式.url'
$smoke = Join-Path $root 'profile\smoke\result.json'
if (!(Test-Path -LiteralPath $runtime -PathType Leaf)) { throw '独立运行时尚未就绪' }
$result = Get-Content -Raw -LiteralPath $smoke | ConvertFrom-Json
if (!($result.loaded -and $result.webgl -and $result.electron) -or @($result.errors).Count -gt 0) { throw '房间窗口验收未通过' }
if (Test-Path -LiteralPath $shortcutPath) { throw '桌面上已有同名软件快捷方式' }
if ((Test-Path -LiteralPath $legacy) -and ((Get-Content -Raw -LiteralPath $legacy).Trim() -notmatch '^\[InternetShortcut\]\r?\nURL=http://127\.0\.0\.1:13110/room/$')) { throw '原入口已被改动' }
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $runtime
$shortcut.Arguments = '"' + $root + '"'
$shortcut.WorkingDirectory = $root
$shortcut.Description = 'living-pet Room · 桌面版'
$shortcut.IconLocation = $icon + ',0'
$shortcut.Save()
$check = $shell.CreateShortcut($shortcutPath)
if ($check.TargetPath -ne $runtime -or $check.Arguments -ne ('"' + $root + '"')) { throw '桌面快捷方式目标不符' }
if (Test-Path -LiteralPath $legacy) {
    if (Test-Path -LiteralPath $backup) { throw '旧入口备份已存在' }
    Move-Item -LiteralPath $legacy -Destination $backup
}
Get-Item -LiteralPath $shortcutPath | Select-Object FullName,Length
