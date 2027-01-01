#requires -Version 5.1
<#
.SYNOPSIS
DubExpress portatil para Windows x64. Dubla um video local de EN para PT-BR.
.EXAMPLE
.\Dublar.ps1 -Video 'D:\Videos\minha cena.mp4' -TesteSegundos 30
.EXAMPLE
.\Dublar.ps1 -Video 'D:\Videos\minha cena.mp4' -TesteSegundos 60 -Completo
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
    # Depois do Dub, refaz as vozes com interpretacao (Chatterbox ONNX em CPU),
    # mixa com o fundo e gera outro MP4. Exige Python 3.12 x64 e cerca de 1,6 GB de modelo.
    [Parameter(ParameterSetName='Dublar')][switch]$Completo,
    # Opcional, com -Completo: arquivo GGUF de um modelo de linguagem local que revisa a traducao.
    [Parameter(ParameterSetName='Dublar')][string]$ModeloTexto,
    # Opcional, com -ModeloTexto: segundo modelo GGUF, maior, so para as falas problematicas e as intensas.
    [Parameter(ParameterSetName='Dublar')][string]$ModeloTextoMaior,
    [Parameter(ParameterSetName='Dublar')][string]$Direcao,
    [Parameter(ParameterSetName='Dublar')][string]$Protecao,
    [Parameter(ParameterSetName='Dublar')][switch]$SeguirMelodia,
    [switch]$Offline
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
    throw 'Esta entrada requer Windows x64.'
}
if ($PSCmdlet.ParameterSetName -eq 'Dublar') {
    if ($SeguirMelodia -and -not $Completo) { throw 'Use -SeguirMelodia com -Completo.' }
    if ($Protecao -and (-not $Completo -or $Qualidade -eq 'minimo' -or -not (Test-Path -LiteralPath $Protecao -PathType Leaf))) {
        throw 'Use -Protecao com -Completo, qualidade medio ou alto e um JSON local existente.'
    }
    if ($Direcao -and (-not $Completo -or -not (Test-Path -LiteralPath $Direcao -PathType Leaf))) {
        throw 'Use -Direcao com -Completo e um JSON local existente.'
    }
    if (-not (Test-Path -LiteralPath $Video -PathType Leaf)) {
        throw "Video local nao encontrado: $Video"
    }
    $entrada = (Get-Item -LiteralPath $Video).FullName
    if ([IO.Path]::GetExtension($entrada) -notin '.mp4','.mov','.mkv','.m4v','.webm','.avi') {
        throw 'Use um video MP4, MOV, MKV, M4V, WebM ou AVI.'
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

# No Windows PowerShell 5.1, stderr redirecionado pode interromper a funcao
# com ErrorActionPreference=Stop antes de o script examinar LASTEXITCODE.
function Testar-Modulos([string]$Python, [string[]]$Modulos) {
    $verificar = @'
import importlib, sys
try:
    for nome in sys.argv[1:]:
        importlib.import_module(nome)
except (ImportError, OSError) as erro:
    print(f'{nome}: {erro}')
    sys.exit(1)
'@
    & $Python -c $verificar @Modulos | Out-Host
    return ($LASTEXITCODE -eq 0)
}

function Obter-Python {
    # Ambiente proprio do modo completo, dentro da pasta do projeto.
    $venv = Join-Path $PSScriptRoot '.venv-onnx'
    $py = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        if ($Offline) { throw 'Ambiente Python ausente. Rode uma vez com -Completo e internet.' }
        if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
            throw 'Instale o Python 3.12 x64 com o Python Launcher (py) para usar -Completo.'
        }
        Write-Host 'Criando o ambiente Python do modo completo...'
        & py -3.12 -m venv $venv | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Nao foi possivel criar o ambiente. Confira se o Python 3.12 x64 esta instalado.' }
    }
    # Out-Host: a saida de um programa dentro de uma funcao viraria parte do valor devolvido.
    $modulos = @('onnxruntime', 'tokenizers', 'numpy', 'faster_whisper', 'scipy', 'parselmouth')
    if (-not (Testar-Modulos $py $modulos)) {
        if ($Offline) { throw 'Dependencias ausentes. Rode uma vez com -Completo e internet.' }
        Write-Host 'Instalando as dependencias do modo completo...'
        & $py -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements-onnx.txt') -r (Join-Path $PSScriptRoot 'requirements-conferencia.txt') -r (Join-Path $PSScriptRoot 'requirements-timbre.txt') | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'A instalacao das dependencias falhou. Veja a mensagem acima.' }
        if (-not (Testar-Modulos $py $modulos)) { throw 'Dependencias indisponiveis apos instalar. Veja o modulo acima.' }
    }
    return $py
}

