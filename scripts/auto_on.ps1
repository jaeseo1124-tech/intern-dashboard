# 자동 수집 켜기: Windows 작업 스케줄러에 '5분마다 수집' 작업을 등록한다.
# 클라우드(GitHub)에서 접속이 막힌 수집처(config.json 의 local_sources)만 모아 GitHub 에 올린다.
# - 창이 뜨지 않음 (pythonw 사용)
# - 컴퓨터를 켜고 로그인해 있으면 Claude나 창을 켜 두지 않아도 계속 돌아감
# - 꺼져 있던 동안 놓친 차례는 켜지면 바로 한 번 실행
$ErrorActionPreference = "Stop"
$TaskName = "금융권 인턴 공고 자동 수집"
$Root = Split-Path -Parent $PSScriptRoot
$Pythonw = Join-Path (Split-Path -Parent (Get-Command python).Source) "pythonw.exe"
if (-not (Test-Path $Pythonw)) { throw "pythonw.exe 를 찾지 못했습니다: $Pythonw" }

$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument "-m collector.run --log --mode local" -WorkingDirectory $Root

# 지금부터 5분마다 무기한 반복 + 로그인할 때 한 번
$Every5 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$AtLogon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"

$Settings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 4) `
    -Hidden

$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger @($Every5, $AtLogon) `
    -Settings $Settings -Principal $Principal `
    -Description "금융권 인턴 공고 대시보드: 5분마다 사이트를 확인해 docs/data/jobs.json 을 갱신합니다. 폴더: $Root" `
    -Force | Out-Null

Write-Host "자동 수집을 켰습니다. 5분마다 창 없이, 클라우드에서 막힌 수집처를 모아 GitHub 에 올립니다."
Write-Host "기록: $Root\logs\collector.log"
