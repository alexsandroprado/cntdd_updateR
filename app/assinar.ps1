<#
.SYNOPSIS
    Assina o cntddupdateR.exe e o updater.ps1 com um certificado de assinatura de código.

.DESCRIPTION
    Execute depois de gerar o executável (pyinstaller --noconfirm cntddupdateR.spec),
    a partir da pasta app, em um PowerShell:

      powershell -ExecutionPolicy Bypass -File .\assinar.ps1
          Usa o certificado de assinatura de código válido instalado no Windows.

      powershell -ExecutionPolicy Bypass -File .\assinar.ps1 -Pfx C:\certificados\contabilidados.pfx
          Usa um arquivo .pfx (o script pede a senha).

      powershell -ExecutionPolicy Bypass -File .\assinar.ps1 -CriarAutoassinado
          Cria um certificado autoassinado válido por 5 anos e assina com ele.

      powershell -ExecutionPolicy Bypass -File .\assinar.ps1 -Scripts "C:\site\updater.ps1"
          Assina também scripts do PowerShell (por exemplo, o updater.ps1 do site).

    Importante: um certificado autoassinado apenas renova a assinatura que o updater.ps1 já
    tinha (a anterior venceu em 28/10/2026). Ele NÃO identifica o editor no aviso do Windows
    (UAC) nem reduz os alertas do SmartScreen nos computadores dos alunos. Para isso é preciso
    um certificado emitido por uma autoridade certificadora ou o programa gratuito da
    SignPath Foundation para projetos de código aberto.

    Arquivos assinados não podem ser editados depois: qualquer alteração em um script
    assinado exige rodar este script de novo.

    Os executáveis publicados no GitHub são compilados pelo GitHub Actions e, quando a
    SignPath estiver configurada, assinados por ela (veja .github/workflows/compilar.yml).
    Este script serve para assinar cópias locais.
#>
param(
    [string]$Pfx,
    [string]$Thumbprint,
    [switch]$CriarAutoassinado,
    [string]$Exe = "dist\cntddupdateR.exe",
    [string[]]$Scripts = @(),
    [string]$Timestamp = "http://timestamp.digicert.com"
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

if ($CriarAutoassinado) {
    $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject "CN=Contabilidados" `
        -CertStoreLocation Cert:\CurrentUser\My -NotAfter (Get-Date).AddYears(5) `
        -KeyAlgorithm RSA -KeyLength 3072 -HashAlgorithm SHA256
    Write-Host "Certificado autoassinado criado: $($cert.Thumbprint)"
}
elseif ($Pfx) {
    $senha = Read-Host "Senha do arquivo .pfx" -AsSecureString
    $cert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new(
        (Resolve-Path -LiteralPath $Pfx).Path, $senha)
}
else {
    $certs = @(Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
        Where-Object { $_.NotAfter -gt (Get-Date) -and $_.HasPrivateKey })
    if ($Thumbprint) { $certs = @($certs | Where-Object { $_.Thumbprint -eq $Thumbprint }) }
    if ($certs.Count -eq 0) {
        throw "Nenhum certificado de assinatura de código válido foi encontrado. Use -Pfx, -Thumbprint ou -CriarAutoassinado."
    }
    $cert = $certs | Sort-Object NotAfter -Descending | Select-Object -First 1
}

Write-Host ("Certificado: {0}, válido até {1}" -f $cert.Subject, $cert.NotAfter.ToString("dd/MM/yyyy"))
Write-Host ""

foreach ($arquivo in @($Exe) + $Scripts) {
    if (-not (Test-Path -LiteralPath $arquivo)) {
        Write-Warning "Arquivo não encontrado, nada assinado: $arquivo"
        continue
    }
    $null = Set-AuthenticodeSignature -LiteralPath $arquivo -Certificate $cert `
        -TimestampServer $Timestamp -HashAlgorithm SHA256
    $verificacao = Get-AuthenticodeSignature -LiteralPath $arquivo
    Write-Host ("{0}" -f $arquivo)
    Write-Host ("  Assinado por: {0}" -f $verificacao.SignerCertificate.Subject)
    Write-Host ("  Situação:     {0}" -f $verificacao.Status)
    if ($verificacao.Status -ne "Valid") {
        Write-Host ("  Observação:   {0}" -f $verificacao.StatusMessage)
    }
}

Write-Host ""
Write-Host "Com certificado autoassinado, a situação 'UnknownError' é esperada: a assinatura foi"
Write-Host "aplicada, mas o Windows não reconhece o emissor. Com certificado de uma autoridade"
Write-Host "certificadora, a situação deve ser 'Valid'."
