# 给 C 的联调样例

把 vite.config.mjs 中的 server 合入已有 Vite 配置，保留原有 React 插件。将 client.mjs 放在源码目录。组件使用 campus() 访问浏览器当前站点的 /api，服务地址由 Vite 代理配置控制。如果源工程开启严格 TypeScript 检查，可将这份 JavaScript 请求样例按本项目类型声明接入。

1. 在页面检查 GET /api/health，必须是 stage B。空库的 GET /api/tools 返回空数组。
2. 用 ../evidence/T01.json 提交，保留 task_id 和当时的名单。仅在最外层 status 等于 awaiting_tool 时展示规格、版本、权限和两个审批按钮。
3. 人工决定后调用 decide(id, true) 或 decide(id, false)。刷新时用 getTask(id)，不要重发创建请求。手动检查同向决定和反向冲突。
4. 同意后提交 T02.json。应看到前两个岗位对调，工具版本不变，轨迹出现复用。不要根据历史 awaiting_tool 事件重新弹出审批。
5. 分别提交无解样例 T03、非法输入 T04/T05，页面应有不同错误提示。对非 2xx 读取 error.detail 或显示网络提示。
6. 断开后端，再开工作台，修改并保存草稿，恢复后端后确认草稿仍在并可手动提交（T09）。刷新后凭原 ID 回查，未知记录显示不可用（T10）。

probe.mjs 只由后端 round1_http.py --web 在隔离测试时启动，使用自动化决定和临时端口，不接入真实页面。T09、T10 的页面部分需在实际 React 应用中勾验。
