<#
.SYNOPSIS
  Build clean Canvas LMS final submission ZIP for ModelPort Lite with automated secret/leak audit.
.DESCRIPTION
  Packages REPORT.md, REPORT.pdf, Terraform IaC, OPA policies, application code, configs,
  tests, scenarios, ai-log.md, THIRD_PARTY.md, and masked evidence into a single archive while
  strictly excluding .terraform, *.tfstate*, *.tfvars (except .example), .env, *.pem, *.key,
  .git, __pycache__, .pytest_cache, and *.sqlite3.
.EXAMPLE
  .\scripts\package_submission.ps1 -StudentId 32227609 -StudentName "이연수"
#>
param(
  [string]$StudentId = "32227609",
  [string]$StudentName = "",
  [ValidateSet("student_name", "student_id_only")]
  [string]$FolderMode = "student_id_only"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DistDir = Join-Path $Root "dist"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

if ($FolderMode -eq "student_name" -and $StudentName) {
  $ArchiveBase = "${StudentId}_${StudentName}_최종과제"
} else {
  $ArchiveBase = $StudentId
}

$StageParent = Join-Path $env:TEMP ("modelport-pkg-" + [guid]::NewGuid().ToString("N"))
$StageRoot = Join-Path $StageParent $ArchiveBase
$ZipPath = Join-Path $DistDir ("${ArchiveBase}.zip")

New-Item -ItemType Directory -Force -Path $StageRoot | Out-Null

try {
  # Required deliverables check
  $ReportMd = Join-Path $Root "docs\REPORT.md"
  $ReportPdf = Join-Path $Root "docs\REPORT.pdf"
  foreach ($req in @($ReportMd, $ReportPdf, (Join-Path $Root "ai-log.md"), (Join-Path $Root "THIRD_PARTY.md"))) {
    if (-not (Test-Path $req)) {
      throw "Missing required deliverable: $req"
    }
  }

  # Top-level files
  $TopFiles = @(
    "README.md", "DESIGN.md", "SPEC.md", "CLAUDE.md", "AGENTS.md", "ai-log.md", "THIRD_PARTY.md",
    ".gitignore", "docker-compose.yml", "docker-compose.edge.yml", "docker-compose.data.yml", "docker-compose.data-standby.yml", "docker-compose.ops.yml"
  )
  foreach ($f in $TopFiles) {
    $src = Join-Path $Root $f
    if (Test-Path $src) { Copy-Item $src (Join-Path $StageRoot $f) -Force }
  }
  # Place REPORT.md and REPORT.pdf at archive root (per submission guide) as well as inside docs/
  Copy-Item $ReportMd (Join-Path $StageRoot "REPORT.md") -Force
  Copy-Item $ReportPdf (Join-Path $StageRoot "REPORT.pdf") -Force

  # Clean directory copy excluding secrets, state, caches, and build artifacts
  $IncludeDirs = @(".claude", ".github", "app", "config", "docs", "evidence", "policy", "scenarios", "scripts", "terraform", "tests")
  $ExcludeDirRegex = '(\\|/)\.terraform(\\|/|$)|(\\|/)__pycache__(\\|/|$)|(\\|/)\.pytest_cache(\\|/|$)|(\\|/)\.hallmark(\\|/|$)|(\\|/)node_modules(\\|/|$)|(\\|/)\.git(\\|/|$)'
  $ExcludeFileRegex = '(\.tfstate(\.backup)?$|^terraform\.tfvars$|\.tfplan$|^tf\.plan$|^\.env(\..+)?$|\.pem$|\.key$|\.crt$|\.sqlite3$|\.db$|\.pyc$|\.pyo$)'

  foreach ($dir in $IncludeDirs) {
    $srcDir = Join-Path $Root $dir
    if (-not (Test-Path $srcDir)) { continue }
    Get-ChildItem -Path $srcDir -Recurse -File -Force | ForEach-Object {
      $full = $_.FullName
      $name = $_.Name
      if ($full -match $ExcludeDirRegex) { return }
      if ($name -match $ExcludeFileRegex -and $name -ne "terraform.tfvars.example" -and $name -ne ".env.example") { return }
      $rel = $full.Substring($Root.Length + 1)
      $dest = Join-Path $StageRoot $rel
      New-Item -ItemType Directory -Force -Path (Split-Path $dest -Parent) | Out-Null
      Copy-Item $full $dest -Force
    }
  }

  # Pre-submission security audit (-10pt leak prevention gate)
  $StagedFiles = Get-ChildItem -Path $StageRoot -Recurse -File -Force
  $ForbiddenHits = @()
  $SecretPatternHits = @()
  $SecretRegex = '(-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:cloudstack_)?api_key\s*=\s*"[^<"][A-Za-z0-9_\-]{16,}"|(?:cloudstack_)?secret_key\s*=\s*"[^<"][A-Za-z0-9_\-]{16,}"|PG_PASSWORD\s*=\s*[^<\s$][A-Za-z0-9_\-!@#]{12,}|ADMIN_KEY\s*=\s*[^<\s$][A-Za-z0-9_\-!@#]{12,}|sk-proj-[A-Za-z0-9_\-]{20,}|sk-ant-[A-Za-z0-9_\-]{20,}|OPENAI_API_KEY\s*=\s*sk-[A-Za-z0-9_\-]{16,}|ANTHROPIC_API_KEY\s*=\s*sk-ant-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})'
  $SafePlaceholderRegex = '(?i)(REPLACE_WITH|CHANGE_ME|YOUR_|PLACEHOLDER|DUMMY|SYNTHETIC|TEST[-_]|DEMO[-_]|EXAMPLE|FAKE|SAMPLE)'

  foreach ($sf in $StagedFiles) {
    if ($sf.Name -match '^(terraform\.tfvars|\.env)$' -or $sf.Extension -in @('.tfstate', '.pem', '.key', '.sqlite3')) {
      $ForbiddenHits += $sf.FullName
    }
    if ($sf.Extension -in @('.md','.tf','.tfvars','.example','.yml','.yaml','.py','.sh','.ps1','.json','.html','.css','.js','.txt','.rego','.sql','.conf','.tmpl','.log','.csv','.svg')) {
      $lines = Get-Content -Encoding UTF8 $sf.FullName -ErrorAction SilentlyContinue
      foreach ($ln in $lines) {
        if ($ln -match $SecretRegex -and -not ($ln -match $SafePlaceholderRegex)) {
          $SecretPatternHits += $sf.FullName.Substring($StageRoot.Length + 1)
          break
        }
      }
    }
  }

  if ($ForbiddenHits.Count -gt 0) {
    throw "SECURITY AUDIT FAILED: Forbidden files detected in staging: $($ForbiddenHits -join ', ')"
  }
  if ($SecretPatternHits.Count -gt 0) {
    throw "SECURITY AUDIT FAILED: Possible live secret detected in: $($SecretPatternHits -join ', ')"
  }

  if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
  Compress-Archive -Path $StageRoot -DestinationPath $ZipPath -CompressionLevel Optimal

  $ZipInfo = Get-Item $ZipPath
  Write-Host "=========================================================="
  Write-Host " ModelPort Lite Canvas Submission Package Ready"
  Write-Host " Archive   : $($ZipInfo.FullName)"
  Write-Host " Root Dir  : $ArchiveBase/"
  Write-Host " Files     : $($StagedFiles.Count)"
  Write-Host " Size      : $([math]::Round($ZipInfo.Length / 1MB, 2)) MB"
  Write-Host " Sec Audit : PASS (0 forbidden files, 0 secret patterns)"
  Write-Host "=========================================================="
} finally {
  if (Test-Path $StageParent) { Remove-Item -Recurse -Force $StageParent }
}
