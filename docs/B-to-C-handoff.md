# CampusForge B → C：本地演示后端与接口

基于 A 的 v0.1（`0198c00`）。B 沿用原有路由与 TaskResult，新增真实的固定工具审批、SQLite 注册和复用。工具仅包括纯数据排班、表格统计两项。没有调用 Codex 生成代码，也不执行模型代码；界面应标为「固定工具演示」，不用“动态生成”或“真实模型成本”描述本路径。

## 启动与前端接线

在合并这份改动的项目中，进入 `backend`。安装项目原有依赖，然后用下面的命令在本机启动。默认 B 模式不预置 A 的演示工具，第一次请求能走到审批。只能绑定回环地址，本版本没有生产级用户身份验证；本地前端若做开发代理，代理也只监听回环并且不公开。前端对外部署之前，需要单独加身份/角色控制、同源及 CSRF 防护，不能靠“来自回环”判断代理后的外部访问。

```sh
python -m uvicorn campusforge.api:app --host 127.0.0.1 --port 8000
```

前端同源调用，或用仅在本机运行的开发服务器代理：`GET /health` 应显示 `stage: "B"`。保留默认 SQLite 文件可观察服务重启后的复用；下次测试需模拟首次审批时，使用全新的数据目录，不清除原库。

| 请求 | 预期与界面表现 |
|---|---|
| `POST /tasks` | HTTP 201，提交 A 的 `backend/examples/schedule.json` 或 `table_summary.json`，必要时加对应 `task_type`。没批准时返回 `awaiting_tool` 及 `tool_spec`；显示人工审批按钮，不显示生成成功。 |
| `POST /tasks/{id}/approval` | `{"approved":true}`。HTTP 200、同一个 `task_id` 和 `trace_id`，结果是 `succeeded` 或排班无解时 `infeasible`。若审批拒绝，用 `{"approved":false}`，返回 `failed` 和 `TOOL_REJECTED`，不执行。 |
| `GET /tasks/{id}` | 用原任务 ID 查询结果及 `trace`。未知任务 404。 |
| `GET /tools` | B 已准入条目带 `status: "approved"` 和 `implementation: "vetted_fixed"`。未批准时不显示为可用。 |

重复相同的审批决定应返回既有结果，不会重复执行；相反的第二次决定为 409。非布尔请求为 422，发起审批的连接不是本机回环时为 403。前端不把错误响应当任务完成。

## 演示顺序

1. 用新库提交排班：首次进入 `awaiting_tool`；通过审批后显示 `s1→m1、s2→m2、s3→m3`。沿用原 ID 展示执行轨迹。
2. 对同规范改换一名成员后重新提交：新 task ID、同工具版本、轨迹含“复用”，直接得到新结果。
3. 提交表格样例并批准：分组结果 arts=1、sports=5。明确默认是固定工具，不是 Codex 生成。
4. 在一份新的数据库上拒绝首次候选：检查未出现已批准条目、任务的 `output` 仍为空。

## 验证边界

9 项回归通过。除 A 契约替身测试外，已用真实 A v0.1 和 B 的 FastAPI 路由（进程内 HTTP 测试客户端）、仓库排班与表格样例，在 mock 分类模式完成接入；未使用对外服务、未接远端模型、未跑 C 前端、未上线部署。尚未实现真实 Codex 生成和不可信代码隔离、工具禁用/回滚管理界面、外部部署鉴权；这些不能在交接中标作完成。

旧 A 演示与原 `http_smoke.py` 仍可用：显式设 `CAMPUSFORGE_STAGE=A`，其审批保持 409。

### 单独做 A+B 联调，不复用旧冒烟脚本

[A 的旧冒烟脚本](https://github.com/Jockyer/Campusforge-agent/blob/0198c00ec1d6027b0d47615401c0b764ecc3c4c6/backend/http_smoke.py#L26-L71) 会把 `CAMPUSFORGE_DEMO_TOOL` 强制设为 1，并要求审批返回 409。运行它只验 A，不论外面是否把该变量设成 0。

A+B 联调时，从已叠加 B 改动的 `backend` 启动，沿用 A 的 mock 分类但关闭预置工具，另开一个空库，不更改任何已有数据库：

```sh
db_dir=$(mktemp -d)
export CAMPUSFORGE_DB="$db_dir/integration.sqlite3"
export CAMPUSFORGE_STAGE=B CAMPUSFORGE_MODE=mock CAMPUSFORGE_DEMO_TOOL=0
python -m uvicorn campusforge.api:app --host 127.0.0.1 --port 8000
```

从另一个终端 POST `examples/schedule.json` 至 `http://127.0.0.1:8000/tasks`，先核 201、`awaiting_tool`、`tool_spec`、经过 A 校验的 `task_input` 和空 `output`，随后用返回的那个 ID 审批并 GET 核相同任务。停止进程，在保留上述变量的终端同样启动，保留数据库，提交同规范、不同成员的排班。核对结果的新任务 ID、同工具版本、复用轨迹及结果随输入变化；该示例是固定工具版，不把「没有生成调用」写成已实测真实生成服务。已使用两次独立进程和 HTTP 测试客户端验证等价路径，没有启动对外监听端口。

### 12/14 补验：固定工具记录跨进程复用
`backend/tests/test_b_restart.py` 在两个独立 Python 进程通过实际 B 的 FastAPI 端点使用同一个临时磁盘 SQLite：首次审批成功；关闭进程后，另一个进程可读回原任务，换一名成员后在同版本工具上直接得到新排班。测试分别覆盖 A 契约替身和 A v0.1 实现。真实 A 的运行使用 mock 分类，不调用远端模型、不执行生成代码；C 前端仍待联调。
