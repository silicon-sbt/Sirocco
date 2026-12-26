<#
  Sirocco - one-click installer for Windows 10/11 x64

  One-liner (paste into PowerShell, press Enter):
    irm https://github.com/silicon-sbt/Sirocco/releases/latest/download/install.ps1 | iex

  Or download this file and run it:
    .\install.ps1                 install the latest full installer (recommended)
    .\install.ps1 -Lite           install the smaller one (mihomo core is downloaded on first run)
    .\install.ps1 -NoLaunch       do not start Sirocco after install
    .\install.ps1 -SkipPrereq     do not auto-install WebView2 / Npcap
    .\install.ps1 -Version 0.2.2  install a specific version
    .\install.ps1 -Mirror https://gh-proxy.com/   use a GitHub download mirror

  What it does:
    1. downloads Sirocco-Setup.exe (or Sirocco-Setup-lite.exe) from the latest GitHub Release
    2. verifies its SHA-256 against SHA256SUMS.txt from the same release
    3. runs the installer silently (per-user install, no admin required)
    4. prerequisites (unless -SkipPrereq):
       - WebView2 Runtime missing -> installs Microsoft's Evergreen Bootstrapper silently
       - Npcap missing -> downloads the official installer from npcap.com and opens its
         setup wizard (Npcap's free edition has no silent switch and may not be bundled;
         expect a UAC prompt - click Install, the script continues afterwards)
    5. launches Sirocco

  No Python needed. Only Npcap needs admin rights (its own installer asks for UAC).
#>
[CmdletBinding()]
param(
    [switch]$Lite,
    [switch]$NoLaunch,
    [switch]$SkipPrereq,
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

function Get-ProxyList {
    $out = @()
    foreach ($n in 'HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy', 'ALL_PROXY', 'all_proxy') {
        $v = [Environment]::GetEnvironmentVariable($n)
        if ($v) { $out += $v }
    }
    try {
        $v = Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -ErrorAction SilentlyContinue
        if ($v -and $v.ProxyEnable -eq 1 -and $v.ProxyServer) {
            $s = [string]$v.ProxyServer
            if ($s -match '=') {
                $https = $null; $any = $null
                foreach ($part in $s.Split(';')) {
                    if ($part -match '^https?=(.+)$') {
                        $any = $Matches[1]
                        if ($part -match '^https=') { $https = $Matches[1] }
                    }
                }
                if ($https) { $out += ('http://' + ($https -replace '^https?://', '')) }
                elseif ($any) { $out += ('http://' + ($any -replace '^https?://', '')) }
            } else {
                $out += ($s -replace '^https?://', 'http://')
            }
        }
    } catch { }
    return @($out | Select-Object -Unique)
}

function Save-File {
    param([string]$Url, [string]$OutFile)
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    $proxies = @(Get-ProxyList)
    if ($curl) {
        # PS 5.1 turns native stderr into a terminating error while
        # $ErrorActionPreference is Stop - keep it Continue here so a failed
        # attempt falls through to the next transport / mirror.
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $targets = @()
        foreach ($px in $proxies) { $targets += $px }
        $targets += ''   # direct (last)
        foreach ($px in $targets) {
            $code = 1
            try {
                if ($px) {
                    # --speed-limit/--speed-time: abort stalled transfers quickly so we
                    # fail over to the next mirror instead of hanging for minutes.
                    & $curl.Source -L --fail --retry 1 --retry-delay 1 --connect-timeout 15 --speed-limit 2048 --speed-time 12 --max-time 600 -s -S -x $px -o $OutFile $Url 2>$null
                } else {
                    & $curl.Source -L --fail --retry 1 --retry-delay 1 --connect-timeout 15 --speed-limit 2048 --speed-time 12 --max-time 600 -s -S -o $OutFile $Url 2>$null
                }
                $code = $LASTEXITCODE
            } catch {
                $code = 1
            }
            if ($code -eq 0 -and (Test-Path -LiteralPath $OutFile) -and ((Get-Item -LiteralPath $OutFile).Length -gt 0)) {
                $ErrorActionPreference = $prev
                return $true
            }
            Remove-Item -LiteralPath $OutFile -Force -ErrorAction SilentlyContinue
        }
        $ErrorActionPreference = $prev
    }
    # fallback: Invoke-WebRequest (uses the system proxy / WinINET automatically)
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $OutFile -TimeoutSec 600
        return ((Test-Path -LiteralPath $OutFile) -and ((Get-Item -LiteralPath $OutFile).Length -gt 0))
    } catch {
        Remove-Item -LiteralPath $OutFile -Force -ErrorAction SilentlyContinue
        return $false
    }
}

