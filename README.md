# CampusForge：缺工具就自己造的校园 Agent

> 校园社团排班、表格统计这类长尾任务，固定工具的 Agent 一旦碰上没见过的需求就卡住，只能等开发者回去补代码。
> CampusForge 在工具库里找不到可用工具时，**自己生成专用 Python 工具**，测试、审核、注册入库；下次遇到同类任务直接复用，而不是每次重新问模型。

软件工程课程设计 · 同济大学 · 三人串行开发（A → B → C）

**第一轮已接入 B 的固定工具审批与复用。** [A 版接口规约、启动步骤与验收记录](docs/a-round1/README.md) · [B 的验收说明](docs/B-round1-acceptance-and-specs.md)。下文中的 A 阶段演示与动态生成规划分别属于历史版本和后续目标。

---

## 核心机制

不是「让模型写段代码跑一下」，而是把一次性回答变成**可验证、可追踪、可复用的工具资产**。

```text
用户任务
  ↓
① 任务理解   DeepSeek 抽取目标、数据字段、约束与输出要求；缺信息就反问
  ↓
② 工具检索   按任务类型 + 输入输出契约 + 适用条件查已批准版本
  ├─ 命中 ────────────────→ ⑤ 执行与复用
  ↓ 未命中
③ 工具扩展   生成 ToolSpec，由受限 Codex 接口产出候选 Python 工具
  ↓
④ 验证与注册  规格校验 + 隔离运行 + 测试 + 人工批准 → 注册 v1
  ↓
⑤ 执行与复用  隔离环境运行，核对输出约束，记录版本、状态、耗时与匹配依据
```

四个设计取舍：

| 取舍 | 选择 | 原因 |
| --- | --- | --- |
| 主控 | 单 Agent + 有限状态机 | 首版引入多 Agent 协调只会增加不确定性 |
| 生成代码 | 不审核不执行 | 未通过验证与人工批准的代码只存在于候选区 |
| 复用判据 | 契约匹配，不是语义相似 | 「像」不够，输入输出结构对得上才允许复用 |
| 指标 | 全部实测，不预填 | 复用成功率、耗时、Token 成本以运行记录为准 |

## 典型场景

| 场景 | 预期输出 | 优先级 |
| --- | --- | --- |
| 社团活动排班 | 按成员可用时段、岗位需求、每人上限生成排班；无解时返回冲突说明 | 主场景，必做 |
| 校园表格处理 | 对用户提供的表格分组、统计与格式转换 | 第二场景，必做 |
| 绩点学分计算 | 按用户明确给出的规则计算；规则缺失则询问 | 扩展 |

首版只处理上传或手动输入的结构化数据，不接教务、支付、账号登录，也不操作任意网页与系统。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 前端 | React + TypeScript（C 阶段） |
| 后端 | FastAPI + Python 3.12 |
| 主控 | DeepSeek API + 自定义状态机 |
| 代码生成 | Codex SDK 或独立 CLI 服务（B 阶段接入） |
| 存储 | SQLite（任务记录，后续扩工具库与版本） |
| 轨迹 | 首版轮询 `GET /tasks/{id}`，稳定后再上 SSE |

## 快速开始（A 阶段，离线可跑）

本地核心无第三方依赖，克隆后进 `backend/`：

```powershell
python -m unittest discover -s tests -v   # 11 个用例，含命中/未命中/无解/非法输入
python demo.py                            # 同一请求跑 HIT 与 MISS 两条分支，输出完整 JSON
```

起 HTTP 服务需要虚拟环境：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe http_smoke.py                                        # 先跑一次真实回环测试
.\.venv\Scripts\python.exe -m uvicorn campusforge.api:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/docs> 试接口。默认 `CAMPUSFORGE_MODE=mock`、`CAMPUSFORGE_DEMO_TOOL=1`；把后者设为 `0` 重启，即可演示「没有可用工具」时输出 ToolSpec 的分支。

接真实模型需自备同济 AGI 的 Key，**只放环境变量，不进仓库**：

