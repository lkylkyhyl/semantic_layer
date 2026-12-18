<#
.SYNOPSIS
    One-click launcher for the 3-Process Decision Model Evaluation Suite (Windows PowerShell 5.1).

.EXAMPLE
    # 1. Copy .env.example -> .env and fill in GEMINI_API_KEY
    # 2. Verify 27B SSH tunnel + Gemini API key:
    .\run_decision_suite.ps1 -Mode check

    # 3. Prepare datasets (separate Tier 1 / Tier 2 directories):
    .\run_decision_suite.ps1 -Mode prepare -Tier 1
    .\run_decision_suite.ps1 -Mode prepare -Tier 2 -MMLongPdfDir D:\path\to\mmlong_pdfs

    # 4. Build & verify shared offline vision cache for ALL multimodal benchmarks:
    .\run_decision_suite.ps1 -Mode vision_cache -Tier 1

    # 5. Run local DABstep Batch 2 (100 tasks: search + prune, ready immediately!):
    .\run_decision_suite.ps1 -Mode dabstep

    # 6. Run full Tier 1 or recommended Tier 2 matrix:
    .\run_decision_suite.ps1 -Mode tier1
    .\run_decision_suite.ps1 -Mode tier2

    # 7. Regenerate Advisor Capability Map (recomputes dm_usage.json from persistent logs):
    .\run_decision_suite.ps1 -Mode summarize -RunDir runs\decision_3proc_v3_20261207_tier1
#>

param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("check", "prepare", "vision_cache", "dabstep", "tier1", "tier2", "summarize")]
    [string]$Mode,

    [ValidateSet(1, 2)]
    [int]$Tier = 2,

    [int]$Concurrency = 6,
    [int]$MaxTurns = 10,
    [int]$Limit = 0,
    [int]$DocLimit = 0,
    [string]$RunDir = "",
    [string]$DataDir = "",
    [string]$EnvFile = ".env",
    [string]$MMLongPdfDir = "",
    [switch]$AllowPartialPrepare,
    [switch]$SkipMMLong,
    [switch]$AllowNoVisionCache
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $RepoRoot

function Resolve-RepoPath {
    param([string]$InputPath)
    if ([System.IO.Path]::IsPathRooted($InputPath)) {
        return $InputPath
    }
    return (Join-Path $RepoRoot $InputPath)
}

function Load-DotEnv {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        return
    }
    Write-Host "[ENV] Loading configuration from $Path (secret values masked)"
    foreach ($rawLine in (Get-Content -LiteralPath $Path -Encoding UTF8)) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) { continue }
        $k = $line.Substring(0, $idx).Trim()
        $v = $line.Substring($idx + 1).Trim()
        if (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'"))) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        if (-not $k) { continue }
        if ($v -eq "PASTE_YOUR_GEMINI_API_KEY_HERE") { continue }
        if ([string]::IsNullOrEmpty($v)) {
            [Environment]::SetEnvironmentVariable($k, $null, "Process")
        } else {
            [Environment]::SetEnvironmentVariable($k, $v, "Process")
        }
    }
}

function Invoke-PyStep {
    param([string[]]$PyArgs)
    Write-Host ("[RUN] python " + ($PyArgs -join " "))
    & python @PyArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Step failed with exit code $LASTEXITCODE"
    }
}

function Assert-PreparedBenchmark {
    param(
        [string]$BenchDir,
        [switch]$RequireDocJobs
    )
    $manifest = Join-Path $BenchDir "manifest.json"
    if (-not (Test-Path -LiteralPath $manifest)) {
        throw "Required prepared manifest missing: $manifest. Run `.\run_decision_suite.ps1 -Mode prepare -Tier $EffectiveTier` first."
    }
    $vmArgs = @("dabstep_eval\prepare_benchmarks.py", "verify_manifest", "--manifest", $manifest)
    if ($RequireDocJobs) {
        $vmArgs += "--require-doc-jobs"
    }
    & python @vmArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Prepared benchmark integrity check failed for $BenchDir (missing SHA, SHA mismatch, or real line-count mismatch). Re-run prepare cleanly."
    }
}

