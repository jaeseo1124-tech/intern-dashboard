# 자동 수집 상태 보기: 작업이 켜져 있는지, 마지막/다음 실행 시각, 최근 기록
$TaskName = "금융권 인턴 공고 자동 수집"
$Root = Split-Path -Parent $PSScriptRoot
$t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $t) { Write-Host "자동 수집: 꺼짐" } else {
    $i = $t | Get-ScheduledTaskInfo
    Write-Host ("자동 수집: 켜짐 ({0})" -f $t.State)
    Write-Host ("마지막 실행: {0}  (결과 코드 {1}, 0이면 정상)" -f $i.LastRunTime, $i.LastTaskResult)
    Write-Host ("다음 실행: {0}" -f $i.NextRunTime)
}
$log = Join-Path $Root "logs\collector.log"
if (Test-Path $log) {
    Write-Host ""
    Write-Host "최근 기록:"
    Get-Content $log -Encoding UTF8 -Tail 12
}
