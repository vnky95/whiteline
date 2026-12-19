[CmdletBinding()]
param(
    [string]$Python = 'python',
    [string]$Iscc = 'ISCC.exe',
    [string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$state = if ($OutputPath) { $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath) }
         else { Join-Path $repo '.whiteline-local/windows-installer' }
$dist = Join-Path $state 'dist'
$name = 'Whiteline Desktop'

Push-Location $repo
try {
    $version = & $Python -c "import platform, sys; from whiteline import __version__; assert sys.platform == 'win32' and platform.machine() == 'AMD64', 'Use x64 Windows Python'; print(__version__)"
    if ($LASTEXITCODE -ne 0) { throw 'Could not read the Whiteline version from the build environment.' }
    $version = $version.Trim()
    if ($version -notmatch '^\d+\.\d+\.\d+(?:[a-zA-Z0-9.]+)?$') {
        throw "Unsupported installer version: $version"
    }

    New-Item -ItemType Directory -Path $state -Force | Out-Null
    $icon = Join-Path $state 'whiteline.ico'
    $logo = Join-Path $repo 'src/whiteline/assets/logo-white.svg'
    & $Python (Join-Path $PSScriptRoot 'build_icon.py') $logo $icon
    if ($LASTEXITCODE -ne 0) { throw 'Could not render the Windows icon.' }

    & $Python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name $name `
        --icon $icon --collect-data whiteline --distpath $dist --workpath (Join-Path $state 'work') --specpath $state `
        (Join-Path $PSScriptRoot 'desktop_launcher.py')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    $bundle = Join-Path $dist $name
    $notices = Join-Path $bundle 'licenses'
    New-Item -ItemType Directory -Path $notices | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo 'LICENSE') -Destination (Join-Path $notices 'Whiteline.txt')
    & $Python (Join-Path $PSScriptRoot 'bundle_notices.py') $notices
    if ($LASTEXITCODE -ne 0) { throw 'Could not bundle dependency notices.' }

    & $Iscc '/Qp' "/DAppVersion=$version" "/DBundlePath=$bundle" "/DOutputPath=$state" "/DAppIcon=$icon" `
        (Join-Path $PSScriptRoot 'whiteline.iss')
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed.' }

    Get-FileHash -Algorithm SHA256 (Join-Path $state "Whiteline-Desktop-$version-Windows-x64-Setup.exe")
} finally {
    Pop-Location
}
