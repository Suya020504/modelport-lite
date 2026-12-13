<#
.SYNOPSIS
  Package tracked ModelPort Lite files for Canvas, under a single student-ID folder.
.EXAMPLE
  .\scripts\package_submission.ps1 -StudentId 00000000 -StudentName "홍길동" -OutputDirectory .\dist\final
.NOTES
  With no name, the legacy ID-only archive name remains available.
  The original -FolderMode argument is accepted for existing callers.
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidatePattern('^[0-9]+$')]
  [string]$StudentId,
  [string]$StudentName = "",
  [ValidateSet("student_name", "student_id_only")]
  [string]$FolderMode = "student_id_only",
  [string]$OutputDirectory = (Join-Path $PSScriptRoot "..\dist")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$StudentName = $StudentName.Trim()
if ($StudentName -and $StudentName -notmatch '^[\p{L}\p{M}][\p{L}\p{M} ._-]*$') {
  throw "Invalid student name for the ZIP filename."
}
if ($FolderMode -eq "student_name" -and -not $StudentName) {
  throw "Supply -StudentName when using -FolderMode student_name."
}

$ArchiveBase = if ($StudentName) { "${StudentId}_${StudentName}_최종과제" } else { $StudentId }
$DistDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$ZipPath = Join-Path $DistDir "${ArchiveBase}.zip"
if (Test-Path -LiteralPath $ZipPath) {
  throw "Archive already exists. Choose a new -OutputDirectory to preserve it: $ZipPath"
}

