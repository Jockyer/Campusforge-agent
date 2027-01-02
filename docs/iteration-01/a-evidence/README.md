# I2-02　成员 A 后端联调与交接

[任务书](../A.md) · [A-08 字段、错误及样例](contract.md) · [四份规约增量与追踪矩阵](specifications.md) · [实际请求与响应](http-samples.json)

**复验基线**　main `76757f8`，A 契约 `6d39b7e`、主控 `5690576`、登记及测试 `98ceef9`。独立分支 feat/a-i2-interview。集成副本额外读取 [B 的 PR #5](https://github.com/Jockyer/Campusforge-agent/pull/5) 在 `3dff8f6` 新增的四个模块和两个测试文件。A 分支未提交 B 文件。合入时应确保 B2-01 与独立校验器一同可用。

## I2-02 实测记录

测试日期 2027-01-01，UTC+8。均使用虚构标识、临时数据库和本机回环端口，未请求外部模型。记录中的进程号、任务号与端口来自当次实测。

http-samples.json 保留 I01、I02 完整请求响应，其他记录摘录关键字段。response_sha256 以完整响应按键排序、紧凑分隔符、原始 Unicode、UTF-8 编码计算。对照 I01、I05 重启前后各自摘要和不同进程号可核验恢复结果。

| 场景 | 预期 | 实测及证据 |
| --- | --- | --- |
| A 单独运行 | 无求解器时明确不可用，旧测试通过 | [40 项发现，33 通过，7 项依赖 B 跳过](a-only.txt)，15.679 秒 |
| A 与 B 组合 | 含本轮新增 8 项，全部通过 | [62 项通过，无跳过](suite-final.txt)，17.172 秒。含 B 的 120 个小规模请求对照 |
| 真实技术接口 | 旧五接口、固定面试、重启一致 | [52 条 Python HTTP 记录及独立 Node 代理检查](http-final.txt)。Node 请求不计入 52 条 |
| J01、J03 | I01 与 I05 两个编号，时段互换 | 两次均成功，各用 10 步。重启后按原编号逐字段相同。模拟关联写入失败返回 503，事务回滚 |
| J02 | 区分输入、无解、预算 | I02 精确定位 s9。I03、I04 分别在 1、9 步确定无解。零步预算返回 failed，伪造旧输出被拦截 |
| J04 | 干事隔离、成员禁读 | 两名干事、成员、管理员由测试会话模拟。读、导出、跨活动检查及审批均按权限拒绝。真实 C 会话待验 |
| J08 | 无模型仍能完成固定业务 | 值班、统计首次审批后可复用，面试直接求解。HTTP 旧工具拒绝重试和反向 409 通过 |
| R01–R04 组件验证 | G01 检查、参数复用和 G02 区分 | B 的公开合成树，I01 一处缺 10 分钟。3 份新数据间隔 9、10、11 分钟，分别 1、0、0 处，4 个任务仅 1 个批准版本。换室语义另审，12 分钟同室 0 处、异室 1 处 |
| R05 | 失效、越权、错误候选均不可运行 | 两个 R05 测试覆盖未知操作、操作超限、错误语义、拒绝、反向决定、过期、陈旧指纹、实现替换、无效报告、多版本歧义与执行预算 |

R01–R04 仅验证登记与解释路径。生成器未接入，不能据此统计真实生成次数或通过率。C 的真实 Web 工作台、Excel 交付、R06 冷启动与独立样本、R07 对照均不在本次实测内。Starlette 对现有 httpx TestClient 发出弃用提示，当前测试仍可复现。

## 复测步骤

Python 3.12.10，SQLite 3.49.1，FastAPI 0.165.1，Pydantic 2.14.4，Uvicorn 0.55.0，httpx 0.28.1，Starlette 1.11.2，Node 24.18.0。复用已装好 requirements-test.txt 的隔离环境，pip check 通过。原依赖 FastAPI 已带入 Pydantic，本轮显式声明使用 v2。以下命令在独立副本根目录运行。

**组合复测准备。** A 分支单测或已含 B 文件的交接副本跳过此段。仅在 A 提交 98ceef9 的干净临时副本运行。先核对抓取的提交，确保未混入其他改动。

```powershell
git fetch origin refs/pull/5/head
git rev-parse FETCH_HEAD
# 本次参考 3dff8f6f5642bc60033b3fd55e6aa8d4c9c9f52f
git restore --source=3dff8f6 --worktree -- backend/campusforge/b_interview_solver.py backend/campusforge/b_interview_validation.py backend/campusforge/b_rule_engine.py backend/campusforge/b_rule_matching.py backend/tests/test_b_i2_v05.py backend/tests/test_b_interview_validation.py
```

**运行和验收。** 在已激活的测试环境中执行。HTTP 脚本会启动和关闭独立服务。最后一行用于手动调试。

```powershell
Set-Location backend
$env:CAMPUSFORGE_STAGE = "B"
$env:CAMPUSFORGE_MODE = "mock"
$env:CAMPUSFORGE_DEMO_TOOL = "0"
$env:CAMPUSFORGE_DB = Join-Path $env:TEMP ("a2-" + [guid]::NewGuid() + ".sqlite3")
python -m unittest discover -s tests -v
python round1_http.py --web --evidence ("evidence-" + [guid]::NewGuid())
python -m uvicorn campusforge.api:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

同一终端环境重启时沿用原数据库路径。另开终端，从仓库根目录复验提交和历史回查。

```powershell
$base = "http://127.0.0.1:8000"
$t = Invoke-RestMethod "$base/tasks" -Method Post -InFile "docs/a-round1/interview/I01.json" -ContentType "application/json"
Invoke-RestMethod "$base/tasks/$($t.task_id)"
```

## 04 技术协作　A 向 B、C 交接

**C 集成边界。** 工作台 FastAPI 宿主可用下列方式挂载。其他宿主按同一契约对接。current_user 从已验证的服务端会话取得稳定字符串 id 和 role，owns_event 查询当前活动的合法所有者。两个参数由 C 提供，禁止直接信任浏览器提交的身份。只在受会话和写请求保护的应用下挂载，不把技术 app 整体暴露为 /api。路由自带 /api 前缀。技术服务只供可信本地进程使用。

```python
from campusforge.core import Agent
from campusforge.workbench import interview_router

agent = Agent(task_db_path, seed_demo=False)
app.include_router(interview_router(agent, current_user, owns_event))
```

| 角色 | 提交、读取、导出或检查面试 | 试验规则审核 |
| --- | --- | --- |
| 当前所属干事 officer | 可提交。读取还要核对提交人和活动，导出与检查另要求成功 | 403 |
| 其他干事 | 404，避免暴露记录存在性 | 403 |
| 成员 member | 403 | 403 |
| 管理员 admin | 业务面试入口 403，原技术入口另管 | 可查脱敏规则及决定 |
| 未登录 | 401 | 401 |

**B 集成边界。** 在可信后端调用 `Registry(agent).propose(task_id, tree, scope, version, expires_at=...)`。task_id 来源于已授权的成功排班，scope 为 all_adjacent 或 room_change，version 为三段数字，expires_at 为 Unix 秒。返回 rule_id，交给管理员审核。调用方负责确认来源归属并提供有效期。仅公开合成输入可用于候选验证。操作树由 B 提供，浏览器不得上传审批状态或操作树。审批请求体为 `{"approved":true,"fingerprint":"审核页当前指纹"}`。

**业务调用。** POST /api/events/{event_id}/checks 请求示例，task_id 替换为登录干事刚提交的成功编号。响应处理按 action 分支。generate 表示缺少适用候选，clarify 需补齐信息，reject 表示不支持，failed 表示检查失败，只有 reuse 时才解释 rows。

```json
{
  "task_id": "<I01.task_id>",
  "intent": {
    "operation": "read_only_check",
    "input_version": "interview.snapshot.v1",
    "target": "interviewer",
    "group_by": "interviewer_id",
    "filter": "all_adjacent",
    "parameter": "minimum_gap",
    "minutes": 10
  }
}
```

**规则身份。** 以 tool_id 和 version 唯一登记。body 包含来源任务编号与快照摘要、descriptor、tree、参数上下限、output_schema、policy、只读权限、实现摘要、rule_sha256、公开报告及其摘要、有效期。fingerprint 对整份登记内容取摘要。来源任务保留审计关联，匹配时按语义和参数域选择已批准版本。实现摘要覆盖 B 解释器、匹配器和独立校验器文件。切换上述文件版本或换行编码后须复核并重登。运行解释预算为 10000 工作量、1 秒，树上限 12 步、12000 字节。

| 变化 | 判定 |
| --- | --- |
| 换活动、换人或换可用时间 | 先检查新任务的归属与结果，再按原版重算 |
| 同一语义，阈值仍在参数域内 | 版本不变，每次单独记录阈值 |
| 仅换室时告警 | 独立语义。没有 G02 时提示待生成 |
| 操作树、参数域、策略、实现、权限或验证报告改变 | 旧许可不得沿用。新版本需重新验证、决定 |
| 同一语义有多个匹配版本 | 先澄清版本，不默认选最新 |
| 已拒绝、过期或验证失败 | 排除。未批准规则不得读取业务数据 |

**失败约定。** 任务对象分支见 [A-08](contract.md)。工作台无权或不存在分别按上表处理。请求体错误 422。非成功快照、审批页过时、反向决定或规则失效返回 409。存储不可用 503 TASK_STORAGE_UNAVAILABLE，解释器缺失 503 RULE_ENGINE_UNAVAILABLE。运行检查超预算为 failed / RULE_BUDGET_EXHAUSTED，异常为 failed / RULE_EXECUTION_FAILED，均无 rows，不得解释为零告警。

## 课程方法与评审记录

| 课程内容 | 本轮应用与复核点 |
| --- | --- |
| 第 2 章 §2.2、第 4 章 §4.1.2 增量过程 | 先固定字段与验收条件，再交付主控与持久化，最后接入独立试验登记。原五接口保持可复验 |
| 第 8 章 §8.1、§8.2.6 需求验证与追踪 | 逐项连接 FR、A2、实现方法、J/R 案例和原始记录。未签收项保留状态 |
| 第 9 章 §9.3、第 10 章及第 11 章行为建模 | 从干事重算用例提取活动、任务、规则和审批关系。时序图区分工作台、服务、求解和存储，状态图明确失败分支 |
| 第 12 章 §12.3.6–7、第 13 章 §13.6.1 与第 14 章构件设计 | 会话与归属查询由宿主提供，登记隐藏 SQLite 实现，求解器只接收请求副本和预算。试验接口不改变固定工具审批 |

**待复核。** B 复核字段、预算、版本及生成器交接。C 复核业务路径、活动归属、真实会话、版本姓名与导出。三人共同确认后再将结论、日期和参与人登记到飞书 04 §4.3。上述内容为 A 侧实测与交接，不代签团队验收。
