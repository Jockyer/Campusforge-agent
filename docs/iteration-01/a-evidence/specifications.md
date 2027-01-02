# I2 v0.5　成员 A 规约增量

下列小节按四份正式规约的章节组织。任务状态与登记状态各自维护。工作台路由描述 A 侧可接入接口，真实会话、姓名映射和 Excel 展示由 C 联验。

## 03.1　需求规约

### 第 3 章　运行条件与外部接口

本地 Web 应用由工作台、主控服务与 SQLite 存储组成。技术服务仅绑定回环地址，工作台通过已认证业务入口提交。固定面试排班应能在分类模型和生成模型均离线时运行。运行环境采用 Python 3.12、FastAPI、Pydantic 2、Uvicorn，复验代理时使用 Node。B 的固定求解器和独立校验器是正式求解的必要组件。缺少组件时保留请求，明确提示未接入。

正常输入采用 interview.snapshot.v1。顶层只含 goal、task_type、data、constraints。面试类型须显式指定 interview_schedule。单次最多 24 名候选人、12 名面试官、24 个时段，每组 1–3 人，每名面试官最多 24 场。时段为同日分钟精度的左闭右开区间。同室不得重叠，跨室不得同时占用同一面试官。完整字段、约束和样例见[契约表](contract.md)。

### 4.15　排班、回查与只读检查

**用例 UC-I2-A　干事重算面试并检查间隔**

- 参与者为活动所属干事和试验工具管理员。前置条件为工作台已验证会话和活动归属。
- FR-13　干事提交完整快照。系统安排每名候选人恰好一次，每时段至多使用一次，所有面试官须同时满足资格、可用时间、场次和时间互斥约束。结果经独立校验通过后方可显示正式表。
- FR-19　干事修改可用时间，再次提交。系统生成新编号，允许按旧编号读取和导出对应的成功版本。名单展示使用该版本的业务映射。失败重算不覆盖原结果。
- FR-20　干事确认检查对象、相邻范围、阈值和比较方式。间隔小于阈值才告警。复用同版工具时用所选快照重新计算。若未找到适用版本，返回待生成状态，界面不得显示“检查通过”。
- FR-21　管理员核对操作树、只读权限、策略、版本及公开验证报告后做决定。拒绝和失效版本不能调用。变更实现或语义需重新验证和审批。
- NFR-05　每次读、导出、检查均核验当前活动和原提交人。普通成员不可读面试全表。管理员在试验审核入口只看规则和合成样例。
- 异常分支　I02 指向不存在的 s9，返回字段位置。I03 容量不足、I04 同人跨室冲突时无解。预算耗尽只说明搜索未完成。写入失败时请求返回 503，界面保留原任务号并明确本次未取得新结果。

## 03.2　需求分析规约

### 2.4　职责与领域关联

活动、提交人和任务之间用稳定标识关联。账号库保存账号、活动、姓名与业务版本映射。任务库存储求解快照及业务访问所需的最少关联。检查可以多次引用同一任务，也可由同一获批规则处理多个任务。审批只授予特定版本的规则读取所选快照的能力。

```mermaid
classDiagram
    class 活动
    class 干事
    class 面试任务
    class 检查记录
    class 规则版本
    class 审批决定
    干事 "1" --> "0..*" 活动 : 负责
    活动 "1" --> "0..*" 面试任务 : 收录
    干事 "1" --> "0..*" 面试任务 : 提交
    面试任务 "1" *-- "0..1" 输入快照
    输入快照 "1" *-- "1..24" 候选人
    输入快照 "1" *-- "1..12" 面试官
    输入快照 "1" *-- "1..24" 时段
    面试任务 "1" --> "0..*" 检查记录
    规则版本 "1" --> "0..*" 检查记录
    规则版本 "1" --> "0..1" 审批决定
```

### 5.5　行为模型与需求追踪

面试任务的可见状态如下。输入无效时不保存未经校验的名单。数据库提交失败在事务外返回 503，不向用户发布未持久化的任务。

```mermaid
stateDiagram-v2
    [*] --> received
    received --> interpreting
    interpreting --> invalid_input : 契约不满足
    interpreting --> needs_clarification : 未知类型
    interpreting --> failed : 求解组件不可用
    interpreting --> executing : 合法面试输入
    executing --> succeeded : 完整方案通过校验
    executing --> infeasible : 证明无解
    executing --> failed : 超预算或执行异常
    succeeded --> [*]
    infeasible --> [*]
    failed --> [*]
    invalid_input --> [*]
    needs_clarification --> [*]
```

| 需求 | 任务 | 关键实现 | 验收编号与自动化证据 |
| --- | --- | --- | --- |
| FR-13 | A2-01、02 | Interview、invalid_field、Agent.submit、execute | J01、J02，test_A201_A202、test_J02、HTTP I01–I05 |
| FR-19 | A2-03 | Agent.get_task、interview_scope、export | J03，test_J01_J03，HTTP I01-restart、I05-restart |
| FR-20 | A2-04、05 | verified、Registry.check、B.route_rule | R01–R04，test_R01_R02_R03_R04，仅合成树 |
| FR-21 | A2-04、05、06 | Registry.propose、review、decide、_entry | R05，两个 test_R05，含版本变化和报告失效 |
| NFR-05 | A2-06 | owner、load、admin | J04，test_J04，工作台会话替身 |
| FR-13、FR-19 回归 | A2-06 | StageB、固定求解、历史读取 | J08，test_J08、HTTP 审批与复用 |

