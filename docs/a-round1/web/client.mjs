// 浏览器默认走 Vite 的同源代理。组件在用户确认后单独调用 decide。
export function campus(base = "/api") {
  async function call(path, body) {
    const response = await fetch(base + path, body === undefined ? {} : {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body)
    })
    const data = await response.json().catch(() => null)
    if (!response.ok || !data) {
      throw Object.assign(new Error("HTTP " + response.status), {
        status: response.status, detail: data?.detail
      })
    }
    return data
  }
  const task = id => "/tasks/" + encodeURIComponent(id)
  return {
    health: () => call("/health"),
    submit: request => call("/tasks", request),
    getTask: id => call(task(id)),
    decide: (id, approved) => call(task(id) + "/approval", {approved}),
    tools: () => call("/tools")
  }
}