function Test-WebView2Installed {
    $keys = @(
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
        'HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
        'HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    )
    foreach ($k in $keys) {
        if (Test-Path -LiteralPath $k) { return $true }
    }
    return $false
}

function Test-NpcapInstalled {
    if (Test-Path -LiteralPath (Join-Path $env:SystemRoot 'System32\Npcap\wpcap.dll')) { return $true }
    if (Test-Path -LiteralPath (Join-Path $env:SystemRoot 'System32\wpcap.dll')) { return $true }
    return $false
}

function Get-NpcapUrl {
    try {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $html = (Invoke-WebRequest -UseBasicParsing -Uri 'https://npcap.com/' -TimeoutSec 20).Content
        } finally {
            $ErrorActionPreference = $prev
        }
        $ms = [regex]::Matches($html, 'npcap-(\d+(?:\.\d+)+)\.exe')
        if ($ms.Count -gt 0) {
            $vers = @()
            foreach ($m in $ms) { $vers += $m.Groups[1].Value }
            $best = $vers | Sort-Object { [version]$_ } -Descending | Select-Object -First 1
            if ($best) { return "https://npcap.com/dist/npcap-$best.exe" }
        }
    } catch { }
    return 'https://npcap.com/dist/npcap-1.90.exe'
}

function Install-WebView2Prereq {
    if (Test-WebView2Installed) { return }
    Write-Host 'WebView2 Runtime not found - installing (silent, needs internet) ...'
    $wv = Join-Path $tmp 'MicrosoftEdgeWebview2Setup.exe'
    if (Save-File -Url 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $wv) {
        try {
            $prev = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            $p = Start-Process -FilePath $wv -ArgumentList '/silent', '/install' -Wait -PassThru
            $ErrorActionPreference = $prev
            Write-Host ("  WebView2 bootstrapper exit code: " + $p.ExitCode)
        } catch {
            Write-Host ("  WARN: WebView2 install: " + $_.Exception.Message) -ForegroundColor Yellow
        }
    } else {
        Write-Host '  WARN: could not download WebView2 bootstrapper' -ForegroundColor Yellow
    }
    if (-not (Test-WebView2Installed)) {
        Write-Host '  WARN: WebView2 still missing - install it from https://developer.microsoft.com/microsoft-edge/webview2/' -ForegroundColor Yellow
    }
}

function Install-NpcapPrereq {
    if (Test-NpcapInstalled) { return }
    Write-Host ''
    Write-Host 'Npcap is not installed (required for capture/injection; free edition is not bundled).' -ForegroundColor Yellow
    $np = Join-Path $tmp 'npcap-setup.exe'
    $url = Get-NpcapUrl
    Write-Host "  downloading official Npcap installer: $url"
    if (-not (Save-File -Url $url -OutFile $np)) {
        Write-Host '  WARN: could not download Npcap installer. Get it at https://npcap.com/#download' -ForegroundColor Yellow
        return
    }
    try { Unblock-File -LiteralPath $np -ErrorAction SilentlyContinue } catch { }
    Write-Host '  launching Npcap setup wizard (UAC / admin required; click Install, then this continues) ...' -ForegroundColor Yellow
    try {
        $p2 = Start-Process -FilePath $np -PassThru
        $p2.WaitForExit()
        Write-Host ("  Npcap setup exit code: " + $p2.ExitCode)
    } catch {
        Write-Host ("  WARN: could not launch Npcap setup: " + $_.Exception.Message) -ForegroundColor Yellow
    }
    if (-not (Test-NpcapInstalled)) {
        Write-Host '  NOTE: Npcap is still not detected. Install it from https://npcap.com/#download, then start Sirocco.' -ForegroundColor Yellow
        Write-Host '        (Or later in Sirocco > First setup > one-click install Npcap.)' -ForegroundColor Yellow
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

    if (-not $SkipPrereq) {
        Install-WebView2Prereq
        Install-NpcapPrereq
    }

    if (-not $NoLaunch) {
        Start-Process -FilePath $exe
        Write-Host '  Sirocco launched'
    }

    try { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue } catch { }
    Write-Host ''
    Write-Host 'Done. Enjoy Sirocco.' -ForegroundColor Green
}

if (-not $env:SIROCCO_INSTALL_NO_RUN) {
    try {
        Invoke-SiroccoInstall
    } catch {
        Write-Host ''
        Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
        Write-Host 'Nothing important was changed. For manual download see: https://github.com/silicon-sbt/Sirocco/releases' -ForegroundColor Red
    }
}
