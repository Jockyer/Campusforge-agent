// 由 round1_http.py --web 启动。只操作临时库，不启动或模拟 React 页面。
import { strict as assert } from "node:assert"
import { readFile } from "node:fs/promises"
import http from "node:http"
import { once } from "node:events"
import { campus } from "./client.mjs"
import { server } from "./vite.config.mjs"

const target = process.argv[2]
assert.match(target, /^http:\/\/127\.0\.0\.1:\d+$/)
const [prefix, rule] = Object.entries(server.proxy)[0]
assert.equal(rule.target, "http://127.0.0.1:8000")
const proxy = http.createServer((req, res) => {
  if (!new RegExp(prefix).test(req.url)) return res.writeHead(404).end()
  const upstream = http.request(target + rule.rewrite(req.url), {
    method: req.method, headers: {"content-type": "application/json"}
  }, result => {
    res.writeHead(result.statusCode, {"content-type":"application/json"})
    result.pipe(res)
  })
  upstream.on("error", () => res.writeHead(502).end())
  req.pipe(upstream)
})
proxy.listen(0, server.host)
await once(proxy, "listening")
try {
  const api = campus("http://" + server.host + ":" + proxy.address().port + "/api")
  const data = JSON.parse(await readFile(new URL("../../../backend/examples/schedule.json", import.meta.url), "utf8"))
  data.task_type = "schedule"
  assert.equal((await api.health()).stage, "B")
  const pending = await api.submit(data)
  assert.equal(pending.status, "awaiting_tool")
  const approved = await api.decide(pending.task_id, true)
  assert.equal(approved.status, "succeeded")
  assert.deepEqual(await api.getTask(pending.task_id), approved)
  assert.equal((await api.tools()).tools[0].implementation, "vetted_fixed")
  data.data.members[0].roles = ["support"]
  const second = await api.submit(data)
  assert.equal(second.status, "succeeded")
  assert.notEqual(second.task_id, pending.task_id)
  assert.equal(second.output.assignments.find(a => a.slot_id === "s1").member_id, "m2")
  await assert.rejects(api.getTask("unknown"), {status:404, detail:"TASK_NOT_FOUND"})
  console.log("PASS", process.version, "fetch + local Node proxy, shared rewrite, five routes, changed input, 404")
} finally {
  proxy.close()
  proxy.closeAllConnections()
}
