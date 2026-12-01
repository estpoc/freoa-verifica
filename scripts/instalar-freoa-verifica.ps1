# Instala FREOA Verifica; Python 3.11+. O padrão de -Versao é o __version__ do repositório na release.
# A attestation é obrigatória; -SemAttestation pula a verificação e grava attestation_verificada: false.
param(
    [string]$Versao = "1.4.0a11",
    [switch]$SemAttestation,
    [switch]$SemAgendamento,
    [switch]$PermitirAdministrador
)
$ErrorActionPreference = "Stop"
# O aviso de versão nova do pip sai em stderr; com a saída redirecionada, o Windows PowerShell o trata como erro (0092).
$env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
$env:PIP_NO_INPUT = "1"

# Detection happens before any installation/home write (0085 §4).
# Identidade de pacote pela API WinRT do Windows PowerShell, sem compilar C# (a compilação grava em %TEMP% e falha
# com caminho longo) nem emitir P/Invoke dinâmico (padrão bloqueado por EDR corporativo). Achados de 15/11/2026.
function Test-CurrentPackage {
    if ($PSVersionTable.PSEdition -eq "Core") {
        # PowerShell 7 não projeta WinRT; o README manda usar o Windows PowerShell. O doctor alerta home virtualizado.
        Write-Warning "Deteccao de pacote MSIX indisponivel no PowerShell 7; use o Windows PowerShell."
        return $false
    }
    try {
        $null = [Windows.ApplicationModel.Package, Windows.ApplicationModel, ContentType = WindowsRuntime]::Current
        return $true
    } catch {
        $e = $_.Exception
        while ($e) { if ($e.HResult -eq -2147009196) { return $false }; $e = $e.InnerException }  # APPMODEL_ERROR_NO_PACKAGE
        throw
    }
}

# Sem desvio: a 0085 §4 não prevê instalação deliberada no armazenamento virtualizado.
# Função chamada pelo nome (não por `&`): a única invocação `&` do script fica em Invoke-NativeChecked.
function Invoke-ForaDoPacoteMsix {
    try {
        if (Test-CurrentPackage) {
            if ($env:FV_INSTALL_RELAUNCHED) { throw "O processo relancado ainda esta em pacote MSIX" }
            # USERPROFILE is shared with the uncontained process; no installation state lives here.
            $runDir = Join-Path $env:USERPROFILE ("freoa-instalar-" + [guid]::NewGuid().ToString("N"))
            New-Item -ItemType Directory -Path $runDir | Out-Null
            $log = Join-Path $runDir "instalacao.log"
            $exitFile = Join-Path $runDir "exit.txt"
            $scriptLiteral = $PSCommandPath.Replace("'", "''")
            $versionLiteral = $Versao.Replace("'", "''")
            $logLiteral = $log.Replace("'", "''")
            $exitLiteral = $exitFile.Replace("'", "''")
            $attArg = if ($SemAttestation) { " -SemAttestation" } else { "" }
            if ($SemAgendamento) { $attArg += " -SemAgendamento" }
            if ($PermitirAdministrador) { $attArg += " -PermitirAdministrador" }
            $bootstrap = @"
`$env:FV_INSTALL_RELAUNCHED = '1'
`$code = 1
try {
    & '$scriptLiteral' -Versao '$versionLiteral'$attArg *> '$logLiteral'
    if (`$null -ne `$LASTEXITCODE) { `$code = `$LASTEXITCODE } elseif (`$?) { `$code = 0 }
} catch {
    `$_ | Out-String | Add-Content -LiteralPath '$logLiteral' -Encoding UTF8
} finally {
    [System.IO.File]::WriteAllText('$exitLiteral', [string]`$code)
}
exit `$code
"@
            $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($bootstrap))
            $shell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
            $command = "`"$shell`" -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -EncodedCommand $encoded"
            $created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $command }
            if ($created.ReturnValue -ne 0 -or -not $created.ProcessId) { throw "Win32_Process.Create recusou o relancamento" }
            $deadline = (Get-Date).AddHours(2)
            while (-not (Test-Path -LiteralPath $exitFile)) {
                if ((Get-Date) -gt $deadline) { throw "Tempo esgotado aguardando instalacao; log: $log" }
                Start-Sleep -Milliseconds 500
                $running = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $($created.ProcessId)"
                if (-not $running -and -not (Test-Path -LiteralPath $exitFile)) { throw "Instalador terminou sem codigo; log: $log" }
            }
            if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log | Write-Output }
            $code = [int](Get-Content -LiteralPath $exitFile -Raw)
            exit $code
        }
    } catch {
        Write-Error "Nao foi possivel instalar fora do pacote MSIX. Use o terminal comum (PowerShell). $_" -ErrorAction Continue
        exit 1
    }
}
Invoke-ForaDoPacoteMsix


