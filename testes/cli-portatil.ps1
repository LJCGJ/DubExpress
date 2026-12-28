# Teste no Windows PowerShell 5.1. Usa uma pasta vazia, sem midia do usuario.
$ErrorActionPreference = 'Stop'
$destino = Join-Path ([IO.Path]::GetTempPath()) ("Dub teste " + [guid]::NewGuid().ToString('N'))
$original = Join-Path (Split-Path $PSScriptRoot -Parent) 'Dublar.ps1'
$scriptCli = Join-Path $destino 'Dublar.ps1'
$ambiente = @{}
foreach ($chave in 'PATH','TEMP','TMP','DUB_MODELS_DIR','DUB_PROJECTS_FILE') {
    $ambiente[$chave] = [Environment]::GetEnvironmentVariable($chave,'Process')
}
function Testar-Ambiente {
    foreach ($chave in $ambiente.Keys) {
        if ($ambiente[$chave] -cne [Environment]::GetEnvironmentVariable($chave,'Process')) {
            throw "Variavel modificada: $chave"
        }
    }
}
try {
    [void][IO.Directory]::CreateDirectory($destino)
    Copy-Item -LiteralPath $original -Destination $scriptCli
    try {
        & $scriptCli -Video (Join-Path $destino 'ausente.mp4')
        throw 'O script aceitou um arquivo inexistente.'
    } catch {
        if ($_.Exception.Message -notlike 'Video local nao encontrado*') { throw }
    }
    try {
        & $scriptCli -Diagnostico -Offline
        throw 'O script ignorou o modo offline.'
    } catch {
        if ($_.Exception.Message -notlike 'Ferramentas ausentes*') { throw }
    }
    Testar-Ambiente
    & $scriptCli -Diagnostico
    Testar-Ambiente
    & $scriptCli -Diagnostico -Offline
    Testar-Ambiente
    $pacote = Join-Path $destino '.dub-portatil\dub-cli-0.6.3-windows-x64'
    $motor = Join-Path $pacote 'dub.exe'
    $ajuda = (& $motor video --help) -join ' '
    if ($LASTEXITCODE -ne 0) { throw 'Falha em dub video --help' }
    foreach ($opcao in '--work-dir','--quality','--max-speed','--no-online-subs','--tts-impl','--voice') {
        if (-not $ajuda.Contains($opcao)) { throw "Opcao ausente: $opcao" }
    }
    $amostra = Join-Path $destino 'cena de teste.mp4'
    & (Join-Path $pacote 'ffmpeg.exe') -v error -f lavfi -i 'color=c=gray:s=320x240:d=2' -f lavfi -i 'anullsrc=r=24000:cl=mono' -t 2 -c:v libx264 -c:a aac $amostra
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao preparar video de teste.' }
    # Sem modelos, o teste deve chegar ao motor nativo e falhar apenas nessa etapa.
    try {
        & $scriptCli -Video $amostra -TesteSegundos 1 -Offline
        throw 'Dublou sem modelos em uma pasta limpa.'
    } catch {
        if ($_.Exception.Message -notlike "O Dub encerrou com codigo * em 'video'*") { throw }
        if ($_.Exception.Message -like 'O Dub encerrou com codigo 2 em*') { throw 'Argumentos da CLI recusados.' }
    }
    Testar-Ambiente
    $trechos = @(Get-ChildItem -LiteralPath (Join-Path $destino 'resultados') -Filter 'trecho.mp4' -Recurse)
    if ($trechos.Count -ne 1 -or $trechos[0].Length -eq 0) { throw 'O trecho de teste nao foi gerado.' }
    Write-Host 'OK: pacote, ambiente, opcoes, corte e modo offline.'
} finally {
    if (Test-Path -LiteralPath $destino) { Remove-Item -LiteralPath $destino -Recurse -Force }
}
