#requires -Version 5.1
<#
.SYNOPSIS
DubExpress portatil para Windows x64. Dubla um video local de EN para PT-BR.
.EXAMPLE
.\Dublar.ps1 -Video 'D:\Videos\minha cena.mp4' -TesteSegundos 30
.EXAMPLE
.\Dublar.ps1 -Preparar -Qualidade medio
.EXAMPLE
.\Dublar.ps1 -Video 'D:\Videos\minha cena.mp4' -Offline
#>
[CmdletBinding(DefaultParameterSetName = 'Dublar')]
param(
    [Parameter(Mandatory, Position=0, ParameterSetName='Dublar')]
    [ValidateNotNullOrEmpty()][string]$Video,
    [Parameter(Mandatory, ParameterSetName='Preparar')][switch]$Preparar,
    [Parameter(Mandatory, ParameterSetName='Diagnostico')][switch]$Diagnostico,
    [ValidateSet('minimo','medio','alto')][string]$Qualidade = 'medio',
    [Parameter(ParameterSetName='Dublar')]
    [ValidateSet('auto','pm_alex','pm_santa','pf_dora')][string]$Voz = 'auto',
    [Parameter(ParameterSetName='Dublar')]
    [ValidateRange(1,600)][int]$TesteSegundos,
    [Parameter(ParameterSetName='Dublar')]
    [ValidateNotNullOrEmpty()][string]$LegendaIngles,
    [Parameter(Mandatory, ParameterSetName='Projeto')]
    [ValidateNotNullOrEmpty()][string]$Projeto,
    [Parameter(ParameterSetName='Projeto')]
    [ValidateSet('Revisar','Duvidas','Vozes','Comparar','Elenco','Perfil','Atribuir',
                 'Confirmar','Traduzir','TrocarVoz','Renomear','Adicionar','Redublar')]
    [string]$Acao = 'Revisar',
    [Parameter(ParameterSetName='Projeto')][ValidateNotNullOrEmpty()][string]$Fala,
    [Parameter(ParameterSetName='Projeto')][ValidateNotNullOrEmpty()][string]$Personagem,
    [Parameter(ParameterSetName='Projeto')][ValidateNotNullOrEmpty()][string]$Valor,
    [switch]$Offline
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
    throw 'Esta entrada requer Windows x64.'
}
if ($PSCmdlet.ParameterSetName -eq 'Dublar') {
    if (-not (Test-Path -LiteralPath $Video -PathType Leaf)) {
        throw "Video local nao encontrado: $Video"
    }
    $entrada = (Get-Item -LiteralPath $Video).FullName
    if ([IO.Path]::GetExtension($entrada) -notin '.mp4','.mov','.mkv','.m4v','.webm','.avi') {
        throw 'Use um video MP4, MOV, MKV, M4V, WebM ou AVI.'
    }
}

if ($LegendaIngles) {
    if ($TesteSegundos) { throw 'Use a legenda com o video inteiro para manter os tempos.' }
    if (-not (Test-Path -LiteralPath $LegendaIngles -PathType Leaf) -or
        [IO.Path]::GetExtension($LegendaIngles) -notin '.srt','.vtt') {
        throw 'Escolha uma legenda local em ingles (SRT ou VTT).'
    }
    $LegendaIngles = (Get-Item -LiteralPath $LegendaIngles).FullName
}
if ($PSCmdlet.ParameterSetName -eq 'Projeto') {
    foreach ($nome in 'project.json','characters.json','segments.json') {
        if (-not (Test-Path -LiteralPath (Join-Path $Projeto $nome) -PathType Leaf)) {
            throw "Projeto incompleto. Falta $nome."
        }
    }
    $Projeto = (Get-Item -LiteralPath $Projeto).FullName
    $necessarios = @{
        Fala = @('Atribuir','Confirmar','Traduzir','Comparar')
        Personagem = @('Atribuir','TrocarVoz','Renomear','Perfil')
        Valor = @('Traduzir','TrocarVoz','Renomear','Adicionar')
    }
    foreach ($campo in $necessarios.Keys) {
        if ($Acao -in $necessarios[$campo]) {
            if ([string]::IsNullOrWhiteSpace($PSBoundParameters[$campo])) { throw "Informe -$campo para $Acao." }
        } elseif ($PSBoundParameters.ContainsKey($campo)) {
            throw "O parametro -$campo nao se aplica a $Acao."
        }
    }
}

