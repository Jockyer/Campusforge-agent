# A2-01　面试契约 interview.snapshot.v1 · I2 v0.5

沿用 [A-08 样例目录](https://github.com/Jockyer/Campusforge-agent/tree/76757f802292545dae7677d7d0a4a20e67bb0e99/docs/a-round1/interview)。下面的上限与 B 分支的校验器对齐，待三人确认后在飞书 04 §4.3 登记。服务端按原始字符串校验，Excel 导入层去除分隔符两侧空格并保留前导零。不能把显示姓名、活动、账号或表单备注追加到排班请求中。

| 字段 | A 侧基线 |
| --- | --- |
| goal、task_type | 目标去掉首尾空白后 1–500 字符。显式类型 interview_schedule。另两个顶层字段为 data、constraints。 |
| data.candidates | 1–24 个对象，每项为 id、department、available_slots。每人仅一个部门。 |
| data.interviewers | 1–12 个对象，每项为 id、departments、available_slots。部门列表 1–12 项，不重复。 |
| data.slots | 1–24 个对象，每项为 id、room_id、start、end。同日 HH:mm，起点早于终点，左闭右开，同房间不可重叠。 |
| 标识与引用 | 1–80 字符，无首尾空白。各集合 ID 唯一。候选人与面试官 ID 分开。available_slots 含 1–24 个不重复的有效时段 ID。 |
| constraints.panel_size | 每场 1–3 名面试官，必须为整数，不接受布尔值。 |
| constraints.max_interviews_per_interviewer | 每名面试官 1–24 场，必须为整数，不接受布尔值。 |
| output.assignments | 每条含 candidate_id、slot_id、room_id、interviewer_ids。每名候选人恰好一次，每个时段最多一场。全部面试官须具备资格、在该时段可用、不跨房重叠且不超上限。 |

固定求解器版本为 interview.fixed.v1。B 分支默认最多 200000 步、2.0 秒，均由可信调用方设置。保存求解器版本、输入摘要、实际步数、耗时和预算。正式上限及重试策略待确认。

### 样例与错误判定

| 检查 | 输入差异及预期 |
| --- | --- |
| I01 | 成功时 c1→s1、c2→s2，均为 R1、i1。对照 I01.output.json。 |
| I02 | c2 引用了不存在的 s9，应为 invalid_input / INVALID_INPUT。返回字段路径 data.candidates[1].available_slots[0] 和错误值 s9，路径格式待 C 确认。 |
| I03 | i1 最多一场，容量不足。infeasible / NO_FEASIBLE_INTERVIEW。 |
| I04 | 两个房间同时需要同一面试官。输入合法但无解。若同房间时段定义重叠，应先报输入错误。 |
| I05 | c1→s2、c2→s1。对照 I05.output.json。新任务编号，原 I01 快照不变，重启后可回查。 |
| 预算耗尽 | failed / INTERVIEW_BUDGET_EXHAUSTED，不能断言无解。执行或结果校验异常为 failed / INTERVIEW_EXECUTION_ERROR。均不返回部分排班。 |
| 类型回归 | 真正未知的类型才要求澄清。将值班数据错标为面试应报输入错误。合法 I01 须进入面试分派。求解器未接入时明确提示不可用。 |

### 提请三人确认

1. B 确认规模、预算、诊断字段、可重试条件及结果摘要，给出求解器和规则解释器两个独立接口。
2. C 确认登录人、活动归属、姓名映射、任务引用和导出权限。账号库保存业务映射，任务库保存不可变输入、完整结果和实现版本。工作台联调保留 /api 前缀，独立后端探测才去掉前缀。
3. A 汇总最终路径、版本与错误位置。飞书 04 §5 建议在 /api/events/{id}/interviews 提交，通过其下的 /{task} 回查，在 /api/events/{id}/checks 发起检查，管理员通过 /api/rules/{id}/decision 审核。四条均为草案。原五条技术接口保留，禁止放宽工作台 /api/tasks 的管理员限制。


## 接口边界

POST /tasks 提交 JSON 对象。成功建档均为 201，按 status 判断业务结果，GET /tasks/{task_id} 回查。非对象 422，未知编号 404。非法字段返回首个 error.path，数组从 0 起算。非法输入先修改，确定无解先调整资源。超预算或执行异常可在排查后新建任务，求解器不可用时返回 INTERVIEW_SOLVER_UNAVAILABLE，接入后重新提交。只有 succeeded 有正式输出。不得以旧结果填补失败。

精确字段集合见上表，所有对象拒绝额外键。候选人与面试官 ID 不能相交，允许不同房间同时排不同人。组数、可用性或资格不足属于无解。展示姓名和导入行号留在工作台。求解步数按 B 计数，耗时以 ms 记录，预算以秒及步数分别设置。此次冻结用于开发回归，B、C 的签收需另行记录。
