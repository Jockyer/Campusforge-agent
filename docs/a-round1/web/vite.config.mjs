// 已有 React 工程只合并 server，保留原有 plugins。
export const server = {
  host: "127.0.0.1",
  port: 5173,
  strictPort: true,
  proxy: {
    "^/api(?:/|$)": {
      target: "http://127.0.0.1:8000",
      changeOrigin: true,
      rewrite: path => path.replace(/^\/api(?=\/|$)/, "")
    }
  }
}
export default { server }
