# CrossLab agent installer for Windows 10 (1803) or newer and Windows Server 2019 or newer. Made by the server for the
# command on the dashboard, which checks this file's SHA-256 before running it as administrator.
param([Parameter(Mandatory = $true)][string]$Token, [switch]$NoEnforce)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Server = '@@SERVER@@'
$Ca = '@@CA@@'
$ZipSha256 = '@@ZIP_SHA256@@'
$PyVersion = '3.12.10'

$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Open Terminal as Administrator and run the command again.' }

# Only a Python installed for all users: the service runs as SYSTEM and cannot use someone's own copy.
function Find-Python {
    foreach ($root in 'HKLM:\SOFTWARE\Python\PythonCore', 'HKLM:\SOFTWARE\WOW6432Node\Python\PythonCore') {
        foreach ($k in @(Get-ChildItem $root -ErrorAction SilentlyContinue)) {
            $dir = (Get-ItemProperty (Join-Path $k.PSPath 'InstallPath') -ErrorAction SilentlyContinue).'(default)'
            if (-not $dir) { continue }
            $exe = Join-Path $dir 'python.exe'
            if (Test-Path $exe) {
                & $exe -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 9))' 2>$null
                if ($LASTEXITCODE -eq 0) { return $exe }
            }
        }
    }
}

$tmp = Join-Path $env:TEMP ('crosslab-' + [guid]::NewGuid())
New-Item -ItemType Directory $tmp | Out-Null
try {
    $py = Find-Python
    if (-not $py) {
        Write-Host '==> Installing Python'
        $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }
        $setup = Join-Path $tmp 'python.exe'
        & curl.exe -fsS "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-$arch.exe" -o $setup
        if ($LASTEXITCODE) { throw 'Python could not be downloaded from python.org' }
        $sig = Get-AuthenticodeSignature $setup
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notlike '*O=Python Software Foundation*') { throw 'The Python installer is not signed by the Python Software Foundation; nothing was installed.' }
        $p = Start-Process $setup -ArgumentList '/quiet', 'InstallAllUsers=1', 'PrependPath=0', 'Include_test=0' -Wait -PassThru
        if ($p.ExitCode -notin 0, 3010) { throw "The Python installer stopped with code $($p.ExitCode)" }
        $py = Find-Python
        if (-not $py) { throw 'Python was installed but cannot be found' }
    }
    Write-Host '==> Downloading the agent'
    $zip = Join-Path $tmp 'agent.zip'
    # The certificate is private, so the checksum in this file is what proves the download is right.
    & curl.exe -fsSk "$Server/agent/v1/installer.zip" -o $zip
    if ($LASTEXITCODE) { throw 'The CrossLab server cannot be reached' }
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $ZipSha256) { throw 'The download is damaged or was changed. Make a new command on the dashboard.' }
    Expand-Archive $zip $tmp
    Write-Host '==> Installing'
    $extra = if ($NoEnforce) { @('--no-enforce') } else { @() }
    & $py (Join-Path $tmp 'crosslab-agent\install.py') --server $Server --token $Token --ca $Ca @extra
    if ($LASTEXITCODE) { throw "The agent was not installed (code $LASTEXITCODE)" }
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
