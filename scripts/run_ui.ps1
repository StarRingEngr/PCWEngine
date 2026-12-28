param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

# One-click launcher for the "第一次飞行" 3D demo.
# Builds the release pcw-headless binary if missing or older than the Rust sources,
# then starts `py -m pcw_ui` from the repository root.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    $exe = Join-Path $root "target\release\pcw-headless.exe"
    $needBuild = -not (Test-Path -LiteralPath $exe)
    if (-not $needBuild) {
        $exeTime = (Get-Item -LiteralPath $exe).LastWriteTimeUtc
        $inputs = @()
        foreach ($dir in @("crates\pcw-core\src", "crates\pcw-protocol\src", "crates\pcw-headless\src", "crates\pcw-render-host\src")) {
            $full = Join-Path $root $dir
            if (Test-Path -LiteralPath $full) {
                $inputs += Get-ChildItem -LiteralPath $full -Recurse -File -Include *.rs
            }
        }
        foreach ($f in @("Cargo.toml", "Cargo.lock", "crates\pcw-core\Cargo.toml", "crates\pcw-protocol\Cargo.toml", "crates\pcw-headless\Cargo.toml")) {
            $full = Join-Path $root $f
            if (Test-Path -LiteralPath $full) { $inputs += Get-Item -LiteralPath $full }
        }
        if ($inputs.Count -gt 0) {
            $latest = ($inputs | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1).LastWriteTimeUtc
            if ($latest -gt $exeTime) { $needBuild = $true }
        }
    }
    if ($needBuild) {
        Write-Host "[run_ui] building release pcw-headless ..."
        & cargo build --release -p pcw-headless
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    & py -m pcw_ui @Rest
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}