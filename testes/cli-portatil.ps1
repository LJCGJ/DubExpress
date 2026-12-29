# Teste no Windows PowerShell 5.1. Usa uma pasta vazia, sem midia do usuario.
param([switch]$Completo)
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
    try {
        & $scriptCli -Projeto $destino -Offline
        throw 'Aceitou uma pasta sem projeto.'
    } catch {
        if ($_.Exception.Message -notlike 'Projeto incompleto*') { throw }
    }
    & $scriptCli -Diagnostico
    Testar-Ambiente
    & $scriptCli -Diagnostico -Offline
    Testar-Ambiente
    $pacote = Join-Path $destino '.dub-portatil\dub-cli-0.6.3-windows-x64'
    $motor = Join-Path $pacote 'dub.exe'
    $ajuda = (& $motor video --help) -join ' '
    if ($LASTEXITCODE -ne 0) { throw 'Falha em dub video --help' }
    foreach ($opcao in '--work-dir','--quality','--max-speed','--no-online-subs','--tts-impl','--voice','--subs') {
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
        if ($_.Exception.Message -notlike 'O Dub encerrou com codigo 1 em*') { throw 'Argumentos da CLI recusados.' }
    }
    Testar-Ambiente
    $trechos = @(Get-ChildItem -LiteralPath (Join-Path $destino 'resultados') -Filter 'trecho.mp4' -Recurse)
    if ($trechos.Count -ne 1 -or $trechos[0].Length -eq 0) { throw 'O trecho de teste nao foi gerado.' }
    # Confere a duracao com o FFprobe. O erro esperado por falta de modelos
    # nao deve ser o ultimo codigo nativo entregue ao executor do CI.
    $probe = Join-Path $pacote 'ffprobe.exe'
    $duracao = & $probe -v error -show_entries format=duration -of csv=p=0 $trechos[0].FullName
    if ($LASTEXITCODE -ne 0 -or [math]::Abs([double]$duracao - 1.0) -gt 0.1) {
        throw "Duracao inesperada no corte: $duracao"
    }
    Write-Host 'OK: pacote, ambiente, opcoes, corte e modo offline.'

    if ($Completo) {
        # Fixture sintetica do Windows. Sem videos, segredos ou vozes do usuario.
        Add-Type -AssemblyName System.Speech
        $fala = Join-Path $destino 'fala.wav'
        $narrador = New-Object System.Speech.Synthesis.SpeechSynthesizer
        try {
            $narrador.SetOutputToWaveFile($fala)
            $narrador.Speak('The door is open. We should leave this place before the storm arrives.')
        } finally {
            $narrador.Dispose()
        }
        $cena = Join-Path $destino 'cena em ingles.mp4'
        & (Join-Path $pacote 'ffmpeg.exe') -v error -f lavfi -i 'color=c=blue:s=320x240:d=9' -i $fala -af 'adelay=500:all=1,apad' -t 9 -c:v libx264 -c:a aac $cena
        if ($LASTEXITCODE -ne 0) { throw 'Erro ao criar a cena sintetica.' }
        & $scriptCli -Preparar -Qualidade medio
        & $scriptCli -Video $cena -Qualidade medio -Offline
        Testar-Ambiente
        $saidas = @(Get-ChildItem -LiteralPath (Join-Path $destino 'resultados') -Filter 'dublado.pt-BR.mp4' -Recurse)
        if ($saidas.Count -ne 1) { throw 'Falta o MP4 final.' }
        $mapa = & $probe -v error -show_entries stream=codec_type -of csv=p=0 $saidas[0].FullName
        if ($LASTEXITCODE -ne 0 -or @($mapa | Where-Object { $_ -match '^audio' }).Count -lt 2) {
            throw 'Esperava a dublagem e o original em faixas separadas.'
        }
        $json = Join-Path $saidas[0].DirectoryName 'projeto\segments.json'
        $linhas = Get-Content -Raw -Encoding UTF8 -LiteralPath $json | ConvertFrom-Json
        $traduzidas = @($linhas | Where-Object { $_.target_text -and $_.source_text -ne $_.target_text -and $_.dub_end })
        if (-not $traduzidas.Count) { throw 'Nenhuma fala traduzida e posicionada.' }
        $projeto = Split-Path $json -Parent
        & $scriptCli -Projeto $projeto -Offline
        & $scriptCli -Projeto $projeto -Acao Duvidas -Offline
        try {
            & $scriptCli -Projeto $projeto -Acao Traduzir -Fala 1 -Offline
            throw 'Aceitou traduzir sem texto.'
        } catch {
            if ($_.Exception.Message -notlike 'Informe -Valor*') { throw }
        }
        $antes = (Get-FileHash -LiteralPath $saidas[0].FullName).Hash
        & $scriptCli -Projeto $projeto -Acao Traduzir -Fala 1 -Valor 'A porta abriu.' -Offline
        $editadas = Get-Content -Raw -Encoding UTF8 -LiteralPath $json | ConvertFrom-Json
        if ($editadas[0].target_text -ne 'A porta abriu.') { throw 'Falha ao editar a fala.' }
        & $scriptCli -Projeto $projeto -Acao Redublar -Offline
        $novos = @(Get-ChildItem -LiteralPath (Join-Path $destino 'resultados') -Filter 'redublado.pt-BR.mp4' -Recurse)
        if ($novos.Count -ne 1 -or (Get-FileHash -LiteralPath $saidas[0].FullName).Hash -ne $antes) {
            throw 'Esperava nova versao sem alterar o primeiro MP4.'
        }
        Testar-Ambiente
        Write-Host "OK: MP4 com duas faixas de audio e $($traduzidas.Count) fala(s) traduzida(s)."
    }
} finally {
    if (Test-Path -LiteralPath $destino) { Remove-Item -LiteralPath $destino -Recurse -Force }
}
