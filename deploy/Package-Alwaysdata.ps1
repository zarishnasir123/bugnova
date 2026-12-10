#requires -Version 5.1
<#
.SYNOPSIS
Packages the BugNova backend and a prebuilt frontend/dist for alwaysdata.
.EXAMPLE
.\deploy\Package-Alwaysdata.ps1 -BasePath /bugnova/ -OutputPath (Join-Path $env:TEMP 'bugnova-alwaysdata.tar.gz')
#>
[CmdletBinding()]
param(
    [ValidatePattern('\A/(?:[A-Za-z0-9_-]+/)*\z')]
    [string]$BasePath = '/bugnova/',

    [string]$OutputPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-PlainItem {
    param([string]$Path)

    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Symbolic links and junctions cannot be packaged ($Path)."
    }
    return $item
}

function Add-PackageFile {
    param([string]$RelativePath)

    $source = Get-PlainItem (Join-Path $repoRoot $RelativePath)
    if ($source.PSIsContainer) { throw "Expected a regular file ($RelativePath)." }
    $files.Add($RelativePath, $source.FullName)
}

function Test-InRepository {
    param([string]$Path)

    return $Path.Equals($repoRoot, [StringComparison]::OrdinalIgnoreCase) -or
        $Path.StartsWith($repoRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
}

$repoRoot = (Get-PlainItem (Split-Path -Parent $PSScriptRoot)).FullName
$tar = (Get-Command tar.exe -CommandType Application).Source
$tempRoot = (Get-PlainItem ([IO.Path]::GetTempPath())).FullName
if ($tempRoot.Length -gt [IO.Path]::GetPathRoot($tempRoot).Length) {
    $tempRoot = $tempRoot.TrimEnd('\', '/')
}
if (Test-InRepository $tempRoot) { throw 'The temporary directory must be outside the repository.' }

if (-not $OutputPath) {
    $archiveName = 'bugnova-alwaysdata-' + [guid]::NewGuid().ToString('N') + '.tar.gz'
    $OutputPath = Join-Path $tempRoot $archiveName
}
$output = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath))
if (Test-InRepository $output) { throw 'Choose an output archive outside the repository.' }
if ($output -notmatch '\A[A-Za-z]:\\.*\.tar\.gz\z') { throw 'The output must be a local path ending in .tar.gz.' }
if (Test-Path -LiteralPath $output) { throw "The output archive already exists ($output)." }
$outputDirectory = Get-PlainItem (Split-Path -Parent $output)
if (-not $outputDirectory.PSIsContainer) { throw 'The archive parent directory must exist.' }
while ($null -ne $outputDirectory.Parent) {
    $outputDirectory = Get-PlainItem $outputDirectory.Parent.FullName
}

$files = [Collections.Generic.Dictionary[string, string]]::new([StringComparer]::Ordinal)
$null = Get-PlainItem (Join-Path $repoRoot 'backend')
$null = Get-PlainItem (Join-Path $repoRoot 'backend/docs')
$null = Get-PlainItem (Join-Path $repoRoot 'backend/templates')
foreach ($path in 'backend/manage.py', 'backend/requirements.txt', 'backend/docs/openapi.yaml') {
    Add-PackageFile $path
}

foreach ($package in 'accounts', 'config', 'projects', 'tracking', 'ratelimits') {
    $packagePath = "backend/$package"
    $null = Get-PlainItem (Join-Path $repoRoot $packagePath)
    foreach ($subdirectory in '', '/migrations', '/management', '/management/commands') {
        $relativeDirectory = "$packagePath$subdirectory"
        $directory = Join-Path $repoRoot $relativeDirectory
        if (-not (Test-Path -LiteralPath $directory -PathType Container)) { continue }
        $null = Get-PlainItem $directory
        foreach ($file in Get-ChildItem -LiteralPath $directory -File -Filter '*.py') {
            if ($file.Name -cmatch '\A[A-Za-z0-9_]+\.py\z' -and
                $file.Name -notmatch '\A(?:conftest\.py|tests?\.py|tests?_.+\.py|.+_test\.py)\z') {
                Add-PackageFile "$relativeDirectory/$($file.Name)"
            }
        }
    }
}

