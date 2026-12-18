# WESLA installer for Windows.
#
# Run in cmd or PowerShell:
#   powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/Ashraf439/wesla/main/install.ps1 | iex"
#
# What it does, each step only when needed:
#   1. Installs Python 3.12 (winget) if no Python 3.11+ is found.
#   2. Installs Ollama (winget), which runs the AI models on this computer.
#   3. Makes WESLA's own Python environment in %LOCALAPPDATA%\WESLA and installs WESLA from GitHub into it.
#   4. Adds the `wesla` command (a small wesla.cmd in %LOCALAPPDATA%\WESLA\bin, put on your user PATH).
#   5. Checks this computer (processor, memory, graphics card, disk) and shows the models that suit it.
# No models are downloaded here: WESLA's Setup page ticks the suggested ones and you choose.
# The installed app uses %USERPROFILE%\.wesla by default. Ollama manages its own models.
# Run it again any time to update WESLA. To remove WESLA: delete those two folders.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Source = if ($env:WESLA_SOURCE) { $env:WESLA_SOURCE } else { "https://github.com/Ashraf439/wesla/archive/refs/heads/main.zip" }
$App = if ($env:WESLA_APP_DIR) { $env:WESLA_APP_DIR } else { Join-Path $env:LOCALAPPDATA "WESLA" }
$Bin = Join-Path $App "bin"
$Venv = Join-Path $App "venv"

function Say($text) { Write-Host "  $text" }
function Step($text) { Write-Host ""; Write-Host "> $text" -ForegroundColor Cyan }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Find-Python {
    foreach ($candidate in @(
        @("py", "-3.12"), @("py", "-3.13"), @("py", "-3.11"), @("python"),
        @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"), @("$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"))) {
        $exe = $candidate[0]; $rest = @($candidate | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            $version = & $exe @rest -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $version -match '^3\.(1[1-3])$') { return ,$candidate }
        } catch {}
    }
    return $null
}
function Winget-Install($id, $what) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "winget isn't available, so $what can't be installed for you. Install $what yourself, then run this installer again."
    }
    Say "Installing $what with winget (Windows may ask you to allow it)..."
    winget install --id $id --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "WinGet could not install $what (exit $LASTEXITCODE)." }
    Refresh-Path
}

Write-Host ""
Write-Host "  WESLA installer" -ForegroundColor White
Write-Host "  Web-Enhanced Self-Learning Agent: runs on this computer"

Step "Python"
$python = Find-Python
if (-not $python) {
    Winget-Install "Python.Python.3.12" "Python 3.12"
    $python = Find-Python
    if (-not $python) { throw "Python 3.12 was installed but isn't found yet. Open a new cmd window and run the installer again." }
}
$pyExe = $python[0]; $pyArgs = @($python | Select-Object -Skip 1)
Say ("Using " + (& $pyExe @pyArgs --version))

Step "Ollama (runs the AI models)"
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama -and -not (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")) {
    try { Winget-Install "Ollama.Ollama" "Ollama" }
    catch { Say "Couldn't install Ollama: $_"; Say "Get it from https://ollama.com/download - WESLA can also install it from its Setup page." }
} else { Say "Ollama is installed." }

Step "WESLA"
New-Item -ItemType Directory -Force $App, $Bin | Out-Null
$venvPython = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Say "Making WESLA's Python environment in $Venv ..."
    & $pyExe @pyArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "Couldn't make the Python environment." }
}
Say "Installing uv (fast installer)..."
& $venvPython -m pip install --quiet --disable-pip-version-check --upgrade pip uv | Out-Host
$uv = Join-Path $Venv "Scripts\uv.exe"
$Wanted = "wesla @ $Source"

function Run-Quiet([string[]]$arguments) {
    # uv writes notes on stderr; in Windows PowerShell 5.1 that would stop the script, so collect it instead
    $previous = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { $output = & $uv @arguments 2>&1 | Out-String } finally { $ErrorActionPreference = $previous }
    return @{ Code = $LASTEXITCODE; Output = $output }
}

