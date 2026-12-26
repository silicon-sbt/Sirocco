<#
  Sirocco - one-click installer for Windows 10/11 x64

  One-liner (paste into PowerShell, press Enter):
    irm https://github.com/silicon-sbt/Sirocco/releases/latest/download/install.ps1 | iex

  Or download this file and run it:
    .\install.ps1                 install the latest full installer (recommended)
    .\install.ps1 -Lite           install the smaller one (mihomo core is downloaded on first run)
    .\install.ps1 -NoLaunch       do not start Sirocco after install
    .\install.ps1 -Version 0.2.0  install a specific version
    .\install.ps1 -Mirror https://gh-proxy.com/   use a GitHub download mirror

  What it does:
    1. downloads Sirocco-Setup.exe (or Sirocco-Setup-lite.exe) from the latest GitHub Release
    2. verifies its SHA-256 against SHA256SUMS.txt from the same release
    3. runs the installer silently (per-user install, no admin required)
    4. launches Sirocco

  No admin rights, no Python needed. Npcap (https://npcap.com) is still required
  for the data path and must be installed separately.
#>
[CmdletBinding()]
param(
    [switch]$Lite,
    [switch]$NoLaunch,
    [string]$Version = '',
    [string]$Mirror = ''
)

$script:Repo = 'silicon-sbt/Sirocco'
$script:Asset = if ($Lite) { 'Sirocco-Setup-lite.exe' } else { 'Sirocco-Setup.exe' }

function Get-DownloadUrls {
    param([string]$Base, [string]$Path, [string[]]$Mirrors)
    $urls = New-Object System.Collections.Generic.List[string]
    $urls.Add("$Base/$Path")
    foreach ($m in $Mirrors) {
        $urls.Add($m.TrimEnd('/') + '/' + "$Base/$Path")
    }
    return $urls
}

function Save-File {
    param([string]$Url, [string]$OutFile)
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        # PS 5.1 turns native stderr into a terminating error while
        # $ErrorActionPreference is Stop - keep it Continue here so a failed
        # attempt (e.g. direct GitHub blocked) falls through to the mirrors.
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $code = 1
        try {
            & $curl.Source -L --fail --retry 2 --retry-delay 1 --connect-timeout 20 --max-time 900 -s -S -o $OutFile $Url 2>$null
            $code = $LASTEXITCODE
        } catch {
            $code = 1
        } finally {
            $ErrorActionPreference = $prev
        }
        if ($code -eq 0 -and (Test-Path -LiteralPath $OutFile) -and ((Get-Item -LiteralPath $OutFile).Length -gt 0)) {
            return $true
        }
        Remove-Item -LiteralPath $OutFile -Force -ErrorAction SilentlyContinue
        return $false
    }
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $OutFile -TimeoutSec 900
        return ((Test-Path -LiteralPath $OutFile) -and ((Get-Item -LiteralPath $OutFile).Length -gt 0))
    } catch {
        Remove-Item -LiteralPath $OutFile -Force -ErrorAction SilentlyContinue
        return $false
    }
}

function Invoke-SiroccoInstall {
    $ErrorActionPreference = 'Stop'
    Write-Host ''
    Write-Host '  Sirocco installer' -ForegroundColor Cyan
    Write-Host '  -----------------' -ForegroundColor Cyan

    if (-not [Environment]::Is64BitOperatingSystem) {
        throw 'Sirocco requires 64-bit Windows (x64).'
    }

    $ver = $Version.Trim().TrimStart('v')
    $Base = if ($ver) {
        "https://github.com/$($script:Repo)/releases/download/v$ver"
    } else {
        "https://github.com/$($script:Repo)/releases/latest/download"
    }
    $Mirrors = @('https://gh-proxy.com/', 'https://ghproxy.net/', 'https://gh.llkk.cc/')
    if ($Mirror) { $Mirrors = @($Mirror) }

    $tmp = Join-Path $env:TEMP 'sirocco-install'
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $setup = Join-Path $tmp $script:Asset
    $sums = Join-Path $tmp 'SHA256SUMS.txt'
    Remove-Item -LiteralPath $setup -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $sums -Force -ErrorAction SilentlyContinue

    Write-Host "Downloading $($script:Asset) ..."
    $ok = $false
    foreach ($u in (Get-DownloadUrls -Base $Base -Path $script:Asset -Mirrors $Mirrors)) {
        if (Save-File -Url $u -OutFile $setup) { $ok = $true; break }
    }
    if (-not $ok) {
        throw "Could not download $($script:Asset). Check your network or proxy, or retry with a mirror: .\install.ps1 -Mirror https://gh-proxy.com/"
    }
    $sizeMb = [math]::Round((Get-Item -LiteralPath $setup).Length / 1MB, 1)
    Write-Host "  downloaded $sizeMb MB"

    $haveSums = $false
    foreach ($u in (Get-DownloadUrls -Base $Base -Path 'SHA256SUMS.txt' -Mirrors $Mirrors)) {
        if (Save-File -Url $u -OutFile $sums) { $haveSums = $true; break }
    }
    if ($haveSums) {
        $expected = $null
        foreach ($line in (Get-Content -LiteralPath $sums)) {
            if ($line -match '^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$' -and $Matches[2] -eq $script:Asset) {
                $expected = $Matches[1].ToLower()
            }
        }
        if (-not $expected) { throw "SHA256SUMS.txt has no entry for $($script:Asset)" }
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $setup).Hash.ToLower()
        if ($actual -ne $expected) {
            Remove-Item -LiteralPath $setup -Force -ErrorAction SilentlyContinue
            throw "SHA-256 mismatch for $($script:Asset). Download aborted."
        }
        Write-Host '  sha256 OK'
    } else {
        Write-Host '  (SHA256SUMS.txt not available - skipping checksum verification)' -ForegroundColor Yellow
    }

    try { Unblock-File -LiteralPath $setup -ErrorAction SilentlyContinue } catch { }

    Write-Host 'Installing ...'
    $p = Start-Process -FilePath $setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
    if ($p.ExitCode -ne 0) {
        throw "Installer exited with code $($p.ExitCode). You can run $setup manually."
    }

    $exe = Join-Path $env:LOCALAPPDATA 'Programs\Sirocco\Sirocco.exe'
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "Install finished but $exe was not found."
    }
    Write-Host "  installed to $exe"

    if (-not $NoLaunch) {
        Start-Process -FilePath $exe
        Write-Host '  Sirocco launched'
    }

    $npcap = (Test-Path -LiteralPath (Join-Path $env:SystemRoot 'System32\Npcap\wpcap.dll')) -or (Test-Path -LiteralPath (Join-Path $env:SystemRoot 'System32\wpcap.dll'))
    if (-not $npcap) {
        Write-Host ''
        Write-Host 'NOTE: Npcap was not found. Sirocco needs Npcap to capture console traffic.' -ForegroundColor Yellow
        Write-Host '      Install it (tick "Npcap" when installing Wireshark), then start Sirocco:' -ForegroundColor Yellow
        Write-Host '      https://npcap.com/#download' -ForegroundColor Yellow
    }

    try { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue } catch { }
    Write-Host ''
    Write-Host 'Done. Enjoy Sirocco.' -ForegroundColor Green
}

try {
    Invoke-SiroccoInstall
} catch {
    Write-Host ''
    Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
    Write-Host 'Nothing important was changed. For manual download see: https://github.com/silicon-sbt/Sirocco/releases' -ForegroundColor Red
}
