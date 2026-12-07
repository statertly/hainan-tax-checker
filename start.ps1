param(
    [string]$BindHost = "",
    [int]$Port = 0,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Load-DotEnv([string]$Path) {
    if (-not (Test-Path $Path)) { return }
    foreach ($raw in Get-Content -Path $Path -Encoding UTF8) {
        $line = $raw.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) { continue }
        $key = $line.Substring(0, $idx).Trim()
        $val = $line.Substring($idx + 1).Trim().Trim('"').Trim("'")
        if (-not [Environment]::GetEnvironmentVariable($key)) {
            [Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

function Find-Python {
    $candidates = @(
        @("py", @("-3")),
        @("python", @()),
        @("python3", @())
    )
    foreach ($c in $candidates) {
        $cmd = Get-Command $c[0] -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try {
            $args = $c[1] + @("-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
            $ver = (& $c[0] @args 2>$null).Trim()
            if ($ver -match '^(\d+)\.(\d+)$') {
                $maj = [int]$Matches[1]; $min = [int]$Matches[2]
                if ($maj -gt 3 -or ($maj -eq 3 -and $min -ge 10)) {
                    return @{ Exe = $c[0]; Prefix = $c[1]; Version = $ver }
                }
            }
        } catch {}
    }
    throw "未找到 Python 3.10+。请先安装 Python 3.10 或更高版本（https://www.python.org/downloads/）。"
}

function Test-PortFree([string]$Addr, [int]$P) {
    $listener = $null
    try {
        $ip = [System.Net.IPAddress]::Parse($Addr)
        $listener = New-Object System.Net.Sockets.TcpListener($ip, $P)
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        if ($listener) { try { $listener.Stop() } catch {} }
    }
}

Load-DotEnv (Join-Path $PSScriptRoot ".env")

if (-not $BindHost) {
    $BindHost = if ($env:HOST) { $env:HOST } else { "127.0.0.1" }
}
if ($Port -le 0) {
    $envPort = 0
    if ($env:PORT -and [int]::TryParse($env:PORT, [ref]$envPort) -and $envPort -gt 0) {
        $Port = $envPort
    } else {
        $Port = 8000
        while (-not (Test-PortFree $BindHost $Port) -and $Port -lt 8020) {
            $Port++
        }
    }
}

if (-not $env:QCC_LIVE) { $env:QCC_LIVE = "0" }
$llmJson = Join-Path $PSScriptRoot ".runtime\llm.json"
if (-not $env:T003_OFFLINE -and -not $env:T003_LLM_API_KEY -and -not (Test-Path $llmJson)) {
    $env:T003_OFFLINE = "1"
}

$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    $py = Find-Python
    Write-Host "[hainan-tax-checker] 首次启动：使用 Python $($py.Version) 创建虚拟环境 .venv ..."
    & $py.Exe @($py.Prefix + @("-m", "venv", ".venv"))
    if ($LASTEXITCODE -ne 0) { throw "创建 .venv 失败。" }
}

& $venvPy -c "import fastapi, uvicorn, pymupdf, openpyxl, docx, pdfplumber, httpx" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[hainan-tax-checker] 正在安装依赖 (requirements.txt) ..."
    & $venvPy -m pip install -r (Join-Path $PSScriptRoot "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "安装依赖失败，请检查网络或 pip 源。" }
}

$url = "http://$BindHost`:$Port/"
$healthUrl = "http://$BindHost`:$Port/api/health"
Write-Host "[hainan-tax-checker] 启动工作台：$url (T003_OFFLINE=$($env:T003_OFFLINE), QCC_LIVE=$($env:QCC_LIVE))"
Write-Host "[hainan-tax-checker] 按 Ctrl+C 停止服务。"

$browserJob = $null
if (-not $NoBrowser) {
    $browserJob = Start-Job -ScriptBlock {
        param($hUrl, $openUrl)
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Milliseconds 300
            try {
                $r = Invoke-WebRequest -Uri $hUrl -UseBasicParsing -TimeoutSec 2
                if ($r.StatusCode -eq 200) {
                    Start-Process $openUrl
                    break
                }
            } catch {}
        }
    } -ArgumentList $healthUrl, $url
}

try {
    & $venvPy -m uvicorn app.main:app --host $BindHost --port $Port
} finally {
    if ($browserJob) {
        Stop-Job $browserJob -ErrorAction SilentlyContinue
        Remove-Job $browserJob -ErrorAction SilentlyContinue
    }
}
