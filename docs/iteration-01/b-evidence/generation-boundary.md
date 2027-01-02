# B2-02 / B2-05 / B2-06 / B2-07 / B2-08 · 候选生成边界与待联调证据

2027-01-02。基线 main `4ccf850`，A #6 与 B #7 已合入。
原 `deepseek.classify` 和 `http_smoke.py --live` 仅是旧业务分类；
`Registry.check` 返回 generate 表示无已批准的匹配规则，不等于调用生成模型。
本分支仅增加 B 模块和测试，不修改 A 主控、C 页面或审批表。

## 入口及数据最小化

- `b_rule_generation.generate_candidate(confirmed_intent, provider, mode=...)`。
  A 先从已认证、获授权的业务上下文查询 registry；仅在 `action=generate`
  且用户确认规则语义时使用。仅向 provider 发送预定义算子和虚构正反例、
  scope 和 minimum_gap；无真实名单、任务号、快照、盲测内容或完整预编 G01。
- 候选严格 JSON（拒绝重复键、非法常量、超限响应），含 tree、scope、
  description、example_parameters。先检查结构、参数域及类型，再跑独立公共
  validator。失败仅回馈公开失败类别/合成 case，最多两次修正；失败不返回候选。
  返回原始有界候选、SHA256、归一化结果、验证报告、实际调用次数、耗时及
  可取 token 数（缺失为 null）。原始模型文字是数据，不是已批准的操作。
- `DeepSeekRuleProvider.from_env()` 支持已有 DEEPSEEK_API_KEY / BASE_URL /
  MODEL / DIRECT 配置，独立生成请求，HTTPS、禁止重定向、25 秒、响应上限与
  无敏感错误正文。只有明确授权的调用者才运行；未获得授权或密钥时不得尝试。
  已有分类接口的成功不代表生成成功。
- `backend/b_rule_generation_trial.py`：先单次可用性试验，再五次冷启动，
  每次不共享前轮对话；授权/额度错误立即停止。只使用虚构字段，不自动登记，
  审批或覆盖现有规则。原始证据输出到调用者指定的**新私有本地文件**，不要把
  未审查原始回复或密钥上传仓库。

真实接口试验命令（**须先有获授权的合规模型及额度；本次未运行**）：

```sh
cd backend
# 已由持有人安全配置环境变量，不把 Key 放进命令、聊天、提交或日志。
python b_rule_generation_trial.py --live --count 1 --scope all_adjacent --minutes 10 --out /tmp/campusforge-live-availability.json
# 仅单次真生成成功并得到授权后，再执行五组：
python b_rule_generation_trial.py --live --count 5 --scope all_adjacent --minutes 10 --out /tmp/campusforge-live-cold5.json
```

## A/C 交接

B `validated` 不等于已批准。A 在服务端用受授权 task_id、验证通过的
candidate.tree / scope 和团队版本管理调用现有 `Registry.propose`；
A 会独立重新验证、绑定快照与实现指纹、生成 pending，只有管理员决定后方可复用。
不能把浏览器提供的 tree / approved 当可信。仍需 A/C 接入真实工作台入口，
C 用独立留出样本、真实会话和版本化导出正式验收。G02 必须与 G01 分开识别。
实验台的五次冷启动不自动注册五个版本。

## 独立实测（全部合成/mock，未调用真实模型）

在合入后的 main + 本分支新增四个 Python 文件上，Linux/Python 3.12.16、
FastAPI 0.141.1、httpx 0.28.1、独立临时 SQLite、B/mock、DEMO_TOOL=0：

- `python -m unittest discover -s tests -v`：79/79，13.248s（原 68 + 新 11）。
  真实 A Registry：合成候选验证→登记 pending→不能提前复用→模拟管理员批准
  →三份合成新快照上同版本复用，无额外模型调用。错误 ID 排序经公共反例
  拒绝后模拟修正成功；连续三次错误失败并不返回候选；参数域、恶意操作、
  重复键、超限响应、授权失败停止、独立五次模拟冷启动、缺失 tokens 均覆盖。
- `python round1_http.py --web`：52 HTTP 记录及 Node v24.24.0 代理通过。
  不是 C 的实际登录、Excel 或盲测；模拟 transport 不接触网络或真实 Key。
- 原始回归： [unit test log](generation-boundary-tests.txt)；
  [HTTP log](generation-boundary-http.txt)。

B2-05/06 已具备可联调生成/修正入口和证据协议，不声称已有真实产物。
B2-02、真实 B2-07/08、C 留出及授权联调仍未验收；待确认团队模型/额度后
再按 1+5 次试验与 A 的正式审批流程执行。模拟报告与真实报告不得混用。
