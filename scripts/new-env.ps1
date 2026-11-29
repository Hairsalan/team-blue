<#
.SYNOPSIS
    Creates .env from .env.example, or adds settings that are missing from
    an existing .env. Every CHANGE_ME value gets a new random secret.

.DESCRIPTION
    - Never changes or removes a setting that already exists in .env.
    - Never prints the generated secrets.
    - Secrets are random letters/digits from a cryptographic generator:
      32 characters for passwords, 64 for DJANGO_SECRET_KEY, 16 for the
      demonstration sign-in passwords (BLUEPORTAL_DEMO_*_PASSWORD).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$example  = Join-Path $repoRoot '.env.example'
$target   = Join-Path $repoRoot '.env'

if (-not (Test-Path -LiteralPath $example)) {
    throw ".env.example not found at $example"
}

$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()

function New-Secret([int]$Length = 32) {
    $secret = ''
    while ($secret.Length -lt $Length) {
        $bytes = New-Object byte[] 48
        $rng.GetBytes($bytes)
        $secret += ([Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', '')
    }
    return $secret.Substring(0, $Length)
}

function Resolve-Line([string]$Line) {
    if ($Line -match '^([A-Z0-9_]+)=CHANGE_ME\s*$') {
        $name = $Matches[1]
        $length = 32
        if ($name -like '*SECRET_KEY') { $length = 64 }
        # Demo sign-in passwords are typed by people: shorter, still random.
        if ($name -like '*_DEMO_*_PASSWORD') { $length = 16 }
        return "$name=$(New-Secret $length)"
    }
    return $Line
}

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$exampleLines = Get-Content -LiteralPath $example

if (-not (Test-Path -LiteralPath $target)) {
    # Fresh .env: copy the template, filling in secrets.
    $output = foreach ($line in $exampleLines) { Resolve-Line $line }
    # UTF-8 without BOM and LF line endings, so Docker Compose reads it cleanly.
    [System.IO.File]::WriteAllText($target, (($output -join "`n") + "`n"), $utf8NoBom)
    Write-Host "Created .env with new random secrets (not displayed)."
    Write-Host "Keep .env private. It is ignored by Git."
    exit 0
}

# Existing .env: append only the settings it does not have yet.
$existingKeys = @{}
foreach ($line in (Get-Content -LiteralPath $target)) {
    if ($line -match '^([A-Z0-9_]+)=') { $existingKeys[$Matches[1]] = $true }
}
$added = @()
foreach ($line in $exampleLines) {
    if ($line -match '^([A-Z0-9_]+)=' -and -not $existingKeys.ContainsKey($Matches[1])) {
        $added += Resolve-Line $line
    }
}
if ($added.Count -eq 0) {
    Write-Host ".env already has every setting - left unchanged."
    exit 0
}

$current = [System.IO.File]::ReadAllText($target)
if ($current.Length -gt 0 -and -not $current.EndsWith("`n")) { $current += "`n" }
$current += "`n# ---- Added by new-env.ps1 ----`n" + ($added -join "`n") + "`n"
[System.IO.File]::WriteAllText($target, $current, $utf8NoBom)

$names = $added | ForEach-Object { ($_ -split '=', 2)[0] }
Write-Host "Added missing settings to .env (secret values not displayed):"
$names | ForEach-Object { Write-Host "  $_" }