foreach ($file in Get-ChildItem -LiteralPath (Join-Path $repoRoot 'backend/templates') -File -Filter '*.html') {
    if ($file.Name -cmatch '\A[A-Za-z0-9_-]+\.html\z') {
        Add-PackageFile "backend/templates/$($file.Name)"
    }
}
foreach ($required in @(
    'backend/config/alwaysdata_wsgi.py',
    'backend/templates/swagger_ui.html',
    'backend/accounts/management/commands/cleanup_expired_tokens.py',
    'backend/ratelimits/management/commands/prune_rate_limits.py'
)) {
    if (-not $files.ContainsKey($required)) { throw "Missing deployment file ($required)." }
}

$null = Get-PlainItem (Join-Path $repoRoot 'frontend')
$dist = Join-Path $repoRoot 'frontend/dist'
if (-not (Test-Path -LiteralPath $dist -PathType Container)) {
    throw "Build frontend/dist with VITE_WEB_BASE_PATH=$BasePath before packaging."
}
$null = Get-PlainItem $dist
Add-PackageFile 'frontend/dist/index.html'
$assetPrefix = $BasePath + 'static/assets/'
$index = [IO.File]::ReadAllText($files['frontend/dist/index.html'])
$references = [regex]::Matches($index, '(?i)<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*["''](?<url>[^"'']+)["'']')
if ($references.Count -eq 0) { throw 'frontend/dist/index.html has no built asset references.' }

$assetFilePattern = '\A[A-Za-z0-9][A-Za-z0-9._-]*\.(?:avif|css|gif|ico|jpe?g|js|mjs|otf|png|svg|ttf|webp|woff2?)\z'
$requiredAssets = foreach ($reference in $references) {
    $url = $reference.Groups['url'].Value
    if (-not $url.StartsWith($assetPrefix, [StringComparison]::Ordinal)) {
        throw "Build frontend/dist with VITE_WEB_BASE_PATH=$BasePath. Expected asset links under $assetPrefix."
    }
    $filename = $url.Substring($assetPrefix.Length)
    if ($filename -cnotmatch $assetFilePattern) { throw 'Invalid built asset reference in frontend/dist/index.html.' }
    "frontend/dist/static/assets/$filename"
}
if (-not ($requiredAssets -cmatch '\.(?:js|mjs)\z')) { throw 'The built frontend has no JavaScript entry point.' }

$null = Get-PlainItem (Join-Path $dist 'static')
$assetDirectory = Join-Path $dist 'static/assets'
$null = Get-PlainItem $assetDirectory
foreach ($asset in Get-ChildItem -LiteralPath $assetDirectory -Force) {
    if ($asset.PSIsContainer -or $asset.Name -cnotmatch $assetFilePattern) {
        throw "Unexpected file in the built asset directory ($($asset.Name))."
    }
    Add-PackageFile "frontend/dist/static/assets/$($asset.Name)"
}
foreach ($required in $requiredAssets) {
    if (-not $files.ContainsKey($required)) { throw "Missing built asset ($required)." }
}

$stage = Join-Path $tempRoot ('bugnova-package-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $stage
try {
    $archiveEntries = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    foreach ($file in $files.GetEnumerator()) {
        $destination = Join-Path $stage $file.Key
        $null = [IO.Directory]::CreateDirectory((Split-Path -Parent $destination))
        [IO.File]::Copy($file.Value, $destination)
        $entry = $file.Key
        while ($entry) {
            $null = $archiveEntries.Add($entry)
            $separator = $entry.LastIndexOf('/')
            if ($separator -lt 0) { break }
            $entry = $entry.Substring(0, $separator)
        }
    }

    $archive = Join-Path $stage 'release.tar.gz'
    & $tar '-czf' $archive '-C' $stage 'backend' 'frontend'
    if ($LASTEXITCODE -ne 0) { throw 'Creating the deployment archive failed.' }

    $contents = & $tar '-tzf' $archive
    if ($LASTEXITCODE -ne 0) { throw 'Listing the deployment archive failed.' }
    foreach ($entry in $contents) {
        if (-not $archiveEntries.Remove($entry.TrimEnd('/'))) { throw "Unexpected archive entry ($entry)." }
    }
    if ($archiveEntries.Count -ne 0) { throw 'The archive is missing expected entries.' }

    [IO.File]::Move($archive, $output)
    Write-Output "Packaged $($files.Count) files for $BasePath into $output"
}
finally {
    $stagingDirectory = Get-PlainItem $stage
    if ($stagingDirectory.FullName -ieq $stage -and
        $stagingDirectory.Parent.FullName -ieq $tempRoot -and
        $stagingDirectory.Name -cmatch '\Abugnova-package-[0-9a-f]{32}\z') {
        Remove-Item -LiteralPath $stagingDirectory.FullName -Recurse -Force
    }
}
