<#
.SYNOPSIS
    Trusts (or removes trust in) BluePortal's local certificate authority for
    YOUR Windows user, so browsers accept https://blueportal.localhost and
    https://sso.blueportal.localhost without warnings.

.DESCRIPTION
    Caddy creates a private certificate authority (CA) on first start. Its PUBLIC
    root certificate is exported to certs\blueportal-local-ca.crt by the
    "caddy-ca-export" service. This script shows the certificate's details and
    imports it into Cert:\CurrentUser\Root (no administrator rights needed).
    Windows will ask you to confirm with a security warning: check that the
    thumbprint shown there matches the one printed by this script.

    Only this computer's Caddy can issue certificates from this CA; its private
    key never leaves the caddy_data Docker volume. Remove the trust when you no
    longer need it (-Remove).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\certs\trust-local-ca.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\certs\trust-local-ca.ps1 -Remove
#>
[CmdletBinding()]
param([switch]$Remove)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$certPath = Join-Path $repoRoot 'certs\blueportal-local-ca.crt'

if (-not (Test-Path -LiteralPath $certPath)) {
    throw "Not found: $certPath. Start the stack first (docker compose up -d), which exports it."
}

$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($certPath)
Write-Host "BluePortal local root CA"
Write-Host "  Subject    : $($cert.Subject)"
Write-Host "  Valid until: $($cert.NotAfter)"
Write-Host "  Thumbprint : $($cert.Thumbprint)"

$existing = Get-ChildItem Cert:\CurrentUser\Root | Where-Object { $_.Thumbprint -eq $cert.Thumbprint }

if ($Remove) {
    if ($existing) {
        $existing | Remove-Item
        Write-Host "Removed from Current User > Trusted Root Certification Authorities."
    } else {
        Write-Host "Not installed - nothing to remove."
    }
    exit 0
}

if ($existing) {
    Write-Host "Already trusted for this Windows user."
    exit 0
}

Import-Certificate -FilePath $certPath -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
Write-Host "Trusted for this Windows user. Restart your browser, then open https://blueportal.localhost"
