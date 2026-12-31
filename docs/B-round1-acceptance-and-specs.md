# B 第一轮验收与规约交接（12 月 31 日）

以 [第一轮分工](工作阶段.md) B-01～07、BD-01～07 为索引，基于已合并的 [PR #1](https://github.com/Jockyer/Campusforge-agent/pull/1) 与主线 53c68fd。以下是可合入四份规约的 B 章节，不替代 A 接口契约和 C 的统一编号。B-08～10 明确属于第二轮准备。

## 1. 第一轮验收清单

| 工作 | 当前实现与证据 | 结论 |
|---|---|---|
| B-01 排班 | `b_vetted_tools.schedule`；原有多座位、200 个小规模穷举对照；新增真实 A+B HTTP 路由正常与多人岗位 | 通过 |
| B-02 约束 | 新增不具备资格、人数不足、同一时段冲突/不在可用时段、班次上限、重复 ID 等测试；正常边界也核验 | 通过（仅离散时段 ID） |
| B-03 审批 | 初次等待、同意、拒绝、同决定幂等、反向决定 409；原有测试还覆盖非布尔、非回环、未知任务 | 通过 |
| B-04 注册 | 候选暂不出现在工具列表；批准后展示 `vetted_fixed`、版本、规格及权限，SQLite 只保存一条批准工具 | 通过 |
| B-05 复用 | 换成员 ID 和时间标签后直接输出新排班、任务 ID 不同，工具版本相同、不新增审批 | 通过 |
| B-06 重启 | `test_b_restart.py` 两个独立 Python 进程读取同一临时磁盘数据库，恢复历史、同版本复用 | 通过 |
| B-07 C 接入 | 本文 §3、§4、既有 [B→C接口](B-to-C-handoff.md) | 元数据已提供；真实前端待 C 联调 |

### 实测记录

- 2026-12-31 Linux / Python 3.12，FastAPI 0.141.1，httpx 0.28.1。源文件 Git blob SHA 与 53c68fd 对应文件完全一致。原集成 9 项通过；加入 `test_b_round1_acceptance.py` 的 8 项真实后端验收，共 **17 项通过（9.909 s）**，包含 200 个固定随机种子小规模穷举对照（是一个 unittest 方法的内部样本，不额外计入 17 项）。
- 复现：`cd backend`，按 README 安装依赖，执行 `CAMPUSFORGE_DB="$(mktemp -d)/bootstrap.sqlite" python -m unittest discover -s tests -v`。每个新增验收使用独立临时库；没有更改已有数据。
- `test_stage_b` 部分路径采用冻结 A 契约替身；`test_b_round1_acceptance` 使用实际 A/B 和 FastAPI TestClient，分类为 mock 或显式；重启测试使用实际独立进程及磁盘 SQLite。未验证真实浏览器集成、远端模型、生成代码或生产部署。
- `time` 是离散标签，仅检测同一字符串冲突；不声称检查 09:00–10:00 与 09:30–10:30 的区间重叠。C 应统一时间槽 ID；区间重叠、排班公平性/偏好优化及跨活动冲突属于后续扩展，而非本轮既有算法功能。

## 2. 需求规约 B 章节（BD-01）

| 建议需求 ID | 需求 / 验收 |
|---|---|
| B-FR-01 | 输入成员、岗位及约束，经 A 验证；成员/岗位 ID 唯一；必须满足岗位资格、可用时段、同一时段最多一班、每人班次上限以及岗位所需人数。所有岗位满足才返回成功。无可行解返回 `infeasible`，不得输出半成品排班。 |
| B-FR-02 | 首次无匹配工具时呈现明确的工具规格、适用条件和权限，未经人工批准不得执行；拒绝时任务失败、无输出、候选不进入已批准列表。 |
| B-FR-03 | 批准后注册工具 ID、版本、规范摘要并执行；同一任务的重复决定幂等，相反决定冲突。不同输入但相同已批准规范版本复用，无需再次审批。 |
| B-FR-04 | 持久化审批记录和工具注册；重启后工具库与历史结果可查询，仍能用已批准版本处理不同排班数据。 |
| B-NFR-01 | 固定白名单工具不需要网络、文件、系统操作权限。输入规模：1～16 人、1～12 岗位时段、每岗位 1～16 人、总位置≤24、每人上限1～12。无生产级认证，回环开发演示，不得公开部署。 |

约束定义：`members[].available_times` 与 `slots[].time` 使用同一规范的离散时段键，`roles` 与 `role` 使用同一资格键。岗位所需人数是硬约束，不是建议。A 对非法请求返回 `invalid_input`，B 对合法但无解返回 `infeasible`；应区别。

## 3. 需求分析规约 B 章节（BD-02、BD-03）

### 工具审批活动图

```mermaid
flowchart TD
    Req[提交目标及排班数据] --> Validate[A 分类与校验]
    Validate -->|非法输入| Invalid[invalid_input]
    Validate -->|合法| Lookup[固定工具规范及版本检索]
    Lookup -->|已批准且摘要匹配| Run[执行固定白名单工具]
    Lookup -->|同版本不同摘要| Conflict[VERSION_ALREADY_BOUND]
    Lookup -->|无批准| Verify[首次校验内置实现并保存候选]
    Verify --> Await[awaiting_tool]
    Await --> Decide{人工决定}
    Decide -->|拒绝| Denied[failed: TOOL_REJECTED]
    Decide -->|同意| Register[事务内注册、记审批]
    Register --> Run
    Run -->|有完整排班| Success[succeeded]
    Run -->|无解| Fail[infeasible]
    Success --> Save[持久化任务结果]
    Fail --> Save
    Denied --> Save
```

工具生命周期：未注册 → 已验证候选（approved=0）→ 已批准（approved=1）→ 相同规范复用（仍已批准）。**拒绝是任务级终态**，并不删除候选；下一独立任务仍需批准。当前没有工具撤销/禁用/回滚状态，故不画成已实现。

### 首次审批与再次复用时序

```mermaid
sequenceDiagram
    actor U as 操作者
    participant C as Web/API
    participant A as Agent
    participant B as StageB
    participant S as SQLite
    participant H as 固定工具
    U->>C: 首次排班
    C->>B: POST /tasks
    B->>A: submit + validate
    A->>S: 持久化 TaskResult
    B->>S: 查询版本 / 保存已验证候选
    B-->>C: awaiting_tool + tool_spec
    C-->>U: 展示规范 / 权限
    U->>C: 同意
    C->>B: POST /tasks/id/approval
    B->>S: BEGIN IMMEDIATE; 检查任务/候选/既有审批
    B->>H: 固定白名单执行
    B->>S: 更新 approved、审批与任务结果; COMMIT
    B-->>C: succeeded 或 infeasible
    U->>C: 换成员和时段再提交
    C->>B: POST /tasks
    B->>A: 新任务校验
    B->>S: 同 tool_id/version/digest 已批准
    B->>H: 执行新数据
    B->>S: 保存新结果
    B-->>C: 新任务结果 / 复用轨迹
```

## 4. 概要设计规约 B 章节（BD-04、BD-05）

`api.py` 负责 HTTP、请求审批校验与本机回环限制；`core.Agent` 校验结构、生成确定性规范/任务记录；`b_stage.StageB` 负责候选验证、批准、版本身份检查、工具注册和复用；`b_vetted_tools.py` 是固定白名单执行器/独立正确性校验器。A 原接口不变。工具规格由应用定义而不是模型提供的任意程序。

| 表（SQLite） | 字段及约束 | 用途 |
|---|---|---|
| tasks（A） | id TEXT PRIMARY KEY, result TEXT NOT NULL | JSON 保存任务结果与执行轨迹 |
| b_tools | digest TEXT PRIMARY KEY; tool_id/version/spec TEXT NOT NULL; approved INTEGER DEFAULT 0 CHECK(0/1); UNIQUE(tool_id,version) | 规范化 JSON 后 SHA-256；同版本不能对应不同摘要 |
| b_approval | task_id TEXT PRIMARY KEY; digest TEXT NOT NULL; accepted INTEGER CHECK(0/1) | 一个任务一个决定；关联任务及候选身份（应用层检查，当前无数据库外键） |

C 审批界面直接读取 `tool_spec`：`tool_id=campus.schedule`，`version=1.0.0`，description、input_schema、output_schema、applicability、test_cases、permissions 均由真实接口提供。网络/文件/系统操作均 false。审批后 `GET /tools` 只把已批准 B 工具作为 `vetted_fixed` 返回；`task_id`、`trace_id` 保持原值，后续提交产生新ID。拒绝为 `failed/TOOL_REJECTED`；审批冲突 409、格式非法 422、非回环 403、未知任务 404。显示 `error.code/message`，不得把 HTTP 201 自动视为排班成功。完整接口和正确启动环境见 [B-to-C-handoff.md](B-to-C-handoff.md)。

## 5. 详细设计规约 B 章节（BD-06、BD-07）

令 F 为总需求人数；建立有向容量网络：source→member（每人班次上限），member→(member,time)（容量1），(member,time)→slot（资格/可用时间匹配才连边，容量1），slot→sink（岗位所需人数）。残量网络 BFS 增广，每次增加 1 个流量。若无法继续增广且流量小于 F 则无解；等于 F 时从消耗的分配边抽取成员和岗位 ID。反向残量边允许撤回之前贪心的选择。每条可行排班对应一个整数流，反之亦然，所以满流量等价于存在满足全部硬约束的排班。建图规模 O(MS)，增广至多 F（本轮≤24），时间 O(F(V+E))，空间 O(V+E)。

```mermaid
flowchart TD
    Input[已校验排班数据] --> Graph[构建容量网络]
    Graph --> BFS[BFS 寻找增广路]
    BFS -->|无路且不足 F| No[返回 None]
    BFS -->|有路| Aug[更新正反向残量; flow+1]
    Aug --> Full{flow=F?}
    Full -->|否| BFS
    Full -->|是| Extract[提取流量为1的分配边]
    Extract --> Check[独立检查资格/时段/人数/上限]
    Check -->|正确| Output[返回 assignments]
    Check -->|违反| Error[拒绝无效结果]
```

| 类/方法或函数 | 职责 |
|---|---|
| `Agent.submit`、`validate_schedule`、`specification`（A） | 固定契约验证、生成任务类型规范；不信任模型代码 |
| `StageB._identity` | 白名单类型、规范等值、版本 ID 及权限检查；计算确定性摘要 |
| `StageB.submit` | 查询已绑定版本，验证首次候选或直接复用批准工具 |
| `StageB.approve` | BEGIN IMMEDIATE 下防重复/冲突审批，执行并写入结果；拒绝不运行 |
| `StageB._run` / `_save` / `tools` | 执行白名单、记录状态、持久化与返回注册工具 |
| `verify`、`schedule`、`assert_schedule` | 固定自检、最大流求解、独立结果约束校验 |

`assert_schedule` 对每条分配检查成员资格、时段可用、不重复占用，再计数校验每岗位所需人数和每人班次上限；未找到完整流不输出部分结果。B 测试覆盖上述需求；C 统一追踪矩阵时可引用 B-FR-01 ↔ 排班/约束测试，B-FR-02/03 ↔ 审批、注册与复用测试，B-FR-04 ↔ 重启测试。运行失败导致事务回滚；不声称支持跨网络 exactly-once 或未完成任务崩溃自动恢复。

## 6. 第二轮可行性与依赖（B-08～10；未交付真实生成）

- B-08：当前 A 已有 mock 分类器和可配置的 DeepSeek HTTPS 分类适配（默认 `https://agi.tongji.edu.cn/v1`、`DeepSeek-V4.1-Flash`，见 `deepseek.py`）。其返回仅受限任务类型，不能作为代码生成已经可用的证据。真实访问、额度、允许的代码生成模型与校园网络条件没有实际确认；不读取私人 API key 或消费账户余额。建议 A/B 在团队确认模型、凭证来源与预算后，用无个人数据的结构化小样本记录模型、请求量、Token/费用、超时、错误和 JSON/schema 通过率；未通过则保留固定工具。
- B-09：第二轮建议独立低权限执行进程/容器：默认禁止网络、只读代码与输入、仅临时目录可写、无密钥/宿主 Socket、CPU/内存/时间/输出限制；预设标准输入输出协议，拒绝外部命令、危险导入与异常输出，人工审批绑定内容哈希后才注册；独立验证器必须校验业务正确性。隔离边界须用良性探针验证文件/网络/超限被阻断，未验证之前绝不执行不可信模型生成物。当前未实现或实测这一隔离方案；仅确认测试环境存在 bwrap/unshare 命令，存在命令不证明隔离可用。
- B-10：面试排班原型待 A-08 契约明确人员、面试官、时间窗口、岗位资格、每场人数、评委/候选冲突与容量。先编写独立验证 oracle 和正负样例；合同确定后生成候选工具、限定输出 schema、通过隔离执行与 oracle 后才审批，版本/摘要一致可复用。面试与值班约束不同，不直接把值班工具重命名为面试算法。当前没有已验证真实代码生成、隔离运行、面试契约或生产部署；不阻塞第一轮固定排班交付。

## 7. 与组内第一版正式规约同步（2026-12-31，B 复核）

已对组内协作文档现有章节和图表逐项核对，保持 C 统稿的编号和 A/C 内容。B 以实际代码及本轮 17 项测试为准，在以下对应位置补充复核与验收，不替换原规约。私有协作链接不随公开代码仓库发布。

| 组内文档 | 已同步位置 | 对应本文件内容 |
|---|---|---|
| 03.1 需求规约 CF-I1-01 | 2.6 业务规则与边界（BR-01～08），3 与 4 的接口及用例要求一致；在 2.6 后新增 B 复核记录 | §2 BD-01、§1 B-01～06 |
| 03.2 需求分析规约 | 2.3.3 行为建模，图 2-11～2-13 及后续复用流程；在图 2-13 说明后增加 B 行为复核 | §3 BD-02/03 |
| 03.3 概要设计规约 | 2.2.3 工具管理、2.4.4 P04、2.6.4 数据表；在 2.6.4 后增加 B 设计复核 | §4 BD-04/05 |
| 03.4 详细设计规约 | 5.4～5.7：StageB、最大流、独立结果校验、事务和复用；在 5.5.3 后增加 B 详细复核验收 | §5 BD-06/07 |
| 05 测试与验收 | B-01～07 验收结果、复现入口和真实测试范围 | §1 与 B-round1-test-results.txt |

当前第一版 B 实现及文档验收已完成，PR #2 待组长审核合入；C 真实前端联调、组内统稿和正式批准仍需对应负责人完成。第二轮 B-08～10 的真实模型、隔离与新任务契约未验证，不计入第一版通过范围。后续如实现、接口、状态或测试结果变化，由 B 同步维护仓库与协作规约对应位置，保留原始测试输出与版本。
