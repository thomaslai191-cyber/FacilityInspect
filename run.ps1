# 内部工单 — 启动脚本
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 [-Seed] [-Bind 127.0.0.1] [-Port 8090]
# 注：$Host 是 PowerShell 保留变量，故绑定地址参数名为 -Bind。
# 局域网手机填报需要 0.0.0.0（默认值）；只想本机看就传 -Bind 127.0.0.1。
param(
    [switch]$Seed,
    [string]$Bind = "0.0.0.0",
    [int]$Port = 8090
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

if ($Seed -or -not (Test-Path "$PSScriptRoot\data\plant.db")) {
    Write-Host "初始化数据库 + 预置示例数据 ..."
    python seed.py
}
Write-Host "启动 http://${Bind}:$Port  （Ctrl+C 停止）"
python -m uvicorn app:app --host $Bind --port $Port
