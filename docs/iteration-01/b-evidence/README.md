# B2-03 先期交接：面试独立校验器、候选身份与实测记录（2027-01-01）

> 历史 v0.4 先期记录（2027-01-01 17:20）；组长随后改为 v0.5 任务书。本轮现行实现、编号、预算及边界见 [v0.5 交接](v0.5.md)。任意代码生成/隔离已延期，不阻塞固定求解与受限解释器。以下保留历史证据。

基线 `fe47b37fab9c2354301c445b0800b593e613dfa9`，以 [B 任务书](../B.md)、[A2-01](../A.md)、[A-08 草案及 fixtures](../../a-round1/interview/README.md) 为准。A2-01 尚未冻结，本文是 B 先期交付给 A 的**协议建议**，待共同确认；不把草案直接注册成正式业务类型。PR #4 为先前评审，互不修改。

## B2-03 / 独立校验器（已实现、实测）

[`backend/campusforge/b_interview_validation.py`](../../../backend/campusforge/b_interview_validation.py) 是纯函数、无求解器或生成器依赖、无执行/注册权限的校验模块。可传入可信的原请求快照和候选输出，验证字段、标识、引用、单日半开区间和同房间资源，及全员恰好一次、slot 容量、房间一致、双方可用、部门资格、panel 人数与去重、面试官场次与跨房间时间冲突。接受非唯一解和任意输出顺序。非法请求抛 `InterviewInputError`（由 A 映射 `invalid_input`），输出约束失败抛 `InterviewOutputError`（候选验证/运行失败，不得作为无解证明）。不依赖任何模型给出的正确性声明。

- `validate_interview_request(request)` 返回索引；仅为独立校验器的输入防御，不取代 A 的正式入口。当前草案要求显式 `interview_schedule`，输入 ID 已规范化（首尾空白由 A 在边界规范化，此模块拒绝未规范化快照），单日 HH:mm，不接受 24:00，数量限制沿用草案。最终版本冻结时 A/B 同步变更。
- `assert_interview_output(request, output)` 检查成功输出并返回 None，抛错即失败；**不** 验证 `output=null` 代表无解。搜索超时、预算耗尽、隔离失败、非法输出不能误报 `infeasible`。对小规模样例的穷举才提供可行性对照。
- `request_digest(request)` 对实际合法快照作 UTF-8、键排序、紧凑 JSON SHA-256（数组顺序保留）。`assert_bound_interview_output(request, output, executed_input_sha256=...)` 比较可信执行器与提交快照的摘要后再校验输出；摘要必须由可信执行器从实际输入产生，不能信任候选模型自报标记，也不能靠摘要判断任一错误答案是否合理。对 I05 测试旧输入摘要及旧结果分别被拒绝。

独立测试 [`test_b_interview_validation.py`](../../../backend/tests/test_b_interview_validation.py) 枚举 fixture 与合成小样本；刻意用不同的直接判定逻辑（HH:mm 字符串排序、面试官配对与场次计数）对照验证器，不依赖生产求解器；每组候选人、面试官、时段各 1–3。包含 I01 邻接、I02 非法引用、I03 上限无解、I04 跨房间重叠无解及同房间重叠非法、I05 新输入/旧摘要、完整性和多评委等负例。

### 实测结果

Linux / Python 3.12.16 / FastAPI 0.141.1 / httpx 0.28.1，基线后端和 fixture 文件逐一校验 Git blob 哈希，临时 SQLite（不影响个人/组内库）。

```bash
cd backend
CAMPUSFORGE_DB="$(mktemp -d)/test.sqlite" python -m unittest discover -s tests -v
```

实际 44/44 通过（32 个原回归 + 12 个 B2-03 独立验证测试方法，10.420 s）。其中 1 个测试方法对 120 组固定种子小输入枚举 6,671 个候选输出，32 组有解、88 组无解，与独立判定全一致。不能把 6,671 个内部枚举当作额外 unittest 数，也不能把它们算成正式面试端点/生成/E01–E03 测试。原始输出见 [test-results.txt](test-results.txt)。

## 给 A 的候选身份和准入协议（拟议；不改变现有 StageB）

候选身份不等同于任务输入或模型名。A2-01 冻结规格后，由可信端生成 canonical manifest，建议至少包含：