# Git supplies the allowlist. Reject unsafe names before opening any tracked file.
$PreviousEncoding = [Console]::OutputEncoding
try {
  [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
  $Tracked = @(git -C $Root -c core.quotePath=false ls-files --cached)
  if ($LASTEXITCODE -ne 0 -or -not $Tracked.Count) { throw "Cannot enumerate tracked files." }
} finally {
  [Console]::OutputEncoding = $PreviousEncoding
}

$ForbiddenDir = '(^|/)(?:\.git|\.terraform|\.ssh|\.venv|venv|secrets|__pycache__|\.pytest_cache|\.hallmark|node_modules|dist)(?:/|$)'
$ForbiddenFile = '(^|/)(?:\.env[^/]*|id_(?:rsa|dsa|ed25519|ecdsa).*|tf\.plan|.*\.tfstate.*|.*\.tfvars(?:\..*)?|.*\.(?:pem|key|crt|pfx|p12|ovpn|tfplan|db|sqlite3?|py[co])(?:-.*)?)$'
$Seen = @{}
foreach ($Rel in $Tracked) {
  if ($Rel -match '(^/|[\x00-\x1f:"\\]|(^|/)\.{1,2}(/|$))' -or $Seen.ContainsKey($Rel)) {
    throw "Invalid or duplicate path in the Git index."
  }
  if ($Rel -match $ForbiddenDir -or ($Rel -match $ForbiddenFile -and $Rel -cne 'terraform/terraform.tfvars.example')) {
    throw "Security audit failed: a forbidden path is tracked. Check the Git index."
  }
  $Seen[$Rel] = $true
}
foreach ($Required in @("README.md","docs/REPORT.md","docs/REPORT.pdf","ai-log.md","THIRD_PARTY.md","docker-compose.data-standby.yml")) {
  if ($Tracked -cnotcontains $Required) { throw "Missing required tracked deliverable: $Required" }
}
if ($Seen.ContainsKey("REPORT.md") -or $Seen.ContainsKey("REPORT.pdf")) {
  throw "Keep the final report in docs/ only."
}

# Scan the same bytes that enter the archive. Never print a matched value.
$SecretRegex = '(-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:cloudstack_)?api_key\s*=\s*"[^<"][A-Za-z0-9_\-]{16,}"|(?:cloudstack_)?secret_key\s*=\s*"[^<"][A-Za-z0-9_\-]{16,}"|PG_PASSWORD\s*=\s*[^<\s$][A-Za-z0-9_\-!@#]{12,}|ADMIN_KEY\s*=\s*[^<\s$][A-Za-z0-9_\-!@#]{12,}|sk-proj-[A-Za-z0-9_\-]{20,}|sk-ant-[A-Za-z0-9_\-]{20,}|OPENAI_API_KEY\s*=\s*sk-[A-Za-z0-9_\-]{16,}|ANTHROPIC_API_KEY\s*=\s*sk-ant-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})'
$Placeholder = '(?i)(REPLACE_WITH|CHANGE_ME|YOUR_|PLACEHOLDER|DUMMY|SYNTHETIC|TEST[-_]|DEMO[-_]|EXAMPLE|FAKE|SAMPLE|modelport-local-demo$)'
Add-Type -AssemblyName System.IO.Compression
[IO.Directory]::CreateDirectory($DistDir) | Out-Null
$Partial = Join-Path $DistDir (".modelport-" + [guid]::NewGuid().ToString("N") + ".partial")
$FileStream = [IO.File]::Open($Partial, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
try {
  try {
    $Archive = [IO.Compression.ZipArchive]::new($FileStream, [IO.Compression.ZipArchiveMode]::Create, $true)
    try {
      foreach ($Rel in $Tracked) {
        $Source = $Root
        foreach ($Part in $Rel.Split('/')) {
          $Source = Join-Path $Source $Part
          if ([IO.File]::GetAttributes($Source) -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to follow a symbolic link or junction in $Rel"
          }
        }
        $Bytes = [IO.File]::ReadAllBytes($Source)
        if ($Rel -notmatch '\.(png|pdf|jpe?g|gif|webp|mp4)$') {
          # Read the exact bytes going into the ZIP. Windows PowerShell logs may
          # contain a UTF-16 BOM. A UTF-8-only decode can hide text between NULs.
          $Memory = [IO.MemoryStream]::new($Bytes, $false)
          try {
            $Reader = [IO.StreamReader]::new($Memory, [Text.UTF8Encoding]::new($false, $true), $true)
            try { $Text = $Reader.ReadToEnd() } finally { $Reader.Dispose() }
          } finally { $Memory.Dispose() }
          if ($Text.IndexOf([char]0) -ge 0) {
            throw "Unsupported text encoding in $Rel. Export as UTF-8 or include the byte order mark."
          }
          foreach ($Line in $Text.Split("`n")) {
            foreach ($Hit in [regex]::Matches($Line, $SecretRegex, [Text.RegularExpressions.RegexOptions]::IgnoreCase)) {
              if ($Hit.Value -notmatch $Placeholder) { throw "Possible secret in $Rel" }
            }
          }
        }
        $Entry = $Archive.CreateEntry("$StudentId/$Rel", [IO.Compression.CompressionLevel]::Optimal)
        $Stream = $Entry.Open()
        try { $Stream.Write($Bytes, 0, $Bytes.Length) } finally { $Stream.Dispose() }
      }
    } finally { $Archive.Dispose() }
  } finally { $FileStream.Dispose() }

  # Python's standard library verifies decompression and every member's stored CRC.
  python -B -c 'import sys, zipfile; z=zipfile.ZipFile(sys.argv[1]); sys.exit(int(len(z.infolist()) != int(sys.argv[2]) or z.testzip() is not None))' $Partial $Tracked.Count
  if ($LASTEXITCODE -ne 0) { throw "ZIP count or CRC validation failed." }
  [IO.File]::Move($Partial, $ZipPath)
  Write-Host "Archive   : $ZipPath"
  Write-Host "Root Dir  : $StudentId/"
  Write-Host "Files     : $($Tracked.Count)"
  Write-Host "Sec Audit : PASS (forbidden paths, text secret patterns, ZIP CRC)"
} finally {
  if ([IO.File]::Exists($Partial)) { [IO.File]::Delete($Partial) }
}