function Get-EffectiveVisionBackend {
    if ($env:VISION_BACKEND -and $env:VISION_BACKEND.Trim()) {
        $b = $env:VISION_BACKEND.Trim().ToLowerInvariant()
        if ($b -notin @("main_llm", "gemini")) {
            throw "Unsupported VISION_BACKEND='$b' (expected 'main_llm' or 'gemini')."
        }
        return $b
    }
    return "main_llm"
}

function Get-EffectiveVisionModel {
    $backend = Get-EffectiveVisionBackend
    if ($backend -eq "gemini") {
        if ($env:GEMINI_VISION_MODEL -and $env:GEMINI_VISION_MODEL.Trim()) {
            return $env:GEMINI_VISION_MODEL.Trim()
        }
        return "gemini-3.1-flash-lite"
    }
    if ($env:MAIN_LLM_MODEL -and $env:MAIN_LLM_MODEL.Trim()) {
        return $env:MAIN_LLM_MODEL.Trim()
    }
    return "qwen3.8-27b-fp8"
}

function Assert-VisionCacheReady {
    param([string]$BenchDir)
    $manifest = Join-Path $BenchDir "manifest.json"
    if (-not (Test-Path -LiteralPath $manifest)) {
        throw "Manifest missing for vision cache check: $manifest"
    }
    $effVisionModel = Get-EffectiveVisionModel
    & python "dabstep_eval\prepare_benchmarks.py" "verify_vision_cache" "--manifest" $manifest "--expected-model" $effVisionModel
    if ($LASTEXITCODE -ne 0) {
        if ($AllowNoVisionCache) {
            Write-Warning "Vision cache incomplete or mismatched for $BenchDir (expected model=$effVisionModel; continuing because -AllowNoVisionCache was explicitly specified)."
        } else {
            throw "Shared vision cache is incomplete or mismatched for $BenchDir (expected model=$effVisionModel). Run `.\run_decision_suite.ps1 -Mode vision_cache -Tier $EffectiveTier` first (or pass -AllowNoVisionCache to bypass)."
        }
    }
}

$ResolvedEnvFile = Resolve-RepoPath -InputPath $EnvFile
Load-DotEnv -Path $ResolvedEnvFile

$EffectiveTier = if ($Mode -eq "tier1") { 1 } elseif ($Mode -eq "tier2") { 2 } else { $Tier }
if ($DataDir) {
    $DataRoot = Resolve-RepoPath -InputPath $DataDir
} else {
    $DataRoot = Join-Path $RepoRoot ("data\decision_benchmarks\tier" + $EffectiveTier)
}

if (-not $RunDir) {
    $suffix = if ($Mode -in @("tier1", "tier2")) { $Mode } elseif ($Mode -eq "dabstep") { "dabstep_tier$EffectiveTier" } else { "tier$EffectiveTier" }
    $RunDir = Join-Path $RepoRoot ("runs\decision_3proc_v3_20261207_" + $suffix)
} else {
    $RunDir = Resolve-RepoPath -InputPath $RunDir
}

# Keep QA case limit (-Limit) and construct doc limit (-DocLimit) strictly independent!
$CaseLimitArgs = @()
if ($Limit -gt 0) {
    $CaseLimitArgs = @("--limit", "$Limit")
}
$DocLimitArgs = @()
if ($DocLimit -gt 0) {
    $DocLimitArgs = @("--limit", "$DocLimit")
}
$PartialArgs = @()
if ($AllowPartialPrepare) {
    $PartialArgs = @("--allow-partial")
}

