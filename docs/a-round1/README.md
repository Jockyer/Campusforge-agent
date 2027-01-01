# 成员 A 第一轮交付 · 后端主控与数据管理

基于已合入主线的 [B 版 PR #2](https://github.com/Jockyer/Campusforge-agent/pull/2)。保持五个接口和现有 SQLite 表不变。以下路径以本仓库为准。

## 运行和验收

在仓库根目录用 PowerShell 和 Python 3.12 运行。先使用独立测试库。

~~~powershell
Set-Location backend
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-test.txt
$env:PYTHONUTF8 = "1"
$env:CAMPUSFORGE_STAGE = "B"
$env:CAMPUSFORGE_MODE = "mock"
$env:CAMPUSFORGE_DEMO_TOOL = "0"
$env:CAMPUSFORGE_DB = "data/tests-only.sqlite3"
& $py -m unittest discover -s tests -v
& $py round1_http.py --web
~~~

带 `--web` 时需要 Node.js，实测版本 24.18.0。仅运行后端可省略该参数。加 `--evidence <新目录>` 保存新的 HTTP 记录。脚本会创建临时数据库并启动独立服务。旧 `http_smoke.py` 只适合 A 阶段。

继续在同一终端启动演示服务。首次审批请用新的数据库文件名，重启复用时保留同一文件。

~~~powershell
$env:CAMPUSFORGE_DB = "data/round1.sqlite3"
& $py -m uvicorn campusforge.api:app --host 127.0.0.1 --port 8000 --no-proxy-headers
~~~

访问 http://127.0.0.1:8000/docs ，确认 `GET /health` 返回 B 和 mock。先提交 [T01](evidence/T01.json)，查看工具权限并批准，再提交 [T02](evidence/T02.json)。前两岗应换人，第二次提交使用新任务 ID 并复用已批准版本。旧配置示例的 DEMO_TOOL=1 会跳过首次排班审批。

## 飞书归档与分工

四份 Word 是供 C 统稿的 A 章节。请按[正式规约复核稿](03-正式规约复核稿.md)补入原文，沿用现有章节、图号和修订记录。分工依据见[仓库工作阶段](../工作阶段.md)。下表区分协作材料与正式交付。

| 工作 | 材料 |
| --- | --- |
| AD-01 | [需求规约](chapters/03.1_需求规约_A.docx) |
| AD-02、AD-03 | [需求分析规约](chapters/03.2_需求分析规约_A.docx) |
| AD-04、AD-05 | [概要设计规约](chapters/03.3_概要设计规约_A.docx) |
| AD-06 | [详细设计规约](chapters/03.4_详细设计规约_A.docx) |
| 03 正式规约 · A-05、A-07 | [状态、领域和架构图及源文件](figures/) |
| 04 技术协作 · A-02、A-03、A-04、A-10 | [接口与联调手册第 1–5 页](chapters/04_接口联调手册及验收附录.docx) · [前端示例](web/) |
| 04 技术协作 · A-08 | [第二轮面试契约草案](chapters/04_招新面试契约草案.docx) · [预期输入输出](interview/) |
| 05 测试与验收 · A-01、A-06、A-09 | [A 复验记录与逐项判定](evidence/README.md) · 联调手册第 6 页 |
| 06 最终交付 | 由 C 汇总评审后的四份规约和可运行软件。首轮草案不作为最终交付。 |

原 28 项测试和新增 4 项规模边界测试已全部通过。另记录 38 条 HTTP 交互，包含预期的错误响应。前端验证使用 Node 请求样例和本机代理。真实页面的 T09 离线草稿、T10 刷新展示待 C 联验。面试契约和活动版本扩展属于第二轮设计。