function Executar-Completo([string]$Projeto, [string]$Destino, [string]$Origem) {
    $py = Obter-Python
    $voz = Join-Path $modelos 'chatterbox'
    $programa = Join-Path $PSScriptRoot 'completo.py'
    if (-not $Offline) {
        Write-Host 'Conferindo o modelo de voz e o reconhecedor (2,1 GB na primeira vez)...'
        & $py $programa --baixar-modelo $voz | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'O modelo de voz nao foi baixado por inteiro. Tente de novo em alguns minutos.' }
    }
    $extras = @()
    if ($ModeloTexto) {
        $gguf = (Resolve-Path -LiteralPath $ModeloTexto -ErrorAction Stop).Path
        if (-not (Testar-Modulos $py @('llama_cpp'))) {
            if ($Offline) { throw 'Falta o llama-cpp-python. Rode uma vez com -ModeloTexto e internet.' }
            Write-Host 'Instalando o leitor do modelo de texto...'
            & $py -m pip install --disable-pip-version-check --only-binary llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu -r (Join-Path $PSScriptRoot 'requirements-texto.txt') | Out-Host
            if ($LASTEXITCODE -ne 0) { throw 'A instalacao do llama-cpp-python falhou. Veja a mensagem acima.' }
            if (-not (Testar-Modulos $py @('llama_cpp'))) { throw 'Falha ao carregar llama_cpp.' }
        }
        $extras = @('--modelo-texto', $gguf)
        if ($ModeloTextoMaior) {
            $extras += @('--modelo-texto-maior', (Resolve-Path -LiteralPath $ModeloTextoMaior -ErrorAction Stop).Path)
            Write-Host 'Modo equilibrado: o modelo maior refaz so as falas problematicas (cerca de 90 segundos cada).'
        }
        Write-Host 'A traducao sera revisada com o contexto da cena. Conte cerca de 10 segundos por fala.'
    }
    if ($Protecao) { $extras += @('--protecao', (Resolve-Path -LiteralPath $Protecao).Path) }
    if ($SeguirMelodia) { $extras += @('--seguir-melodia') }
    if ($Direcao) { $extras += @('--direcao', (Resolve-Path -LiteralPath $Direcao).Path) }
    Write-Host 'Interpretando as falas. Em CPU, conte varios segundos por fala.'
    & $py $programa $Projeto $Destino --modelo-onnx $voz --video $Origem @extras | Out-Host
    # 0 = todas as falas; 2 = alguma ficou sem dublagem (o MP4 existe e o painel mostra qual).
    if ($LASTEXITCODE -notin 0,2) { throw "O modo completo encerrou com codigo $LASTEXITCODE. Veja a mensagem acima." }
    return $LASTEXITCODE
}

function Confirmar-Video([string]$Arquivo) {
    $fluxos = & $probe -v error -show_entries stream=codec_type -of json $Arquivo
    if ($LASTEXITCODE -ne 0) { throw "Nao foi possivel ler o arquivo $Arquivo" }
    $tipos = @((($fluxos -join ' ') | ConvertFrom-Json).streams | ForEach-Object { $_.codec_type })
    if ('video' -notin $tipos -or 'audio' -notin $tipos) {
        throw "O arquivo precisa conter imagem e audio: $Arquivo"
    }
}

# Variaveis somente para esta execucao. Preserva o ambiente do terminal.
$anterior = @{}
foreach ($chave in 'DUB_MODELS_DIR','DUB_PROJECTS_FILE','DUB_FFMPEG','PIP_CACHE_DIR','TMP','TEMP','PATH') {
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
    if ($Completo -and $Qualidade -ne 'minimo') {
        $final = Join-Path $saida 'previa-do-dub-sem-revisao.mp4'
    }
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
    Executar-Dub -Parametros $opcoes
    Confirmar-Video $final
    if (-not $Completo -or $Qualidade -eq 'minimo') {
        Write-Host "Video gerado: $final" -ForegroundColor Green
        Write-Host 'Para proteger canto e revisar idiomas pelo DubExpress use -Completo -Qualidade medio.'
    }
    if ($Completo) {
        if ($Qualidade -eq 'minimo') {
            Write-Warning 'O modo completo precisa da voz separada do fundo. Use -Qualidade medio ou alto.'
        } else {
            $env:DUB_FFMPEG = $ffmpeg
            $env:PIP_CACHE_DIR = Join-Path $raiz 'pacotes'
            $pastaCompleta = Join-Path $saida 'completo'
            $codigo = Executar-Completo -Projeto $projeto -Destino $pastaCompleta -Origem $entrada
            $interpretado = Join-Path $pastaCompleta 'dublado.pt-BR.mp4'
            Confirmar-Video $interpretado
            Write-Host "Video com voz interpretada: $interpretado" -ForegroundColor Green
            Write-Host ("Decisoes sobre canto, idioma e efeitos: " + (Join-Path $pastaCompleta 'conteudo.json'))
            if (Test-Path -LiteralPath (Join-Path $pastaCompleta 'painel.html')) {
                Write-Host ("Confira as falas: " + (Join-Path $pastaCompleta 'painel.html'))
            }
            if ($codigo -eq 2) { Write-Warning 'Alguma fala ficou sem dublagem. O painel mostra qual e por que.' }
        }
    }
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
