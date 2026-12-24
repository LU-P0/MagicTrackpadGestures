<#
.SYNOPSIS
    Instala automaticamente o driver MagicTrackpad2ForWindows (assinado pela Microsoft)
    e habilita AllowNonAdminAccess=1 para feedback haptico sem precisar rodar como Admin.
#>
$ErrorActionPreference = 'Stop'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "Solicitando permissao de Administrador..." -ForegroundColor Yellow
    Start-Process -FilePath 'powershell.exe' -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`"" -Verb RunAs
    exit 0
}

$arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }
Write-Host "Arquitetura detectada: $arch" -ForegroundColor Cyan

Write-Host "Consultando ultima release de vitoplantamura/MagicTrackpad2ForWindows..." -ForegroundColor Cyan
$ProgressPreference = 'SilentlyContinue'
$release = Invoke-RestMethod -Uri 'https://api.github.com/repos/vitoplantamura/MagicTrackpad2ForWindows/releases/latest' -Headers @{'User-Agent'='PowerShell'}
$pattern = "MT2FW11-$arch-.*-MSSigned\.zip"
$asset = $release.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1

if (-not $asset) {
    throw "Nenhum pacote Windows 11 ($arch) encontrado na release $($release.tag_name)."
}

$tmpDir = Join-Path $env:TEMP 'MT2FW_Install'
if (Test-Path $tmpDir) { Remove-Item -Recurse -Force $tmpDir }
New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null

$zipPath = Join-Path $tmpDir $asset.name
Write-Host "Baixando $($asset.name)..." -ForegroundColor Cyan
Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zipPath -UseBasicParsing

$extractDir = Join-Path $tmpDir 'extracted'
Expand-Archive -Path $zipPath -DestinationPath $extractDir -Force

$inf = Get-ChildItem -Path $extractDir -Recurse -Filter 'AmtPtpDevice.inf' | Select-Object -First 1
if (-not $inf) {
    throw "Arquivo AmtPtpDevice.inf nao encontrado no pacote baixado."
}

Write-Host "Instalando driver $($inf.FullName)..." -ForegroundColor Cyan
pnputil /add-driver "$($inf.FullName)" /install

Write-Host "Habilitando AllowNonAdminAccess=1 para feedback haptico..." -ForegroundColor Cyan
$keys = @(
    'HKLM:\SYSTEM\CurrentControlSet\Services\AmtPtpHidFilter\Parameters',
    'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\WUDF\Services\AmtPtpDeviceUsbUm\Parameters'
)
foreach ($k in $keys) {
    if (-not (Test-Path $k)) { New-Item -Path $k -Force | Out-Null }
    Set-ItemProperty -Path $k -Name 'AllowNonAdminAccess' -Value 1 -Type DWord
}

$devs = Get-PnpDevice -ErrorAction SilentlyContinue | Where-Object { $_.FriendlyName -match 'Apple Multi-touch Trackpad HID Filter' }
foreach ($d in $devs) {
    Write-Host "Reiniciando dispositivo: $($d.InstanceId)" -ForegroundColor Cyan
    pnputil /restart-device "$($d.InstanceId)" | Out-Null
}

Write-Host ""
Write-Host "Concluido! Agora execute 'Start Windows.bat' para abrir o Magic Trackpad Gestures." -ForegroundColor Green
Write-Host "Dica: se o nome antigo do trackpad continuar em Bluetooth, desligue e ligue o trackpad."
pause
