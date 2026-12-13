# CampusForge A 阶段交接包（v0.1）

交付日期：2026-12-09

本包对应三人串行分工中的 A 阶段。A 阶段主控 Agent、任务/工具协议、检索路由、内置模拟排班、未命中规格输出、SQLite 任务记录和 FastAPI 接口均已完成。2026-12-07 已完成同济 AGI 真实模型联调。

## B 收到后如何开始
1. 解压后进入 backend 目录。
2. 阅读 backend/README.md（运行、接口字段、状态及 B 的交接边界）。
3. 使用 Python 3.12（A 的实测环境）；运行下面命令验证离线流程：

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   .\.venv\Scripts\python.exe http_smoke.py
   ```

4. 使用 backend/examples 中的三份虚构数据进行验收。若需启动本地后端，按 README 的命令操作。
5. 若需在线模型联调，使用 B 自己获准使用的校园 API Key，并按 backend/README.md 的在线测试方法运行。禁止将密钥写入源码、提交仓库或直接发给其他成员。

## 目录内容
- backend/：A 阶段源码、安装依赖、配置模板、示例、测试与接口说明。
- docs/：原始项目细化方案及三人分工。
- A阶段验收记录.txt：12 月 7 日真实联调结果及本次解压复验结果。

## 交接边界
工具未命中时系统会返回 awaiting_tool，以及已校验的 task_input 和 ToolSpec；这并不意味着工具已生成、测试或注册。现有本地排班工具标注为 mock。A 仅支持约定的两类任务，不接受任意系统操作。B 和 C 的工作不属于本包。接口和字段变更由相邻阶段成员共同确认。

本包不包含个人 API Key、虚拟环境、缓存、本地数据库或真实学生数据。
