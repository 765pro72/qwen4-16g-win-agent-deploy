#Requires -Version 5.1
param(
    [string]$HostAddr = '127.0.0.1',
    [int]$Port = 18301,
    [int]$Context = 8192,
    [int]$Threads = 6,
    [int]$Parallel = 4,
    [int]$MaxPredict = 1024,
    [string]$Device = '',
    [switch]$UseGpu,
    [switch]$UseECores,
    [string]$Affinity = '',
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$server = Join-Path $root 'llama\llama-server.exe'
$model  = Join-Path $root 'models\Hy-MT3-1.8B-Q8_0.gguf'

if (!(Test-Path -LiteralPath $server)) { throw "Missing llama-server.exe: $server" }
if (!(Test-Path -LiteralPath $model))  { throw "Missing model file: $model" }

$logicalCpus = [Environment]::ProcessorCount
$maskInt = [int64]0
if ($Affinity) {
    $trimAff = $Affinity.Trim()
    if ($trimAff -match '^0x[0-9a-fA-F]+$') {
        $maskInt = [Convert]::ToInt64($trimAff, 16)
    } elseif ($trimAff -match '^\d+$') {
        $maskInt = [Int64]$trimAff
    } else {
        throw "Invalid -Affinity value '$Affinity' (expected hex like 0xFF000 or positive integer)."
    }
    if ($maskInt -le 0) {
        throw "Invalid -Affinity value '$Affinity': mask must be > 0."
    }
} elseif ($UseECores) {
    $maskInt = if ($logicalCpus -ge 20) { [int64]0xFF000 } else { [int64]0xF000 }
    if (!$PSBoundParameters.ContainsKey('Threads')) {
        $Threads = if ($logicalCpus -ge 20) { 8 } else { 4 }
    }
}

if ($maskInt -gt 0) {
    if ($logicalCpus -lt 63) {
        $allMask = ([int64]1 -shl $logicalCpus) - 1
        $clamped = $maskInt -band $allMask
        if ($clamped -eq 0) {
            throw ("Affinity mask 0x{0:X} has no valid CPUs for {1} logical processors." -f $maskInt, $logicalCpus)
        }
        $maskInt = $clamped
    }
}

# Official Hy-MT3-1.8B recommended sampling parameters
$argsList = @(
    '-m', $model,
    '--alias', 'Hy-MT3-1.8B',
    '--host', $HostAddr,
    '--port', "$Port",
    '-c', "$Context",
    '-t', "$Threads",
    '-fa', 'on',
    '--jinja',
    '--temp', '0.7',
    '--top-p', '0.6',
    '--top-k', '20',
    '--repeat-penalty', '1.05',
    '--reasoning-budget', '0',
    '-np', "$Parallel",
    '-n', "$MaxPredict"
)

if ($UseGpu) {
    # Optional GPU mode (or Intel iGPU via -Device Vulkan1) when Qwen4 is not using it
    $argsList += @('-fit', 'on', '-fitt', '512', '-fitc', "$Context")
    if ($Device) { $argsList += @('-dev', $Device) }
} else {
    # Default CPU-only mode: 0 VRAM used so Qwen4 keeps full RX 9070 XT VRAM
    $argsList += @('-ngl', '0')
}

$modeText = if ($UseGpu) {
    if ($Device) { "GPU Mode ($Device, 0 P-core contention)" } else { "GPU Mode" }
} else {
    "CPU Mode (0 VRAM)"
}
$affText = if ($maskInt -gt 0) { ("Affinity 0x{0:X}, {1}T" -f $maskInt, $Threads) } else { "${Threads}T" }

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Hy-MT3-1.8B (Q8_0) - $modeText | $affText | ${Parallel}x parallel" -ForegroundColor Cyan
Write-Host " Web UI : http://$HostAddr`:$Port/" -ForegroundColor Green
Write-Host " API    : http://$HostAddr`:$Port/v1  (Model: Hy-MT3-1.8B)" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Cyan

if (!$NoBrowser) {
    Start-Job -ScriptBlock {
        param($url)
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Seconds 1
            try {
                $r = Invoke-RestMethod -Uri "$url/health" -TimeoutSec 2 -ErrorAction Stop
                if ($r.status -eq 'ok') { Start-Process $url; break }
            } catch {}
        }
    } -ArgumentList "http://$HostAddr`:$Port" | Out-Null
}

$code = 0
$curProc = [System.Diagnostics.Process]::GetCurrentProcess()
$origAff = $curProc.ProcessorAffinity
try {
    if ($maskInt -gt 0) {
        $curProc.ProcessorAffinity = [IntPtr]::new($maskInt)
    }
    & $server @argsList
    $code = $LASTEXITCODE
} finally {
    if ($maskInt -gt 0) {
        $curProc.ProcessorAffinity = $origAff
    }
}
exit $code
