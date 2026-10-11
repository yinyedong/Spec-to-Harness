<#
.SYNOPSIS
    Install specharness into DeepSeek Harness.

.DESCRIPTION
    Does the three things a user needs after cloning:
      1. install the Python package (pip install -e .)
      2. install the skill into $DSH_HOME/skills/specharness
      3. check that an API key is configured

    Nothing is copied outside those locations, and no key is ever written to disk.

.EXAMPLE
    ./install.ps1
    ./install.ps1 -Lang zh -SkipPip
#>
[CmdletBinding()]
param(
    [string]$DshHome = $(if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE ".dsh" }),
    [string]$Python  = "python",
    [switch]$SkipPip,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot

Write-Host "specharness installer" -ForegroundColor Cyan
Write-Host "  repo     : $repo"
Write-Host "  DSH_HOME : $DshHome"
Write-Host ""

# --- 1. Python package -----------------------------------------------------
if (-not $SkipPip) {
    Write-Host "[1/3] installing the Python package" -ForegroundColor Yellow
    & $Python -m pip install -e $repo --quiet --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)" }
    $ver = & $Python -c "import specharness; print(specharness.__version__)"
    Write-Host "      specharness $ver installed" -ForegroundColor Green
} else {
    Write-Host "[1/3] skipped (SkipPip)" -ForegroundColor DarkGray
}

# --- 2. Skill --------------------------------------------------------------
Write-Host "[2/3] installing the skill" -ForegroundColor Yellow
$skillSrc = Join-Path $repo "skill\specharness"
$skillDst = Join-Path $DshHome "skills\specharness"
if (-not (Test-Path (Join-Path $skillSrc "SKILL.md"))) { throw "missing $skillSrc\SKILL.md" }
if ((Test-Path $skillDst) -and -not $Force) {
    Write-Host "      $skillDst already exists; re-run with -Force to overwrite" -ForegroundColor DarkYellow
} else {
    New-Item -ItemType Directory -Path $skillDst -Force | Out-Null
    Copy-Item (Join-Path $skillSrc "*") $skillDst -Recurse -Force
    Write-Host "      skill -> $skillDst" -ForegroundColor Green
}

# --- 3. API key ------------------------------------------------------------
Write-Host "[3/3] checking the API key" -ForegroundColor Yellow
if ($env:SPECHARNESS_LLM_KEY) {
    Write-Host "      SPECHARNESS_LLM_KEY is set ($($env:SPECHARNESS_LLM_KEY.Length) chars)" -ForegroundColor Green
} else {
    Write-Host "      SPECHARNESS_LLM_KEY is NOT set." -ForegroundColor Red
    Write-Host "      Synthesis cannot run without it. Set it in your shell, permanently:" -ForegroundColor Red
    Write-Host '        [Environment]::SetEnvironmentVariable("SPECHARNESS_LLM_KEY","<your key>","User")' -ForegroundColor DarkGray
    Write-Host "      Then open a new terminal. Do not put the key in a file in this repo." -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "Where presets will appear:" -ForegroundColor Cyan
& $Python -m specharness presets-root
Write-Host ""
Write-Host "Done. In DeepSeek Harness, open a NEW BLANK session and ask for a harness" -ForegroundColor Green
Write-Host "using a #harness block (see README.md). DSH only switches presets in a blank session." -ForegroundColor Green
