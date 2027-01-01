# 复验记录

- 2026-12-31 UTC+8，Windows 11 x64，Python 3.12.10，SQLite 3.49.1。B 模式、mock、预置模拟工具关闭。项目来自 PR #2 的 c1361c3379e57caa9cf122696cb080834fa81668。
- 首次仅安装 requirements.txt 后的首次运行。2 项导入错误、2 项子进程断言失败均涉及 TestClient 客户端缺失。
- units.txt 为补齐 httpx 0.28.1 之后的原版测试重跑。FastAPI 0.165.1，Uvicorn 0.55.0，Starlette 1.11.2。原 28 项通过；Starlette 保留弃用警告。测试输出中的本机绝对路径已替换为相对标识。
- http.txt 为 round1_http.py --web 的本机执行记录。http.json 为 Python 发出的 38 条 HTTP 交互（包含健康检查和预期错误，不能当作 38 个独立用例）。Node fetch 经本机测试代理的额外往返只在日志中单独汇总，未计入 38 条。
- 用例标签对应飞书附录 A。T01、T02 为正例。T03-short 和 T03-conflict 是合法无解。T04、T05-role、T05-limit 分别验证重复、缺字段和超限。T06 使用新库提交 T01 后拒绝。T07、T08、T10 按同一 ID 回查，T08 同库换进程。T09 与 T10 页面刷新由 C 在真实页面验证。
- HTTP 记录按 case、db、pid、method、path、request、http、response 组织。GET 的 request 为 null。PID、端口、任务 ID 与计时随运行改变。用于断言时请比较状态、轨迹与业务数据。所有样例使用虚构标识。
- 重跑命令及前置环境见 ../README.md。新库复验请用新目录，不覆盖这批证据。
