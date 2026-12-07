# 会员空间平台 · 业务员工作台线索池（工单 2343）

公海领取、主动放弃、主管转派三个接口的参考实现。
所有数据均为虚构演示数据，不含任何真实个人或企业信息。

## 范围

| 接口 | 说明 |
| --- | --- |
| `POST /api/sales/pool/leads/{id}/claim` | 顾问从公海领取线索 |
| `POST /api/sales/leads/{id}/release` | 负责人主动放弃到公海（原因必选） |
| `POST /api/sales/leads/{id}/transfer` | 主管 / 会所负责人转派给本团队顾问 |

`GET /healthz` 仅用于存活探针，`GET /openapi.json` 为框架自带。

## 技术栈与目录

- Python 3.11+、FastAPI、SQLAlchemy 2.0（同步 Session + `SELECT ... FOR UPDATE`）、Alembic、PostgreSQL 16
- 金额本工单不涉及；所有业务表统一带 `id(UUID) / org_id / site_id / created_at / created_by / updated_at / deleted_at`
- 配置与密钥只从环境变量读取（`app/config.py`，无任何硬编码连接串）

```
app/
  main.py          FastAPI 应用工厂、统一错误信封
  config.py        环境变量配置（上限、冷却天数、时区）
  db.py            engine / session factory
  models.py        sales_leads / sales_lead_owner_logs / sales_notifications / sales_consultants
  schemas.py       请求与响应模型（Pydantic v2）
  errors.py        ApiError -> {"error": {"code", "message", "details"}}
  iam.py           S2-IAM 桩：请求头身份与数据范围
  services/leads.py 三条业务规则实现
  routers/sales.py  三个路由
alembic/           初始迁移 0001_init_sales_lead_pool
tests/             AC 覆盖（含 10 并发 HTTP 领取）
docs/openapi.json  导出的 OpenAPI 3.1 描述
```

## 运行

