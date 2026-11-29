<#
.SYNOPSIS
    Creates .env from .env.example and fills every CHANGE_ME value with a
    new random password.

.DESCRIPTION
    - Never overwrites an existing .env.
    - Never prints the generated passwords.
    - Passwords are 32 random letters/digits from a cryptographic generator.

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
if (Test-Path -LiteralPath $target) {
    Write-Host ".env already exists - leaving it unchanged."
    exit 0
}

$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()

function New-Secret {
    $secret = ''
    while ($secret.Length -lt 32) {
        $bytes = New-Object byte[] 48
        $rng.GetBytes($bytes)
        $secret += ([Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', '')
    }
    return $secret.Substring(0, 32)
}

$output = foreach ($line in (Get-Content -LiteralPath $example)) {
    if ($line -match '^([A-Z0-9_]+)=CHANGE_ME\s*$') {
        "$($Matches[1])=$(New-Secret)"
    } else {
        $line
    }
}

# UTF-8 without BOM and LF line endings, so Docker Compose reads it cleanly.
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($target, (($output -join "`n") + "`n"), $utf8NoBom)

Write-Host "Created .env with new random passwords (not displayed)."
Write-Host "Keep .env private. It is ignored by Git."