switch ($Mode) {
    "check" {
        Invoke-PyStep -PyArgs @("dabstep_eval\run_decision_eval.py", "--check")
    }

    "prepare" {
        $DefaultTier1Full = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot "data\decision_benchmarks\tier1")).TrimEnd('\', '/').ToLowerInvariant()
        $DefaultTier2Full = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot "data\decision_benchmarks\tier2")).TrimEnd('\', '/').ToLowerInvariant()
        $NormDataRoot = [System.IO.Path]::GetFullPath($DataRoot).TrimEnd('\', '/').ToLowerInvariant()
        if (($Limit -gt 0 -or $DocLimit -gt 0) -and ($NormDataRoot -eq $DefaultTier1Full -or $NormDataRoot -eq $DefaultTier2Full)) {
            throw "Refusing to overwrite default Tier data dir ($DataRoot) with limited prepare (-Limit/-DocLimit). Pass a separate non-default `-DataDir` for limited/smoke dataset preparation."
        }
        if ($EffectiveTier -eq 2 -and (-not $SkipMMLong) -and (-not $MMLongPdfDir)) {
            throw "Tier 2 prepare requires `-MMLongPdfDir <path-to-MMLongBench-PDFs>` (or pass `-SkipMMLong` explicitly)."
        }
        $dabArgs = @("dabstep_eval\prepare_benchmarks.py", "--out-root", $DataRoot, "dabstep_b2") + $CaseLimitArgs
        Invoke-PyStep -PyArgs $dabArgs

        $fbArgs = @("dabstep_eval\prepare_benchmarks.py", "--out-root", $DataRoot, "financebench") + $CaseLimitArgs + $PartialArgs
        Invoke-PyStep -PyArgs $fbArgs

        if ($EffectiveTier -eq 1) {
            $fmCases = if ($Limit -gt 0) { $Limit } else { 110 }
            $fmDocs = if ($DocLimit -gt 0) { $DocLimit } else { 110 }
            Invoke-PyStep -PyArgs (@("dabstep_eval\prepare_benchmarks.py", "--out-root", $DataRoot, "finmmdocr", "--num-cases", "$fmCases", "--num-doc-jobs", "$fmDocs") + $PartialArgs)
        } else {
            $fmCases = if ($Limit -gt 0) { $Limit } else { 600 }
            $fmDocs = if ($DocLimit -gt 0) { $DocLimit } else { 400 }
            $dfCases = if ($Limit -gt 0) { $Limit } else { 350 }
            $mmCases = if ($Limit -gt 0) { $Limit } else { 250 }
            Invoke-PyStep -PyArgs (@("dabstep_eval\prepare_benchmarks.py", "--out-root", $DataRoot, "finmmdocr", "--num-cases", "$fmCases", "--num-doc-jobs", "$fmDocs") + $PartialArgs)
            Invoke-PyStep -PyArgs (@("dabstep_eval\prepare_benchmarks.py", "--out-root", $DataRoot, "docfinqa", "--num-cases", "$dfCases") + $PartialArgs)
            if (-not $SkipMMLong) {
                $resolvedPdfDir = Resolve-RepoPath -InputPath $MMLongPdfDir
                Invoke-PyStep -PyArgs (@("dabstep_eval\prepare_benchmarks.py", "--out-root", $DataRoot, "mmlongbench_doc", "--num-cases", "$mmCases", "--pdf-dir", $resolvedPdfDir) + $PartialArgs)
            }
        }
        Write-Host "[DONE] Prepared Tier $EffectiveTier datasets under $DataRoot"
    }

    "vision_cache" {
        $mmBenches = @("finmmdocr", "financebench")
        if ($EffectiveTier -eq 2 -and (-not $SkipMMLong)) {
            $mmBenches += "mmlongbench_doc"
        }
        $incompleteBenches = @()
        foreach ($bn in $mmBenches) {
            $bDir = Join-Path $DataRoot $bn
            $bManifest = Join-Path $bDir "manifest.json"
            if (-not (Test-Path -LiteralPath $bManifest)) {
                throw "Multimodal manifest missing at $bManifest. Run `-Mode prepare -Tier $EffectiveTier` first."
            }
            Assert-PreparedBenchmark -BenchDir $bDir
            $effVisionBackend = Get-EffectiveVisionBackend
            $vcArgs = @("dabstep_eval\prepare_benchmarks.py", "build_vision_cache", "--manifest", $bManifest, "--vision-backend", $effVisionBackend)
            if ($Limit -gt 0) {
                $vcArgs += @("--max-crops", "$Limit")
            }
            Invoke-PyStep -PyArgs $vcArgs
            $effVisionModel = Get-EffectiveVisionModel
            Write-Host "[VERIFY] python dabstep_eval\prepare_benchmarks.py verify_vision_cache --manifest $bManifest --expected-model $effVisionModel"
            & python "dabstep_eval\prepare_benchmarks.py" "verify_vision_cache" "--manifest" $bManifest "--expected-model" $effVisionModel
            if ($LASTEXITCODE -ne 0) {
                $incompleteBenches += $bn
            }
        }
        if ($Limit -gt 0) {
            if ($incompleteBenches.Count -gt 0) {
                Write-Host ("[INCREMENTAL] Built up to $Limit crops per benchmark; remaining incomplete caches: " + ($incompleteBenches -join ", ") + ". Re-run `-Mode vision_cache -Tier $EffectiveTier` without `-Limit` for full verification.")
            } else {
                Write-Host "[INCREMENTAL] All multimodal vision caches are now 100% verified."
            }
        } elseif ($incompleteBenches.Count -gt 0) {
            throw ("Full vision cache verification FAILED for: " + ($incompleteBenches -join ", ") + ". Fix missing images/API errors and re-run `-Mode vision_cache -Tier $EffectiveTier`.")
        }
    }

    "dabstep" {
        $dabDir = Join-Path $DataRoot "dabstep_b2"
        if (-not (Test-Path -LiteralPath (Join-Path $dabDir "manifest.json"))) {
            Invoke-PyStep -PyArgs @("dabstep_eval\prepare_benchmarks.py", "--out-root", $DataRoot, "dabstep_b2")
        }
        Assert-PreparedBenchmark -BenchDir $dabDir
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $dabDir, "--phase", "search", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $dabDir, "--phase", "prune", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
    }

    "tier1" {
        $dabDir = Join-Path $DataRoot "dabstep_b2"
        $fbDir = Join-Path $DataRoot "financebench"
        $fmDir = Join-Path $DataRoot "finmmdocr"

        Assert-PreparedBenchmark -BenchDir $dabDir
        Assert-PreparedBenchmark -BenchDir $fbDir
        Assert-PreparedBenchmark -BenchDir $fmDir -RequireDocJobs
        Assert-VisionCacheReady -BenchDir $fbDir
        Assert-VisionCacheReady -BenchDir $fmDir

        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $dabDir, "--phase", "search", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $dabDir, "--phase", "prune", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $fbDir, "--phase", "search", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $fmDir, "--phase", "search", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $fmDir, "--phase", "construct", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns", "--max-dm-calls", "3") + $DocLimitArgs)
    }

    "tier2" {
        $dabDir = Join-Path $DataRoot "dabstep_b2"
        $fbDir = Join-Path $DataRoot "financebench"
        $fmDir = Join-Path $DataRoot "finmmdocr"
        $dfDir = Join-Path $DataRoot "docfinqa"
        $mmDir = Join-Path $DataRoot "mmlongbench_doc"

        Assert-PreparedBenchmark -BenchDir $dabDir
        Assert-PreparedBenchmark -BenchDir $fbDir
        Assert-PreparedBenchmark -BenchDir $fmDir -RequireDocJobs
        Assert-PreparedBenchmark -BenchDir $dfDir
        if (-not $SkipMMLong) {
            Assert-PreparedBenchmark -BenchDir $mmDir
        }
        Assert-VisionCacheReady -BenchDir $fbDir
        Assert-VisionCacheReady -BenchDir $fmDir
        if (-not $SkipMMLong) {
            Assert-VisionCacheReady -BenchDir $mmDir
        }

        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $dabDir, "--phase", "search", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $dabDir, "--phase", "prune", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)

        $pairs = @(
            @($fbDir, "search", 100),
            @($fmDir, "search", 100),
            @($dfDir, "search", 100),
            @($dfDir, "prune", 120)
        )
        if (-not $SkipMMLong) {
            $pairs += ,@($mmDir, "search", 100)
        }
        foreach ($pair in $pairs) {
            $bDir = $pair[0]; $ph = $pair[1]; $subLim = $pair[2]
            Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $bDir, "--phase", $ph, "--tier2-subset-mode", "--extra-arm-limit", "$subLim", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns") + $CaseLimitArgs)
        }
        Invoke-PyStep -PyArgs (@("dabstep_eval\run_decision_eval.py", "--bench-dir", $fmDir, "--phase", "construct", "--tier2-subset-mode", "--extra-arm-limit", "120", "--run-dir", $RunDir, "--concurrency", "$Concurrency", "--max-turns", "$MaxTurns", "--max-dm-calls", "3") + $DocLimitArgs)
    }

    "summarize" {
        Invoke-PyStep -PyArgs @("dabstep_eval\run_decision_eval.py", "--summarize-only", $RunDir)
    }
}

Write-Host "[COMPLETE] Mode=$Mode finished cleanly."