```powershell
$env:CAMPUSFORGE_MODE='deepseek'
$env:DEEPSEEK_API_KEY='<your-key>'
.\.venv\Scripts\python.exe http_smoke.py --live
```

## 接口契约（v0.1，已冻结）

| 接口 | 说明 |
| --- | --- |
| `GET /health` | 服务状态、当前模式与阶段 |
| `POST /tasks` | 提交 TaskRequest，返回 201 + ToolResult |
| `GET /tasks/{task_id}` | 查询结果与轨迹；不存在返回 404 |
| `GET /tools` | 已批准工具清单 |
| `POST /tasks/{task_id}/approval` | 审批待注册工具；A 阶段固定返回 409 |

三个核心对象：`TaskRequest`（任务与约束）、`ToolSpec`（工具契约：schema、适用条件、测试用例、权限声明）、`ToolResult`（状态、输出、工具版本、trace、耗时）。

状态流转：`received → interpreting → searching → executing → succeeded / infeasible`，未命中走 `searching → awaiting_tool`，另有 `invalid_input`、`needs_clarification`、`failed`。

契约变更只能由相邻两个阶段共同确认，下游不私改协议。字段细节见 [`backend/README.md`](backend/README.md)。

## 仓库结构

```text
campusforge/
├─ backend/                     A 阶段后端（FastAPI + 状态机）
│  ├─ campusforge/core.py       主控：理解、检索、执行、状态机
│  ├─ campusforge/api.py        HTTP 接口
│  ├─ campusforge/deepseek.py   模型适配（可关）
│  ├─ tests/                    单元测试
│  └─ examples/                 三份虚构任务数据
├─ docs/                        选题细化方案与三人分工
├─ README_交接导读.md           A → B 的交接说明
└─ A阶段验收记录.txt            真实联调与解压复验结果
```

## 进度与分工

| 阶段 | 主责 | 内容 | 状态 |
| --- | --- | --- | --- |
| A（1—5 天） | 成员 A | 需求与协议、主控状态机、模拟工具闭环、HTTP 接口 | ✅ v0.1 |
| B（6—11 天） | 成员 B | Codex 生成、规格校验、隔离运行、审批注册、真实复用 | 待开始 |
| C（12—16 天） | 成员 C | 前端界面、端到端演示、对照评测、报告与打包 | 待开始 |
| 收尾（17—18 天） | 全员 | 修阻断缺陷、彩排、提交 | — |

交接规则：上一位演示 10—15 分钟，下一位在本机按说明跑通，确认后打阶段标签（`v0.1` / `v0.2` / `v1.0`）。接口出错由原责任人修，下游不私改。

## 安全边界

- 只接受**无系统操作的纯数据计算**，不开放网络与任意文件访问。
- 生成代码需通过规格校验、隔离运行、测试与人工批准才可注册执行。
- 资源限制、超时、审批拒绝、版本禁用都是必备项；隔离环境未验证前不运行动态生成代码。
- API 或额度不可用时降级到模拟数据与已审核固定工具，并在界面明确标注，不把模拟生成冒充真实调用。

## 评测计划

以 **12 个独立实例**（正常 / 边界 / 异常）对照三组方案：普通 DeepSeek 对话、固定工具 Agent、CampusForge。

指标定义：复用成功率 = 成功复用次数 ÷ 符合复用条件的任务次数；任务达标依据是独立校验约束或与预期输出一致。

> 上表与指标为计划目标，截至 A 阶段尚未实测；现有实测数据只有 A 阶段的三次真实模型调用与 11 项单元测试。

## 文档

- [`docs/`](docs) — 选题细化方案与三人串行分工（原始 docx）
- [`README_交接导读.md`](README_交接导读.md) — A 阶段交接包导读
- [`A阶段验收记录.txt`](A阶段验收记录.txt) — 2026-12-07 真实联调与 2026-12-09 复验记录
- [`backend/README.md`](backend/README.md) — 运行方式、字段定义、B 接力边界
