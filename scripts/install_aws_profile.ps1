<#
.SYNOPSIS
Safely imports an AWS IAM access-key CSV downloaded from the AWS Console into
$env:USERPROFILE\.aws\credentials under the [frostline] profile without printing
secrets or placing credentials inside the Git repository.
#>
param(
    [string]$CsvPath = "$env:USERPROFILE\Downloads\frostline-winterhacks-app_accessKeys.csv",
    [string]$ProfileName = "frostline",
    [string]$Region = "ap-south-1",
    [switch]$KeepCsv
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $CsvPath)) {
    throw "Access key CSV not found at '$CsvPath'. Download it from IAM -> Users -> frostline-winterhacks-app -> Security credentials -> Create access key -> Download .csv file."
}

$rows = Import-Csv -LiteralPath $CsvPath
if (-not $rows -or $rows.Count -lt 1) {
    throw "CSV file at '$CsvPath' is empty."
}

$row = $rows[0]
$accessKeyId = ($row.'Access key ID').Trim()
$secretAccessKey = ($row.'Secret access key').Trim()

if (-not $accessKeyId -or -not $secretAccessKey) {
    throw "Could not find 'Access key ID' and 'Secret access key' columns in '$CsvPath'."
}

$awsDir = Join-Path $env:USERPROFILE ".aws"
if (-not (Test-Path -LiteralPath $awsDir)) {
    New-Item -ItemType Directory -Path $awsDir -Force | Out-Null
}

$credPath = Join-Path $awsDir "credentials"
$cfgPath = Join-Path $awsDir "config"

function Set-IniSection {
    param(
        [string]$FilePath,
        [string]$SectionHeader,
        [string[]]$Lines
    )
    $existing = ""
    if (Test-Path -LiteralPath $FilePath) {
        $existing = Get-Content -LiteralPath $FilePath -Raw
    }
    $escaped = [regex]::Escape($SectionHeader)
    $pattern = "(?ms)^$escaped\r?\n.*?(?=^\[|\z)"
    $block = ($SectionHeader + "`r`n" + ($Lines -join "`r`n") + "`r`n`r`n")
    if ($existing -match $pattern) {
        $updated = [regex]::Replace($existing, $pattern, $block)
    } else {
        $prefix = if ($existing.Trim().Length -gt 0) { $existing.TrimEnd() + "`r`n`r`n" } else { "" }
        $updated = $prefix + $block
    }
    Set-Content -LiteralPath $FilePath -Value $updated -NoNewline -Encoding ascii
}

Set-IniSection -FilePath $credPath -SectionHeader "[$ProfileName]" -Lines @(
    "aws_access_key_id = $accessKeyId",
    "aws_secret_access_key = $secretAccessKey"
)

Set-IniSection -FilePath $cfgPath -SectionHeader "[profile $ProfileName]" -Lines @(
    "region = $Region",
    "output = json"
)

if (-not $KeepCsv) {
    Remove-Item -LiteralPath $CsvPath -Force
}

$masked = if ($accessKeyId.Length -ge 8) { $accessKeyId.Substring(0, 4) + "..." + $accessKeyId.Substring($accessKeyId.Length - 4) } else { "***" }
Write-Host "Installed AWS profile [$ProfileName] (region=$Region, key=$masked) into $credPath"
if (-not $KeepCsv) {
    Write-Host "Removed downloaded CSV from Downloads for security."
}
