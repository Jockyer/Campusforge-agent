> 当前默认运行 B 版。[第一轮启动、审批与联调](../docs/a-round1/README.md) 使用独立的 round1_http.py。下文为 A 阶段历史说明。

# CampusForge — A 阶段交接说明

A 阶段提供有限校园任务的主控 Agent、输入校验、工具协议、已批准模拟工具检索执行、未命中时生成规格、SQLite 任务记录和 FastAPI 接口。**没有接入 Codex，也不执行任何模型生成代码。**

## 1. 本机运行与验收

在本目录运行以下命令（Python 3.10+，本地核心无第三方依赖）：

```powershell
python -m unittest discover -s tests -v
python demo.py
```

demo 使用虚构的社团数据，运行同一个请求的 `HIT`（本地模拟工具）和 `MISS`（空工具库）分支。输出是完整的 JSON 结果，退出后不留演示数据库。

HTTP 服务需要在本目录的虚拟环境中安装已列出的依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn campusforge.api:app --host 127.0.0.1 --port 8000
```

在启动正式服务之前，可执行一次真实回环 HTTP 测试：

```powershell
.\.venv\Scripts\python.exe http_smoke.py
```

该测试自动启动并关闭临时服务，不占用固定端口、不写入正式数据库。

打开 http://127.0.0.1:8000/docs 测试 API，或在另一终端用以下示例：

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/tasks' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([IO.File]::ReadAllText((Resolve-Path 'examples/schedule.json').Path))
```

默认 `CAMPUSFORGE_MODE=mock` 且 `CAMPUSFORGE_DEMO_TOOL=1`。将 `$env:CAMPUSFORGE_DEMO_TOOL='0'` 后重新启动服务，即可演示没有可用工具时输出规格；切换不会注册或删除任何工具。SQLite 默认存入 `data/campusforge.sqlite3` 并记录每次任务。

