# 자동 수집 끄기: 작업 스케줄러에서 수집 작업을 지운다. (데이터는 그대로 남음)
$TaskName = "금융권 인턴 공고 자동 수집"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "자동 수집을 껐습니다."
} else {
    Write-Host "자동 수집이 이미 꺼져 있습니다."
}
