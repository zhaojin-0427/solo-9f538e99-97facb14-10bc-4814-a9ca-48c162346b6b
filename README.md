# 少年棒球联赛 · 投手登板核准服务

同一天打两场时，裁判凭本服务在赛前核准每位投手**下一场还能投几球**。
FastAPI + SQLite 实现，Docker Compose 一键启动，交互文档在 `/docs`。

## 一、做成的功能

### 1. 联赛规则（赛前配置）
- `PUT /settings` 配置**单日总球数上限**和**按单日总球数分档的休息天数**；分档要求从 1 球起首尾相接、无缺口无重叠，最后一档开放上限，请求体不合法直接 422。
- 内置默认规则（可整体替换）：单日上限 **85 球**；1–35 球休 0 天、36–50 休 1 天、51–65 休 2 天、66–85 休 3 天、86+ 休 4 天。

### 2. 基础数据
- 投手 `POST/GET /pitchers`；比赛 `POST/GET /games`（比赛号唯一、带比赛日期）。

### 3. 记分员报数与更正（`/reports`）
- 按**投手 + 比赛号**报完赛；球数核清就报确定值（`low=high, verified=true`）。
- 球数没核清可**先报整数上下限**（`low <= high, verified=false`），之后再次提交即**更正**，每次覆盖自动写入 `pitch_report_corrections` 留痕（旧值/新值/原因/时间）。

### 4. 球数合计与休息计算
- **同一比赛日各场球数合计**（按日聚合，含同日多场）。
- 休息从各比赛日**次日起按整日算**：比赛日 d、新比赛日 D，可计入的完整休息日为 `D-d-1`，与分档要求比较；同日场次不检查休息。
- 待核球数一律按**最不利上限 high** 参与合计与分档判定。

### 5. 登板许可（`/approvals`）
- `POST /approvals/evaluate` 只试算不发证，返回同日合计、待核余量、逐日休息复核、本场可投上限及不通过原因。
- `POST /approvals` 发证，两种模式任选：
  - `worst_case`（默认）：有待核球数时按最不利计数先给本场可投上限；
  - `wait_clear`：存在相关待核球数时返回 409 `PENDING_PITCH_COUNTS`，等核清再发。
- **休息未满或没有可投余量（余量 ≤ 0）一律不发**，返回 422 与原因。
- 许可号格式 `APV-日期-P投手ID-随机后缀`，附发证依据快照（占用、待核余量、是否 worst-case）。
- **每位投手同时只能持有一张未结束许可**（数据库部分唯一索引兜底）：报完赛（许可转 `completed`）或许可作废（`voided`）后才能再领。
- `POST /approvals/void` 人工作废，立即解除占用。

### 6. 确认登板与复核
- `POST /approvals/confirm` 凭许可号确认，按**最新计数**重新复核：
  - 最新余量不足、休息不满足，或最新余量**低于许可载明的本场上限（超量）**→ 许可作废（`voided`，带原因）、解除占用，返回 409 `APPROVAL_VOIDED_AT_CONFIRM`；
  - 通过则写入 `appearances` 登板记录，许可转 `confirmed`；
  - **重复确认只记一次**：同一许可再次确认返回 `already_confirmed=true` 并沿用原 appearance_id，已登板记录照留。
- 报完赛会自动把该场占用中的许可置为 `completed`，释放领证资格。

## 二、启动方式

### Docker Compose（交付形态）
```bash
docker compose up --build
# 打开 http://localhost:8000/docs （根路径 / 自动跳转 /docs）
```
SQLite 文件持久化在宿主机 `./data/league.db`，容器重建不丢数据；带 `/health` 健康检查。

### 本地直接运行
```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 演示与测试
```bash
# 端到端 curl 演示（需先启动服务）
scripts/demo.sh

# 自动化测试（8 个用例）
pytest -q
```

## 三、实测结果

环境：Python 3.11 + FastAPI 0.115 + SQLAlchemy 2.0，SQLite（Docker 运行时为 `/data/league.db`）。

### 自动化测试：`pytest -q` → 8 passed
| 用例 | 验证点 | 结果 |
| --- | --- | --- |
| `test_same_day_two_games_capacity_and_release` | 同日两场：首场 85 球额度、占用期拒发、重复确认只记一次、报完赛自动解除占用、第二场余量 85−30=55 | 通过 |
| `test_same_day_zero_capacity_rejected` | 同日已报 85 球后再领证 → 422 无可投余量 | 通过 |
| `test_pending_worst_case_and_then_verify` | 待核 28–40：wait_clear 拒发（409）；worst_case 按 high=40 给 45 球；核清为 30 后确认通过 | 通过 |
| `test_correction_makes_approval_void_at_confirm` | 30→80 更正留痕；确认时按最新计数复核，许可作废（409）；解除占用后按新口径重发只剩 5 球 | 通过 |
| `test_rest_tiers_full_days` | 40 球需休 1 天：次日（0 个完整休息日）拒发，隔日（1 个完整休息日）通过；35 球档休 0 天次日可投 | 通过 |
| `test_rest_tier_change_via_correction` | 35→60 更正后分档升到休 2 天，次日确认复核作废 | 通过 |
| `test_manual_void_releases_hold` | 人工作废后占用释放、可重新发证 | 通过 |
| `test_settings_validation` | 分档不连续 422；合法整体替换成功 | 通过 |

### 真机端到端（uvicorn 实跑 + `scripts/demo.sh`）
- 首场许可 `granted_limit=85`；占用中重复申领 → 409 `APPROVAL_OPEN`；
- 两次确认同一许可：第一次生成 appearance，第二次 `already_confirmed=true`、同一 `appearance_id`；
- 报 30 球完赛后许可自动 `completed`，第二张许可 `granted_limit=55, based_on_today_usage=30`；
- 待核 28–40：wait_clear → 409 并回带试算明细；worst_case → `granted_limit=45, worst_case=true, pending_margin=12`；
- 30→80 更正后确认第二张许可 → 409 `APPROVAL_VOIDED_AT_CONFIRM`，原因“最新可投余量 5 球低于许可载明的本场上限 55 球”；重发得 `granted_limit=5`；
- 80 球次日试算：需休 3 天、完整休息日 0 天，`eligible=false`；
- `/docs`、`/redoc`、`/openapi.json` 均 200。

> 说明：本沙箱未安装 Docker 守护进程，Dockerfile/compose 已通过 YAML 校验与等价的本地 uvicorn 实跑验证，未在本机执行 `docker compose build`。

## 四、待补项 / 已知边界
1. 未加鉴权与多租户：当前默认信任内网调用，正式使用需补 API Key/JWT 与操作人审计字段。
2. 并发以 SQLite 单库 + 部分唯一索引兜底；高并发或多实例部署建议换 PostgreSQL（模型已带 `postgresql_where` 部分索引）并加行级锁/事务重试。
3. 比赛/投手暂无删除接口（报数与许可存在外键 RESTRICT），需要管理后台时再补软删除。
4. 尚未做报名册、球队维度聚合与按投手的历史球数报表导出。
5. 分档采用严格连续覆盖校验；若联赛需要“跳档/并列档”规则需放宽校验。
6. 日期按服务器本地日期处理，未做时区建模（联赛场景均为本地比赛日，够用但需知悉）。