测试名称为 [test_a_i2.py](../../../backend/tests/test_a_i2.py) 中的方法前缀。测试结果、复测命令与尚未验收的条件见[记录](README.md)。

## 03.3　概要设计规约

### 2.3　总体结构与图 3-4 增量

```mermaid
flowchart LR
    U[干事或管理员] --> W[C 工作台会话与角色]
    W --> A[A 业务路由]
    W --> C[(C 账号和活动库)]
    A --> M[Agent 主控]
    A --> R[试验登记]
    T[本机五条技术接口] --> S[StageB]
    S --> M
    S --> F[原固定值班与统计工具]
    M --> B[B 固定求解与独立校验]
    M --> D[(任务库)]
    R --> D
    R --> E[B 匹配与只读解释器]
```

工作台需在已有会话边界内挂载业务路由。技术服务不直接代理给普通用户。模型生成、管理员批准和规则调用分步完成。固定排班不依赖生成器。业务路由只依赖当前用户与活动归属查询，避免复制登录实现。

### 2.6　接口与权限

原 GET /health、POST /tasks、GET /tasks/{task_id}、GET /tools、POST /tasks/{task_id}/approval 保留。面试固定求解不加入原审批队列。工作台的管理员技术入口保持原权限。

| 业务接口 | 请求与身份 | 成功响应 |
| --- | --- | --- |
| POST /api/events/{event_id}/interviews | 所属干事，A-08 原始四字段 | 201，任务号、状态、输入、结果或错误 |
| GET /api/events/{event_id}/interviews/{task_id} | 当前归属和提交人均匹配 | 200，指定版本，隐藏内部轨迹 |
| GET /api/events/{event_id}/interviews/{task_id}/export | 同上，且任务成功 | 200，供 C 渲染的 JSON 快照 |
| POST /api/events/{event_id}/checks | 同上，task_id 和 intent | 200，reuse、clarify、generate、reject 或 failed |
| GET /api/rules/{rule_id} | 管理员 | 200，版本、树、策略、指纹和公开报告 |
| POST /api/rules/{rule_id}/decision | 管理员，fingerprint 和布尔值 approved | 200，原子记录决定与时间，同一决定可重试 |

### 2.8　逻辑数据设计

任务库原有 tasks、b_tools、b_approval 三表不改结构。接入工作台登记组件时按需增加下列三表。账号库仍由 C 管理，当前变更不迁移其既有五表。

| 表 | 键和主要字段 | 一致性 |
| --- | --- | --- |
| tasks | id 主键，result 为完整 TaskResult JSON | 合法面试保存 task_input、input_sha256、input_version、version、diagnostics、output 或错误。按编号追加 |
| interview_scope | task_id 主键，event_id、submitter | 与业务任务同事务写入。只保留关联标识 |
| trial_rules | id 主键，tool_id 与 version 联合唯一，body、fingerprint、decision、reviewer、decided_at | body 含来源任务、快照摘要和版本元数据。决定为空、0、1 分别表示待审、拒绝、批准 |
| trial_calls | id 主键，task_id、snapshot_sha256、rule_id、fingerprint、minutes、result、called_at | 绑定实际任务及精确规则版本。成功与失败均记录，业务排班不变 |

关联通过服务层校验。跨库记录由 C 在收到 201 后按任务号关联，工作台映射写入异常时须核对任务号后补记，不跨库假定原子性。

## 03.4　详细设计规约

### 5.12　主控分派、落库与异常恢复

图 4-7 增量描述一次业务提交。重算重复相同流程，始终创建新任务号。

```mermaid
sequenceDiagram
    actor O as 干事
    participant C as 工作台
    participant A as A 路由与主控
    participant B as B 固定求解器
    participant DB as SQLite
    O->>C: 选择活动并提交排班
    C->>A: 会话与活动归属检查
    alt 无权访问
        A-->>C: 401、403 或 404
    else 所属干事
        A->>A: 建立任务号并校验四字段
        opt 输入合法且组件可用
            A->>B: 输入副本、步数与时间预算
            B-->>A: 状态、输出或错误、诊断
            A->>A: 成功时复核快照与结果
        end
        A->>DB: 同事务插入任务和活动关联
        alt 写入成功
            DB-->>A: 提交
            A-->>C: 201 与业务视图
        else 写入失败
            DB-->>A: 回滚
            A-->>C: 503 无新结果
        end
    end
```

1. Agent.submit 按显式类型分派。既有分类器仅分类值班和统计。Interview 校验对象精确字段、严格整数与数组上限，invalid_field 检查引用、唯一性、时间及同室冲突，返回首个错误位置。
2. execute 对通过校验的请求深拷贝并按键排序计算输入摘要。向 solve_interview 提供另一份副本，限制 200000 步、2.0 秒。assert_bound_interview_output 按原始快照独立检查结果。预算中断记 failed，完整搜索无解记 infeasible。
3. Registry.propose 只接收后端提交的受限树。compile_rule 计算类型和树摘要，public_trials 用虚构数据验证临界值、同室、换室与参数边界。验证失败不建候选。协议、权限、参数域、解释器实现和公开验证摘要均进入指纹。
4. Registry.decide 在写事务中核对页面指纹，首次决定重验实现、公开样本、来源快照和有效期。同一决定返回原时间，反向决定返回 409。旧决定的回执不恢复已失效的使用资格。
5. Registry.check 只向 route_rule 提供仍有效的批准项。多个版本重合要求澄清。命中后 run_rule 在所选快照重算，将调用与版本绑定。无匹配只请求生成，不能直接解释未批准的树。检查失败保留原排班，返回独立错误。