function Install-WithProgress {
    # One line with a percentage instead of uv's list of every package: work out the exact packages and
    # their download sizes for this computer, then install them in batches and count the bytes done.
    Say "Working out what to download..."
    $lock = Join-Path $env:TEMP "pylock.wesla-install.toml"
    $request = Join-Path $env:TEMP "wesla-install-request.txt"
    Set-Content -Encoding ascii $request $Wanted
    $plan = Run-Quiet @("pip", "compile", $request, "--format", "pylock.toml", "--python", $venvPython, "-o", $lock, "-q")
    if ($plan.Code -ne 0 -or -not (Test-Path $lock)) { return $false }
    $packages = @()
    foreach ($block in ((Get-Content -Raw $lock) -split '(?m)^\[\[packages\]\]')) {
        $name = [regex]::Match($block, '(?m)^name = "([^"]+)"').Groups[1].Value
        $version = [regex]::Match($block, '(?m)^version = "([^"]+)"').Groups[1].Value
        if (-not $name -or -not $version -or $name -eq "wesla") { continue }
        $wheel = [regex]::Match($block, '(?m)^wheels = .*?size = (\d+)')
        $sdist = [regex]::Match($block, '(?m)^sdist = .*?size = (\d+)')
        $size = if ($wheel.Success) { [int64]$wheel.Groups[1].Value } elseif ($sdist.Success) { [int64]$sdist.Groups[1].Value } else { 0 }
        $packages += [pscustomobject]@{ Spec = "$name==$version"; Name = $name; Size = $size }
    }
    Remove-Item $lock, $request -ErrorAction SilentlyContinue
    if ($packages.Count -eq 0) { return $false }
    $total = ($packages | Measure-Object Size -Sum).Sum
    $mb = { param($bytes) [math]::Round($bytes / 1MB) }
    Say ("{0} libraries, {1} MB to download (less if some are already here)." -f $packages.Count, (& $mb $total))
    $done = [int64]0
    $batches = @(); $batch = @(); $batchSize = 0
    foreach ($package in ($packages | Sort-Object Size -Descending)) {
        $batch += $package; $batchSize += $package.Size
        if ($batchSize -ge 25MB -or $batch.Count -ge 20) { $batches += ,$batch; $batch = @(); $batchSize = 0 }
    }
    if ($batch.Count) { $batches += ,$batch }
    foreach ($batch in $batches) {
        $label = $batch[0].Name + $(if ($batch.Count -gt 1) { " and $($batch.Count - 1) more" } else { "" })
        $percent = [math]::Floor(100 * $done / [math]::Max($total, 1))
        Write-Host -NoNewline ("`r  Downloading {0,3}%  ({1} of {2} MB)  {3}" -f $percent, (& $mb $done), (& $mb $total), $label).PadRight(78)
        $result = Run-Quiet (@("pip", "install", "--python", $venvPython, "--no-deps", "-q") + @($batch | ForEach-Object { $_.Spec }))
        if ($result.Code -ne 0) { Write-Host ""; Write-Host $result.Output; throw "Installing $label failed (see the messages above)." }
        $done += ($batch | Measure-Object Size -Sum).Sum
    }
    Write-Host ("`r  Downloading 100%  ({0} MB)" -f (& $mb $total)).PadRight(78)
    Say "Installing WESLA itself..."
    $result = Run-Quiet @("pip", "install", "--python", $venvPython, "--upgrade", "--reinstall-package", "wesla", "-q", $Wanted)
    if ($result.Code -ne 0) { Write-Host $result.Output; throw "Installing WESLA failed (see the messages above)." }
    return $true
}

Say "Installing WESLA and its libraries (a few minutes the first time)..."
if (-not ((Test-Path $uv) -and (Install-WithProgress))) {
    # no uv, or it couldn't plan the download: install the plain way, with its full output
    if (Test-Path $uv) { & $uv pip install --python $venvPython --upgrade --reinstall-package wesla $Wanted | Out-Host }
    else { & $venvPython -m pip install --upgrade $Wanted | Out-Host }
    if ($LASTEXITCODE -ne 0) { throw "Installing WESLA failed (see the messages above)." }
}

if (-not (Test-Path "$Venv\Scripts\wesla.exe")) { throw "Missing WESLA command after install." }

Step "The wesla command"
$cmd = Join-Path $Bin "wesla.cmd"
Set-Content -Encoding ascii $cmd "@echo off`r`n`"%~dp0..\venv\Scripts\wesla.exe`" %*"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($env:WESLA_NO_PATH -eq "1") { Say "Not changing PATH (WESLA_NO_PATH=1). Run: $cmd" }
elseif (-not (($userPath -split ";") -contains $Bin)) {
    [Environment]::SetEnvironmentVariable("Path", ((([string]$userPath).TrimEnd(";") + ";" + $Bin).TrimStart(";")), "User")
    Say "Added $Bin to your PATH."
}
Refresh-Path

if ($PSScriptRoot -and (Test-Path "$PSScriptRoot\wesla.ico") -and $env:WESLA_NO_SHORTCUT -ne "1") {
    try {
        Copy-Item -LiteralPath "$PSScriptRoot\wesla.ico" -Destination "$App\wesla.ico" -Force
        $programs = [Environment]::GetFolderPath("Programs")
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut((Join-Path $programs "Wesla.lnk"))
        # wesla-app.exe is the same command with no console window; Quit WESLA in the sidebar stops it
        $app = if (Test-Path "$Venv\Scripts\wesla-app.exe") { "$Venv\Scripts\wesla-app.exe" } else { "$Venv\Scripts\wesla.exe" }
        $shortcut.TargetPath = $app
        $shortcut.WorkingDirectory = $App
        $shortcut.IconLocation = "$App\wesla.ico,0"
        $shortcut.Save()
        Say "Added Wesla to the Start menu."
    } catch { Say "Shortcut unavailable. Open a new Command Prompt and type wesla." }
}

Step "This computer"
try { & "$Venv\Scripts\wesla.exe" scan | Out-Host } catch { Say "Couldn't check this computer: $_" }

Write-Host ""
Write-Host "  WESLA is installed." -ForegroundColor Green
Write-Host "  Open a new cmd window and type:  wesla"
Write-Host "  (This window can't find the wesla command: Windows gives the new PATH only to windows opened from now on.)" -ForegroundColor DarkGray
Write-Host "  The WESLA page opens in your browser. Its Setup page ticks the models above; you choose what to download."
Write-Host "  Update later with:  wesla update"
Write-Host ""
if ($env:WESLA_NO_START -ne "1") {
    try { $answer = Read-Host "  Start WESLA now? [Y/n]" } catch { $answer = "n" }
    if ($answer -eq "" -or $answer -match '^[Yy]') { & $cmd }
}
