$ErrorActionPreference = "Stop"

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$server = Join-Path $root "skill-manager\server.py"
$port = if ($env:SKILL_MANAGER_PORT) { $env:SKILL_MANAGER_PORT } else { "4876" }
$url = "http://127.0.0.1:$port"

Start-Process -FilePath python -ArgumentList "`"$server`"" -WorkingDirectory $root -WindowStyle Hidden
Start-Sleep -Seconds 1
Start-Process $url

Write-Host "Skill Manager started at $url"
