#!/usr/bin/env bash
# /docs 演示脚本：用 curl 走一遍完整业务流程。
# 用法：BASE_URL=http://localhost:8000 scripts/demo.sh
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"

say() { printf '\n\033[1;36m== %s ==\033[0m\n' "$1"; }
post() { curl -sS -X POST "$BASE_URL$1" -H 'Content-Type: application/json' -d "$2"; echo; }
get() { curl -sS "$BASE_URL$1"; echo; }

say "健康检查"
get /health

say "当前联赛规则（默认：单日上限 85，1-35/36-50/51-65/66-85/86+ 分档）"
get /settings

say "创建投手与同日两场比赛（4/12 两场 + 4/13 一场）"
post /pitchers '{"name":"小王","jersey_no":"17"}'
post /games '{"game_no":"G-0412-1","game_date":"2026-04-12","home_team":"红队","away_team":"蓝队"}'
post /games '{"game_no":"G-0412-2","game_date":"2026-04-12","home_team":"红队","away_team":"白队"}'
post /games '{"game_no":"G-0413-1","game_date":"2026-04-13","home_team":"红队","away_team":"黑队"}'

say "第一场试算并发放许可（全新一天，上限 85）"
post /approvals/evaluate '{"pitcher_id":1,"game_no":"G-0412-1"}'
APV1=$(post /approvals '{"pitcher_id":1,"game_no":"G-0412-1","mode":"worst_case"}' | tee /dev/stderr | python3 -c 'import sys,json;print(json.load(sys.stdin)["approval_no"])')

say "占用中重复申领 -> 预期 409 APPROVAL_OPEN"
post /approvals '{"pitcher_id":1,"game_no":"G-0412-2","mode":"worst_case"}'

say "凭许可号确认登板，再重复确认（只记一次）"
post /approvals/confirm "{\"approval_no\":\"$APV1\"}"
post /approvals/confirm "{\"approval_no\":\"$APV1\"}"

say "第一场报完赛 30 球 -> 许可自动 completed，解除占用"
post /reports '{"pitcher_id":1,"game_no":"G-0412-1","pitch_count_low":30,"pitch_count_high":30,"verified":true}'

say "第二场发证：同日合计后余量 85-30=55"
post /approvals '{"pitcher_id":1,"game_no":"G-0412-2","mode":"worst_case"}'

say "待核球数演示：补一名投手，只报上下限 28-40"
post /pitchers '{"name":"小李","jersey_no":"23"}'
post /reports '{"pitcher_id":2,"game_no":"G-0412-1","pitch_count_low":28,"pitch_count_high":40,"verified":false,"note":"技术台未核清"}'

say "wait_clear 模式 -> 预期 409 PENDING_PITCH_COUNTS"
post /approvals '{"pitcher_id":2,"game_no":"G-0412-2","mode":"wait_clear"}'

say "worst_case 模式 -> 按 high=40 保守给 45 球"
post /approvals '{"pitcher_id":2,"game_no":"G-0412-2","mode":"worst_case"}'

say "更正演示：小王第一场 30 -> 80（留痕），并查看更正历史"
post /reports '{"pitcher_id":1,"game_no":"G-0412-1","pitch_count_low":80,"pitch_count_high":80,"verified":true,"correction_reason":"漏记补登"}'
get /reports?pitcher_id=1

say "次日（4/13）发证试算：80 球需休 3 天，预期不通过"
post /approvals/evaluate '{"pitcher_id":1,"game_no":"G-0413-1"}'

say "全部许可与登板记录核对"
get /approvals?pitcher_id=1
