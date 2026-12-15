<#
.SYNOPSIS
    Uploads a WideWorldImporters extract (Parquet files + manifest.json) to the Unity Catalog landing volume:
    /Volumes/enterprise_lake/landing/raw_files/wwi/

.DESCRIPTION
    - -SourceDir is the folder written by scripts/export_wwi_to_parquet.py (it holds manifest.json).
    - Checks that every file listed in the manifest exists before uploading anything.
    - Uploads the Parquet files first and the manifest last, so the pipeline never sees a manifest that points
      to files that are not there yet. Re-running overwrites the previous extract (full snapshot, ADR-001).

.PREREQUISITES
    Databricks CLI installed and authenticated:
        winget install Databricks.DatabricksCLI
        databricks auth login --host https://<your-workspace>.cloud.databricks.com

.EXAMPLE
    .\scripts\upload_to_volume.ps1 -SourceDir "C:\Users\<you>\OneDrive\Documentos\Projetos\Dataset WWI\raw"
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$SourceDir,

    [string]$VolumePath = "dbfs:/Volumes/enterprise_lake/landing/raw_files/wwi",

    [string]$Profile = "DEFAULT"
)

$ErrorActionPreference = "Stop"

$manifestPath = Join-Path $SourceDir "manifest.json"
if (-not (Test-Path $manifestPath)) { throw "manifest.json not found in $SourceDir" }
$manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json

$missing = $manifest.tables | Where-Object { -not (Test-Path (Join-Path $SourceDir $_.file)) }
if ($missing) { throw "Files listed in the manifest are missing: $($missing.file -join ', ')" }

$bytes = 0
foreach ($t in $manifest.tables) {
    $local = Join-Path $SourceDir $t.file
    $target = "$VolumePath/$($t.file)"
    $folder = $target.Substring(0, $target.LastIndexOf("/"))
    # `fs cp` does not create parent folders in a volume: create the table folder first
    databricks fs mkdir $folder --profile $Profile
    if ($LASTEXITCODE -ne 0) { throw "Could not create folder: $folder" }
    Write-Host ("UPLOAD {0,-60} {1,9:N0} rows" -f $t.file, $t.rows)
    databricks fs cp "$local" "$target" --overwrite --profile $Profile
    if ($LASTEXITCODE -ne 0) { throw "Upload failed: $($t.file)" }
    $bytes += (Get-Item $local).Length
}

databricks fs cp "$manifestPath" "$VolumePath/manifest.json" --overwrite --profile $Profile
if ($LASTEXITCODE -ne 0) { throw "Upload failed: manifest.json" }

Write-Host ("`nDone: {0} tables, {1:N1} MB, extract {2}." -f $manifest.tables.Count, ($bytes / 1MB), $manifest.exported_at) -ForegroundColor Green