| 字段 | 来源与判定 |
|---|---|
| `task_type`, `tool_id`, `version` | 独立 `interview_schedule`, `campus.interview_schedule`, 初始 1.0.0（待确认），固定合法值 |
| `spec_sha256`, `contract_version` | 可信 A 冻结规范的规范化 JSON 摘要及版本 |
| `artifact_sha256`, `artifact_ref` | 可信 B 接收隔离验证的精确实现字节摘要及本地只读对象引用；不接受模型自报 |
| `permissions`, `policy_sha256` | 明确权限（默认皆 false）和执行器策略版本/资源预算的规范化摘要 |
| `candidate_sha256` | 可信端对上述不可变身份字段规范化 JSON SHA-256；不包含任务名单、时段、显示文案或生成时间（如文案属于已批准规格本身则由 spec 摘要覆盖） |
| `validation_report_id`, `validation_report_sha256` | 可信 B 生成的与 candidate_sha256、spec、artifact、policy 绑定的报告；实际 probe、fixture/负例、隔离策略、环境、源码/证据摘要及通过/失败状态；无实际结果不得伪造 |
| `generation_source`, `model_id`, `generated_at`, `elapsed_ms`, `token_usage` | 审批可见脱敏来源记录；未知项写“未提供”，不影响业务结果的身份计算 |

审批请求仍使用 `POST /tasks/{task_id}/approval`，HTTP 请求体严格为 `{"approved": true}` 或 `{"approved": false}`（布尔字段 `approved`；`accepted` 仅是内部审批参数/数据库列，不是 HTTP 字段，错误字段或非布尔值返回 422），由 A 保存任务输入快照、B 保存候选和验证记录；批准时从持久化记录按 `task_id` 重新读取、校验候选身份/报告/策略和原输入快照，事务内绑定一个决定及实现身份，重复同决定返回原结果、反向 409。业务执行只允许验证通过且批准的原实现，重新核对 artifact digest、策略绑定和实际输入摘要；拒绝不执行、不登记为可用工具；预算/隔离失败、异常输出为 failed，业务无解只能在有正确求解结论时为 infeasible。不依赖已批准固定值班工具的旧授权；同一 `(tool_id,version)` 不可重绑另一候选摘要，差异需升版/验证/审批。跨进程重启从持久化对象读取复核，保持既有固定工具授权；具体表结构、事务和恢复语义待 A/B 确认。不得在事务中无限阻塞长时间生成；实施时单独定义可恢复的执行登记与结果提交机制。

合法输入新值不改变候选身份；每次执行记录新的 task_id/trace_id、可信 `executed_input_sha256`、已批准 candidate_sha256、报告摘要和运行状态，独立校验输出；相同规格/实现/策略直接复用。未批准的生成候选不加入 HANDLERS 固定白名单，不伪造通过、拒绝或成功结果。A 当前的类型分派和 B `_run` 错误码均未改。

## B2-01 模型与 B2-02 隔离（尚未通过）

- 校园平台公开信息 https://nic.tongji.edu.cn/info/1195/1594.htm 列个人 OpenAI 兼容 API、DeepSeek-V4.1-Flash 及试运行额度。当前没有可核实的团队已获许可 API 凭证、实际模型调用权限/余额，且 A2-01 规格未冻结：未发送真实生成请求、未消耗额度、无模型生成记录。选择仍待实际可用性确认；Mock/分类调用不是生成验收。
- 本次环境只做无害进程启动预检。`bwrap --version` → 0.12.0；`unshare --version` → util-linux 2.41.5。尝试 `timeout 3s bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind /lib64 /lib64 -- /usr/bin/true`，返回 `bwrap: loopback: Failed to create NETLINK_ROUTE socket: Operation not permitted`，退出 1。隔离器启动失败，不能证明文件、网络、环境或资源边界已隔离；不以不同命令规避平台限制，保持生成物执行关闭。下一步需独立获准环境，再用合成标记和无害探针验证正常 I/O、文件/环境/网络拒绝以及资源限额、清理与失败记录。正式 E01–E03 均未执行，现有固定工具路径继续可用。

## 给 C 的可验证边界与飞书映射

可展示上面的 44 项实测、独立对照、失败类型；不是浏览器预览、正式面试或真实生成。正式 03.1 2.6/4.10、03.2 2.3.3/面试附录、03.3 2.2.3/2.4.4/2.6、03.4 5.4–5.7/附录 B 仍保留现有第一轮实现，下一轮按冻结契约补充。04 技术协作记录候选身份与待决事项，05 测试与验收记录实际结果；01 以任务编号 B2-01/02/03 跟进。未核准的接口或状态仅可记为建议/待实施，不能记为通过。