DeepSeek 可选模式：设置 `CAMPUSFORGE_MODE=deepseek`、`DEEPSEEK_API_KEY`（仅环境变量，不提交密钥）。默认使用同济大学 AGI 的 `https://agi.tongji.edu.cn/v1` 和 `DeepSeek-V4.1-Flash`，可通过 `DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL` 覆盖。未明确填写 `task_type` 时才调用外部 API 分类；只发送目标文本 `goal`，不发送结构化成员或表格数据。不要在目标中填写真实姓名、学号或其他敏感信息。`.env.example` 是变量参考，不会自动加载。网络调用失败返回 `failed`，不会悄悄用模拟结果代替。同济大学平台参考：[人工智能服务平台](https://nic.tongji.edu.cn/fwzn/kyfw/rgznfwpt.htm)。

真实联调命令（当前设备已确认同济校园网络直连可用）：

```powershell
$env:DEEPSEEK_DIRECT='1'
.\.venv\Scripts\python.exe http_smoke.py --live
```

`DEEPSEEK_DIRECT=1` 仅让模型请求使用本进程的直接网络连接，不修改系统代理配置；若网络本身不被平台接受，仍会返回 403。未设置时沿用系统代理。若进程没有 API Key，测试会以不回显的方式提示输入；只使用虚构目标，结束后不写入密钥或正式数据库。

## 2. 冻结的接口（v0.1）

| 接口 | 请求 | 返回 |
|---|---|---|
| `GET /health` | 无 | `status`, `mode`, `stage` |
| `POST /tasks` | TaskRequest | HTTP 201 + ToolResult（用业务状态区分完成、待工具、异常） |
| `GET /tasks/{task_id}` | UUID | ToolResult；不存在 HTTP 404 |
| `GET /tools` | 无 | `{ "tools": [...] }`；仅已批准的内置模拟排班工具（可禁用） |
| `POST /tasks/{task_id}/approval` | `{ "approved": true/false }` | A 阶段已有任务固定返回 409；格式无效返回 422；并不执行或注册未批准代码 |

### TaskRequest

服务端分配 `task_id`；客户端提交 `goal`、可选 `task_type`、`data` 和 `constraints`。类型目前限定 `schedule` 或 `table_summary`。示例见 `examples/*.json`。

- `schedule`：成员 `id/available_times/roles`，岗位 `id/time/role/required`，约束 `max_shifts_per_member`。按时间字符串精确匹配，不允许同一成员同一时段多岗；最多 16 人、12 个岗位时段、24 个岗位位置。岗位和成员 ID 不得重复。
- `table_summary`：结构化 `rows`，按 `group_by` 字符串列计数 `count` 或指定 `field` 数值列求和 `sum`；最多 100 行。未注册实际工具，返回规格；仅保留参与计算的列。

### ToolSpec

`tool_id`、`version`、`task_type`、`description`、`input_schema`、`output_schema`、`applicability`、`test_cases`（测试目标名称）和 `permissions`。输入输出采用 JSON Schema 形状；跨字段约束仍以 `validate_schedule` / `validate_table` 和实际独立测试为准。规格仅出自预先定义的低风险任务模板，不包含任意代码、网络、文件或系统权限。B 须为 `test_cases` 补充独立可执行测试，不能只相信生成者报告。

### ToolResult

`task_id`、`trace_id`、`status`、`task_type`、`task_input`（经过验证的 `data/constraints`；非法请求为 null）、`output`、`tool_id`、`version`、`tool_spec`（仅未命中时出现）、`error`（失败时 `code/message`）、`duration_ms`、配置的 `mode`、实际 `classification_source`（`explicit` / `mock` / `deepseek` / null）和 `trace`（事件数组 `{state,message,elapsed_ms}`）。

状态：`received → interpreting → searching → executing → succeeded / infeasible`；未命中走 `searching → awaiting_tool`。还可能出现 `invalid_input`、`needs_clarification`、`failed`。当前同步完成后整体保存；不是实时状态推送。`awaiting_tool` 表示需要工具，不代表已经生成或注册。

## 3. B 接力边界

主要入口为 `campusforge/core.py` 的 `Agent.submit`、`Agent.tools` 和 `specification`。以 `awaiting_tool` 的 `tool_spec`、`task_input` 作为 B 阶段输入；保留原任务 ID 与轨迹格式。B 需要实现真实工具注册、独立验证、受限环境执行和审批，不得把候选工具直接标记为已批准。模拟工具仍可用于离线演示，必须与真实结果明确区分。

- 不改变客户端字段和路由；有必要时由 A/B 共同更新契约与样例。
- 状态写入 SQLite，真实异步审批/恢复、持久工具库与版本控制由 B 实现。
- 当前工具匹配只覆盖两类明确任务及固定契约；不支持开放式任意任务、任意系统操作或模型生成代码运行。
- C 接手前在真实后端复验接口，提供独立测试结果和失败记录。

## 4. A 阶段验收样例

| 测试 | 预期结果 |
|---|---|
| 排班工具命中 | `succeeded`，全部岗位满足人数、资格、可用时间、冲突和班次限制 |
| 关闭模拟工具 / 表格任务 | `awaiting_tool`，有可信结构化 ToolSpec，无执行事件 |
| 同时段冲突、无可行人员 | `infeasible`，不返回虚假排班 |
| 缺字段、重复 ID、错误求和类型 | `invalid_input` |
| 未识别目标 | `needs_clarification` |
| DeepSeek 分类异常 | `failed`，不泄漏内部错误/密钥 |
| 重新打开同一 SQLite | 已保存任务可查询，结果、轨迹不变 |

本阶段本机验收：2026-12-07 在平台认可的当前网络上通过进程级直连完成真实同济 AGI 联调，实际模型为 DeepSeek-V4.1-Flash。三项真实任务测试均通过：排班 `succeeded`（719 ms）、表格统计 `awaiting_tool`（1484 ms）、超出范围任务 `needs_clarification`（891 ms）。HTTP 其余接口及审批拒绝、输入校验也通过；上述耗时为单次实测，不作为性能保证。B 阶段代码生成、隔离及注册不属于本次交付。