function Invoke-NativeChecked {
    param([string]$Etapa, [string]$Comando, [string[]]$Argumentos)
    # Quem decide a falha é o código de saída: stderr de programa nativo (avisos do pip, progresso do gh) não para a
    # instalação, mesmo com a saída do script redirecionada (*>), caso em que viraria ErrorRecord sob "Stop" (0092).
    $eapAnterior = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { $resultado = & $Comando @Argumentos } finally { $ErrorActionPreference = $eapAnterior }
    $codigo = $LASTEXITCODE
    if ($codigo -ne 0) {
        $saida = (($resultado | Out-String).Trim() -split "`n" | Select-Object -Last 15) -join "`n"
        throw "FALHOU na etapa: $Etapa (exit=$codigo)`n$saida"
    }
    return $resultado
}

$etapa = "preparar"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -and -not $PermitirAdministrador) {
    # Nada aqui precisa de administrador; elevado, o ambiente e o acervo ficariam com dono e ACL do grupo
    # Administradores (0092). -PermitirAdministrador assume esse risco explicitamente.
    Write-Error "FALHOU na etapa: preparar - execute no PowerShell comum, sem 'Executar como administrador' (ou use -PermitirAdministrador)" -ErrorAction Continue
    exit 1
}
try {
    $versao = $Versao
    $repo = "rickfreoa/freoa-verifica"
    $base = "https://github.com/$repo/releases/download/v$versao"
    $destino = Join-Path $env:USERPROFILE "freoa-verifica"
    $registroDir = Join-Path $env:LOCALAPPDATA "freoa-verifica"
    New-Item -ItemType Directory -Force $destino, $registroDir | Out-Null
    $wheelNome = "freoa_verifica-$versao-py3-none-any.whl"
    $wheel = Join-Path $destino $wheelNome
    $local = Join-Path $PSScriptRoot $wheelNome
    $etapa = "baixar wheel"
    if (Test-Path $local) { Copy-Item -LiteralPath $local -Destination $wheel -Force }
    else { Invoke-WebRequest "$base/$wheelNome" -OutFile $wheel -UseBasicParsing }

    $etapa = "verificar proveniencia"
    $gh = Get-Command gh -ErrorAction SilentlyContinue
    $verificada = $false
    $commit = $null
    if ($SemAttestation) {
        $proveniencia = "PROVENIENCIA NAO VERIFICADA (-SemAttestation)"
        Write-Warning $proveniencia
    } else {
        if (-not $gh) { throw "GitHub CLI (gh) ausente: attestation obrigatoria (use -SemAttestation para prosseguir sem verificar)" }
        $att = Invoke-NativeChecked $etapa $gh.Source @("attestation", "verify", $wheel, "--repo", $repo, "--signer-workflow", "$repo/.github/workflows/release.yml", "--source-ref", "refs/tags/v$versao", "--deny-self-hosted-runners", "--format", "json")
        $verificada = $true
        $proveniencia = "VERIFICADA: gh attestation verify"
        # Commit da release, conforme o certificado da attestation; ausente se o formato mudar.
        try { $commit = (($att | Out-String) | ConvertFrom-Json)[0].verificationResult.signature.certificate.sourceRepositoryDigest } catch { $commit = $null }
    }
    # O registro liga a attestation ao arquivo baixado (sha256_wheel); só `concluida: true` ao final atesta a instalação.
    $shaWheel = (Get-FileHash -LiteralPath $wheel -Algorithm SHA256).Hash.ToLowerInvariant()
    @{ versao = $versao; sha256_wheel = $shaWheel; digest_snapshot = $null; proveniencia = $proveniencia
       attestation_verificada = $verificada; commit = $commit; concluida = $false } |
        ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $registroDir "instalacao.json")

    $lock = Join-Path $destino "requirements-lock.txt"
    $etapa = "baixar lock"
    # Apenas 404 significa asset opcional ausente; falha de rede não é ausência.
    $temLock = $true
    try { Invoke-WebRequest "$base/requirements-lock.txt" -OutFile $lock -UseBasicParsing }
    catch {
        if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 404) {
            # Sem lock não há hashes das dependências: só com a renúncia explícita à proveniência (0092).
            if (-not $SemAttestation) { throw "requirements-lock.txt ausente nesta release: dependencias sem hash" }
            $temLock = $false
            Write-Warning "requirements-lock.txt ausente nesta release"
        } else { throw }
    }
    if ($verificada -and $temLock) {
        $etapa = "verificar lock"
        Invoke-NativeChecked $etapa $gh.Source @("attestation", "verify", $lock, "--repo", $repo, "--signer-workflow", "$repo/.github/workflows/release.yml", "--source-ref", "refs/tags/v$versao", "--deny-self-hosted-runners") | Out-Host
    }
    $etapa = "criar venv"
    if (-not (Test-Path "$destino\.venv")) {
        Invoke-NativeChecked $etapa "python" @("-m", "venv", "$destino\.venv") | Out-Host
    }
    $python = "$destino\.venv\Scripts\python.exe"
    $fv = "$destino\.venv\Scripts\fv.exe"
    $etapa = "instalar wheel"
    $pipArgs = @("-m", "pip", "install", "$wheel`[server`]")
    if ($temLock) {
        # O lock tem hashes, o que liga --require-hashes; o próprio wheel entra então com o hash já conferido.
        $req = Join-Path $destino "requirements-wheel.txt"
        Set-Content -Encoding ascii -LiteralPath $req -Value "freoa-verifica[server] @ $(([Uri]$wheel).AbsoluteUri) --hash=sha256:$shaWheel"
        $pipArgs = @("-m", "pip", "install", "-r", $req, "-c", $lock)
    }
    Invoke-NativeChecked $etapa $python $pipArgs | Out-Host
    $etapa = "validar versao"
    $v = (Invoke-NativeChecked $etapa $fv @("--version")) -join "`n"
    if ($v -notmatch ('(?<![0-9.])' + [regex]::Escape($versao) + '(?![0-9.])')) { throw "versao inesperada: $v" }
    $etapa = "validar comando sessao"
    $ajudaSessao = (Invoke-NativeChecked $etapa $fv @("sessao", "--help")) -join "`n"
    if ($ajudaSessao -notmatch "planalto" -or $ajudaSessao -notmatch "normas_leg") { throw "comando sessao ausente" }
    # Instalação de snapshot é anexação: acervo anterior sem vínculo comprovado (1.1, ou instalado com
    # --aceitar-nao-vinculado) contaminaria o novo. Ele é preservado ao lado e o snapshot vai para home limpo.
    $etapa = "preservar acervo anterior"
    $pre = (Invoke-NativeChecked $etapa $fv @("snapshot", "info", "--json")) -join "`n" | ConvertFrom-Json
    $temDados = $pre.instalado -or ([int]$pre.obras -gt 0) -or ([int]$pre.capturas -gt 0) -or ([int]$pre.decisoes -gt 0)
    if ($temDados -and $pre.vinculado -ne $true) {
        $homeAtual = if ($pre.home) { [string]$pre.home } else { $registroDir }  # respeita FV_HOME
        $bak = "$homeAtual.pre-$versao-$(Get-Date -Format yyyyMMddHHmmss)"
        $n = 0
        while (Test-Path -LiteralPath $bak) { $n++; $bak = "$homeAtual.pre-$versao-$(Get-Date -Format yyyyMMddHHmmss)-$n" }
        Move-Item -LiteralPath $homeAtual $bak
        New-Item -ItemType Directory -Force $homeAtual | Out-Null
        Write-Host "Acervo anterior sem vinculo preservado em $bak"
    }
    $etapa = "instalar snapshot"
    $inst = (Invoke-NativeChecked $etapa $fv @("snapshot", "install", "--json")) -join "`n" | ConvertFrom-Json
    if ($inst.status -ne "ok") { throw "snapshot recusado: $($inst.motivo)" }
    $etapa = "validar acervo"
    $info = (Invoke-NativeChecked $etapa $fv @("snapshot", "info", "--json")) -join "`n" | ConvertFrom-Json
    if (-not $info.instalado -or -not $info.vinculado -or $null -eq $info.derived_version_atual) { throw "acervo nao instalado/vinculado" }
    if ($null -eq $info.derived_version -or [int]$info.derived_version -lt [int]$info.derived_version_atual) {
        $etapa = "reconstruir acervo"
        $rebuild = (Invoke-NativeChecked $etapa $fv @("acervo", "reconstruir", "--json")) -join "`n" | ConvertFrom-Json
        if ($rebuild.status -ne "ok") { throw "reconstrucao recusada" }
        $info = (Invoke-NativeChecked $etapa $fv @("snapshot", "info", "--json")) -join "`n" | ConvertFrom-Json
    }
    if (-not $info.instalado -or -not $info.vinculado -or $null -eq $info.derived_version -or
        [int]$info.derived_version -ne [int]$info.derived_version_atual) { throw "derivados incompativeis" }
    $etapa = "doctor offline"
    $doctor = (Invoke-NativeChecked $etapa $fv @("doctor", "--offline", "--json")) -join "`n" | ConvertFrom-Json
    if ($doctor.status -ne "ok" -or -not $doctor.verificacoes -or
        @($doctor.verificacoes | Where-Object { $_.status -notin @("ok", "alerta") }).Count -gt 0 -or
        $doctor.acervo_incompleto) { throw "diagnostico bloqueante" }
    # Manutenção periódica do acervo (decisões 0091-A e 0092): tarefa do usuário, sem administrador.
    if ($SemAgendamento) {
        $agendamento = "dispensado (-SemAgendamento)"
        Write-Warning "Manutencao automatica do acervo nao agendada (-SemAgendamento): rode 'fv acervo manter' periodicamente."
    } else {
        $etapa = "agendar manutencao"
        $ag = (Invoke-NativeChecked $etapa $fv @("acervo", "agendar", "--instalar", "--json")) -join "`n" | ConvertFrom-Json
        if ($ag.status -ne "ok") { throw "agendamento recusado: $($ag.erro)" }
        $agendamento = "instalado: $($ag.plataforma) $($ag.hora), a cada 2 h e ao voltar"
    }
    @{ versao = $versao; sha256_wheel = $shaWheel; digest_snapshot = $info.proveniencia.snapshot_sha256
       proveniencia = $proveniencia; attestation_verificada = $verificada; commit = $commit; agendamento = $agendamento
       concluida = $true } |
        ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $registroDir "instalacao.json")
    Write-Host "Pronto. Comandos em: $destino\.venv\Scripts (fv.exe e freoa-verifica-mcp.exe)."
} catch {
    Write-Error "FALHOU na etapa: $etapa - $_" -ErrorAction Continue
    exit 1
}