```bash
python -m venv .venv && . .venv/Scripts/activate    # Windows
pip install -r requirements.txt

export DATABASE_URL="postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/DBNAME"
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

环境变量：`DATABASE_URL`（必填）、`DAILY_CLAIM_LIMIT`（默认 10）、`LEAD_HOLDING_LIMIT`（默认 150）、
`RECLAIM_COOLDOWN_DAYS`（默认 30）、`BUSINESS_TIMEZONE`（默认 `Asia/Shanghai`）、`IAM_MODE`（默认 `stub`）。
参见 `.env.example`。

## 测试

```bash
export TEST_DATABASE_URL="postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/DBNAME_test"
python -m pytest -q
```

测试会先执行 `alembic upgrade head`，每个用例前 `TRUNCATE` 四张表；并发用例会在随机端口起一个真实 uvicorn，
用 10 个线程同时发 HTTP 请求，而不是在进程内直接调 service。

## 规则与实现要点

1. **并发领取**：`SELECT ... FOR UPDATE` 锁住线索行后再判定 `pool_status`。10 个并发请求里只有第一个提交成功，
   其余在锁释放后读到 `owned`，返回 409 `POOL_ALREADY_CLAIMED`。响应体同时满足数据库层 `CHECK` 约束
   （`public` 必无 owner，`owned` 必有 owner）。
2. **每日上限**：按 `Asia/Shanghai` 自然日统计本人 `action=claim` 的归属日志条数（`[00:00, 次日00:00)`），
   达到 `DAILY_CLAIM_LIMIT` 后返回 422 `POOL_DAILY_LIMIT`。使用日志而不是线索行上的时间戳，
   避免线索被转派/放弃后重复计数丢失。
3. **持有上限**：统计 `owner_id=本人 AND pool_status=owned AND deleted_at IS NULL` 的线索数，
   达到 `LEAD_HOLDING_LIMIT` 返回 422 `LEAD_HOLDING_LIMIT`；转派时对目标顾问同样校验。
4. **回收冷却**：`recycled_from_owner_id` 与 `reclaim_blocked_until` 是公海回收/放弃写入的字段。
   本工单的 `release` 会把放弃人写为 `recycled_from_owner_id`，并设置 `reclaim_blocked_until = now + RECLAIM_COOLDOWN_DAYS`，
   防止「放弃后立刻抢回」刷报备时间；冷却期内原负责人领取返回 422 `POOL_RECLAIM_COOLDOWN`，其他人可正常领取。
   后续「公海回收」工单只需写这两个字段即可复用同一判定。
5. **领取语义**：成功后 `owner_id=本人`、`pool_status=owned`、`assigned_at` 与 `registered_at` 均为服务端当前时间，
   `stage` 保持不变；原报备时间写入归属日志 `payload.previous_registered_at`，不丢历史。
6. **放弃**：仅当前负责人可放弃（否则 403），`contracting` 阶段返回 422 `LEAD_RELEASE_FORBIDDEN`；
   原因枚举 `invalid_lead / demand_deferred / long_unreachable / other`，`note` 可选。
7. **转派**：仅 `supervisor` 与 `club_manager` 可调用（顾问调用 403）；目标必须是同 org、同团队的在职顾问，
   且未超持有上限；写 `action=transfer` 日志，并向原负责人与新负责人各写一条 `sales_notifications` 待发通知（通知服务桩）。
   转派不改 `stage`、不改 `registered_at`，只更新 `assigned_at`（新负责人的接手时间）。

错误信封统一为：

```json
{"error": {"code": "POOL_ALREADY_CLAIMED", "message": "...", "details": {}}}
```

| HTTP | code | 触发条件 |
| --- | --- | --- |
| 409 | `POOL_ALREADY_CLAIMED` | 线索已被领取 |
| 422 | `POOL_DAILY_LIMIT` | 当日领取数达上限 |
| 422 | `LEAD_HOLDING_LIMIT` | 本人/转派目标持有数达上限 |
| 422 | `POOL_RECLAIM_COOLDOWN` | 原负责人在冷却期内 |
| 422 | `LEAD_RELEASE_FORBIDDEN` | contracting 阶段放弃 |
| 403 | `FORBIDDEN` | 非负责人放弃 / 顾问转派 |
| 409 | `LEAD_NOT_OWNED` | 对公海线索放弃或转派 |
| 422 | `TRANSFER_TARGET_INVALID` / `TRANSFER_TARGET_OUT_OF_TEAM` | 目标不可用 / 跨团队 |
| 404 | `LEAD_NOT_FOUND` | 不存在或不在 org+site 数据范围 |
| 401 | `UNAUTHENTICATED` | 缺少身份头 |
| 422 | `VALIDATION_ERROR` | 请求体校验失败（如原因缺失/非法） |

## 依赖与对接点

- **S2-IAM（依赖工单）**：当前 `app/iam.py` 是从请求头读取 `X-Actor-Id / X-Actor-Role / X-Org-Id / X-Site-Id` 的桩。
  接入真实 IAM 时只改这一个模块：把 token 校验后的 `sub / role / org_id / site_id` 映射成 `Actor` 即可，
  业务层只依赖 `Actor` 与 org+site 数据范围。
- **通知服务**：转派不直接发消息，而是写 `sales_notifications`（`status=pending`）作为 outbox，由通知工单消费；
  本工单不实现真实推送。
- **公海回收**：本工单只读 `recycled_from_owner_id / reclaim_blocked_until`，并由 `release` 写入初值，
  回收任务可复用同一冷却判定。
- **线索主数据 / 阶段流转**：`sales_leads` 为最小可用投影（`lead_no/title/stage/pool_status/owner_id/...`），
  生产环境应改为读取线索主数据工单的表或视图；本工单不维护阶段流转规则。

## 数据库与环境说明

- 迁移：`alembic/versions/0001_init_sales_lead_pool.py`（4 张表 + 索引 + CHECK 约束），`alembic upgrade head` 可重复执行。
- 本工单不含相似度/模糊匹配，不需要 `pg_trgm` 扩展，因此测试使用 15433 端口的 PostgreSQL 16.16 实例即可，
  未启用任何扩展（仅 `CHECK` / B-tree 索引）。
- 软删除：所有查询都带 `deleted_at IS NULL`，本工单不提供删除接口。
