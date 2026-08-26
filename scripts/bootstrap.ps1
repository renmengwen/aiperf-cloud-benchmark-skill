[CmdletBinding()]
param(
    [string]$RuntimeDir,
    [switch]$SkipSelfTest,
    [switch]$ForceReinstall
)

$ErrorActionPreference = 'Stop'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$bootstrap = Join-Path $scriptDir 'bootstrap.py'
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    $python = Get-Command py -ErrorAction SilentlyContinue
}

$arguments = @($bootstrap)
if ($RuntimeDir) { $arguments += @('--runtime-dir', $RuntimeDir) }
if ($SkipSelfTest) { $arguments += '--skip-self-test' }
if ($ForceReinstall) { $arguments += '--force-reinstall' }

if ($python) {
    & $python.Source @arguments
    exit $LASTEXITCODE
}

$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    $resolvedRuntime = if ($RuntimeDir) {
        [IO.Path]::GetFullPath($RuntimeDir)
    } elseif ($env:AIPERF_SKILL_RUNTIME_DIR) {
        [IO.Path]::GetFullPath($env:AIPERF_SKILL_RUNTIME_DIR)
    } else {
        Join-Path $env:LOCALAPPDATA 'aiperf-cloud-benchmark'
    }
    $binDir = Join-Path $resolvedRuntime 'bin'
    New-Item -ItemType Directory -Force -Path $binDir | Out-Null
    $existingUv = Join-Path $binDir 'uv.exe'
    if (Test-Path -LiteralPath $existingUv -PathType Leaf) {
        $uv = Get-Item -LiteralPath $existingUv
    } else {
        $arch = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
        if ($arch -eq 'X64') {
            $asset = 'uv-x86_64-pc-windows-msvc.zip'
            $expected = '4c4d49d8738847d9b71ba319e49a5688c93eac0fe6204b1df24e98528dddf39a'
        } elseif ($arch -eq 'Arm64') {
            $asset = 'uv-aarch64-pc-windows-msvc.zip'
            $expected = '724279317fee6e5fa8ad1908e4eba2bbe764ef1ece5b3f4597927b62b1fe562a'
        } else {
            throw "Automatic uv installation does not support Windows architecture: $arch"
        }
        $temporary = Join-Path ([IO.Path]::GetTempPath()) ("aiperf-bootstrap-" + [guid]::NewGuid())
        New-Item -ItemType Directory -Path $temporary | Out-Null
        try {
            $archive = Join-Path $temporary $asset
            $url = "https://github.com/astral-sh/uv/releases/download/0.12.5/$asset"
            Write-Host "Downloading verified uv 0.12.5 from $url"
            Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
            $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash.ToLowerInvariant()
            if ($actual -ne $expected) { throw "uv archive checksum mismatch: $actual" }
            Expand-Archive -LiteralPath $archive -DestinationPath $temporary
            $downloaded = Get-ChildItem -LiteralPath $temporary -Recurse -File -Filter 'uv.exe' | Select-Object -First 1
            if (-not $downloaded) { throw 'Downloaded uv archive did not contain uv.exe' }
            Copy-Item -LiteralPath $downloaded.FullName -Destination $existingUv -Force
            $uv = Get-Item -LiteralPath $existingUv
        } finally {
            Remove-Item -LiteralPath $temporary -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

$uvExecutable = if ($uv.Source) { $uv.Source } else { $uv.FullName }
& $uvExecutable run --no-project --python 3.11 $bootstrap @($arguments | Select-Object -Skip 1)
exit $LASTEXITCODE