$versao = '0.6.3'
$pacote = "dub-cli-$versao-windows-x64"
$url = "https://github.com/LJCGJ/Dub_Aud_Vid/releases/download/v$versao/$pacote.zip"
$sha = '2efc3d622f768e96e7ea2e82b8f13a0cb2afad22d7e2d2565c9fb2f79eedf1f6'
$raiz = Join-Path $PSScriptRoot '.dub-portatil'
$bin = Join-Path $raiz $pacote
$dub = Join-Path $bin 'dub.exe'
$ffmpeg = Join-Path $bin 'ffmpeg.exe'
$probe = Join-Path $bin 'ffprobe.exe'
$temporarios = Join-Path $raiz 'temp'
$modelos = Join-Path $raiz 'modelos'
$Qualidade = $Qualidade.ToLowerInvariant()
$Voz = $Voz.ToLowerInvariant()

function Confirmar-Pacote([string]$Pasta) {
    foreach ($arquivo in 'dub.exe','ffmpeg.exe','ffprobe.exe') {
        if (-not (Test-Path -LiteralPath (Join-Path $Pasta $arquivo) -PathType Leaf)) {
            throw "Pacote incompleto. Falta $arquivo em $Pasta."
        }
    }
}

function Obter-Ferramentas {
    if (Test-Path -LiteralPath $bin) {
        Confirmar-Pacote $bin
        return
    }
    if ($Offline) { throw 'Ferramentas ausentes. Rode .\Dublar.ps1 -Preparar com acesso autorizado a internet.' }
    $etapa = Join-Path $temporarios ([guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($etapa)
    try {
        $zip = Join-Path $etapa 'cli.zip'
        Write-Host "Baixando o Dub CLI $versao para a pasta do projeto (134 MB)..."
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
        if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $sha) {
            throw 'O SHA-256 do pacote diverge do publicado. A extracao foi cancelada.'
        }
        Expand-Archive -LiteralPath $zip -DestinationPath $etapa
        $extraido = Join-Path $etapa $pacote
        Confirmar-Pacote $extraido
        [IO.Directory]::Move($extraido, $bin)
    } finally {
        # Remove apenas a pasta temporaria exclusiva desta tentativa.
        Remove-Item -LiteralPath $etapa -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Executar-Dub([string[]]$Parametros) {
    & $dub @Parametros
    if ($LASTEXITCODE -ne 0) {
        throw "O Dub encerrou com codigo $LASTEXITCODE em '$($Parametros[0])'. Veja a mensagem acima."
    }
}

function Confirmar-Video([string]$Arquivo) {
    $fluxos = & $probe -v error -show_entries stream=codec_type -of json $Arquivo
    if ($LASTEXITCODE -ne 0) { throw "Nao foi possivel ler o arquivo $Arquivo" }
    $tipos = @((($fluxos -join ' ') | ConvertFrom-Json).streams | ForEach-Object { $_.codec_type })
    if ('video' -notin $tipos -or 'audio' -notin $tipos) {
        throw "O arquivo precisa conter imagem e audio: $Arquivo"
    }
}

function Operar-Projeto {
    # A CLI nativa faz as edicoes sob trava e invalida so o audio afetado.
    if ($Acao -in 'Comparar','Redublar') {
        $destino = Join-Path (Join-Path $PSScriptRoot 'resultados') ([guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($destino)
        if ($Acao -eq 'Comparar') {
            $arquivo = Join-Path $destino 'comparacao.html'
            Executar-Dub -Parametros @('compare','--project',$Projeto,'--line',$Fala,'--html',$arquivo)
        } else {
            $arquivo = Join-Path $destino 'redublado.pt-BR.mp4'
            Executar-Dub -Parametros @('project','redub',$Projeto,'--cpu','--out',$arquivo)
            Confirmar-Video $arquivo
        }
        Write-Host "Resultado: $arquivo"
        return
    }
    $comandos = @{
        Revisar = @('project','show',$Projeto,'--lines')
        Duvidas = @('project','ask',$Projeto,'--list')
        Vozes = @('project','voices')
        Elenco = @('compare','--project',$Projeto,'--characters')
        Perfil = @('project','tune',$Projeto,$Personagem)
        Atribuir = @('project','assign',$Projeto,$Fala,$Personagem)
        Confirmar = @('project','confirm',$Projeto,$Fala)
        Traduzir = @('project','text',$Projeto,$Fala,'--',$Valor)
        TrocarVoz = @('project','voice',$Projeto,$Personagem,$Valor)
        Renomear = @('project','rename',$Projeto,$Personagem,'--',$Valor)
        Adicionar = @('project','add',$Projeto,'--',$Valor)
    }
    Executar-Dub -Parametros $comandos[$Acao]
}

# Variaveis somente para esta execucao. Preserva o ambiente do terminal.
$anterior = @{}
foreach ($chave in 'DUB_MODELS_DIR','DUB_PROJECTS_FILE','TMP','TEMP','PATH') {
    $anterior[$chave] = [Environment]::GetEnvironmentVariable($chave, 'Process')
}
try {
    [void][IO.Directory]::CreateDirectory($temporarios)
    [void][IO.Directory]::CreateDirectory($modelos)
    $env:TEMP = $temporarios
    $env:TMP = $temporarios
    $env:DUB_MODELS_DIR = $modelos
    $env:DUB_PROJECTS_FILE = Join-Path $raiz 'projetos.json'
    Obter-Ferramentas
    $env:PATH = "$bin;$env:PATH"
    if ($PSCmdlet.ParameterSetName -eq 'Projeto') {
        Operar-Projeto
        return
    }
    if ($Diagnostico) {
        Executar-Dub -Parametros @('doctor')
        Executar-Dub -Parametros @('models','path')
        return
    }
    if (-not $Preparar) { Confirmar-Video $entrada }
    if (-not $Offline) {
        Write-Host "Conferindo os modelos do nivel $Qualidade. Somente os que faltam serao baixados."
        Executar-Dub -Parametros @('models','download','--quality',$Qualidade)
    } elseif ($Preparar) {
        throw 'Escolha -Preparar para baixar os modelos ou -Diagnostico -Offline para consultar o ambiente.'
    }
    if ($Preparar) {
        Write-Host "Tudo pronto. Modelos em $modelos"
        return
    }

    $id = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,6)
    $saida = Join-Path (Join-Path $PSScriptRoot 'resultados') $id
    [void][IO.Directory]::CreateDirectory($saida)
    $projeto = Join-Path $saida 'projeto'
    $final = Join-Path $saida 'dublado.pt-BR.mp4'
    Write-Host "Pasta desta execucao: $saida"

    if ($TesteSegundos) {
        $trecho = Join-Path $saida 'trecho.mp4'
        & $ffmpeg -nostdin -v error -n -i $entrada -t $TesteSegundos -map 0:v:0 -map 0:a:0 -c:v libx264 -preset veryfast -crf 19 -c:a aac $trecho
        if ($LASTEXITCODE -ne 0) { throw 'Nao foi possivel criar o trecho de teste.' }
        $entrada = $trecho
    }

    $opcoes = @(
        'video', $entrada, '--out', $final, '--work-dir', $projeto,
        '--from', 'en', '--to', 'pt-BR', '--quality', $Qualidade,
        '--device', 'cpu', '--performance', 'balanced', '--no-online-subs',
        '--transcriber', 'native', '--translator', 'native', '--tts-impl', 'native',
        '--voice', $Voz, '--max-speed', '1.08', '--content', 'auto'
    )
    if ($LegendaIngles) { $opcoes += @('--subs',$LegendaIngles) }
    Executar-Dub -Parametros $opcoes
    Confirmar-Video $final
    Write-Host "Video gerado: $final" -ForegroundColor Green
    # O relatorio e opcional. Uma falha na comparacao nao invalida o MP4.
    if ($Qualidade -ne 'minimo' -and (Test-Path -LiteralPath (Join-Path $projeto 'segments.json'))) {
        $ondas = Join-Path $saida 'sincronia.html'
        try {
            Executar-Dub -Parametros @('compare','--project',$projeto,'--wave',$ondas)
            Write-Host "Compare as ondas: $ondas"
        } catch {
            Write-Warning "O MP4 foi criado, mas o relatorio nao ficou pronto. $_"
        }
    }
} finally {
    foreach ($chave in $anterior.Keys) {
        [Environment]::SetEnvironmentVariable($chave, $anterior[$chave], 'Process')
    }
}
