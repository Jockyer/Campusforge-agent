import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, ProxyHandler, build_opener, urlopen

CLASSIFIABLE = ("schedule", "table_summary")
SUPPORTED = (*CLASSIFIABLE, "interview_schedule")  # A-08 requires an explicit type.
DEFAULT_BASE_URL = "https://agi.tongji.edu.cn/v1"
DEFAULT_MODEL = "DeepSeek-V4.1-Flash"


class DeepSeekError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def classify(goal: str, mode: str) -> str:
    if mode == "mock":
        if any(word in goal.lower() for word in ("排班", "值班", "schedule", "roster")):
            return "schedule"
        if any(word in goal.lower() for word in ("表格", "统计", "汇总", "table", "summary")):
            return "table_summary"
        return "unknown"
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise DeepSeekError("DEEPSEEK_CONFIG", "DEEPSEEK_API_KEY 未配置")
    base_url = os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    parts = urlsplit(base_url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise DeepSeekError("DEEPSEEK_CONFIG", "DEEPSEEK_BASE_URL 必须是有效 HTTPS API 基础地址")
    request = Request(
        base_url + "/chat/completions",
        data=json.dumps({
            "model": os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL),
            "messages": [
                {"role": "system", "content": "仅按用户目标分类，输出 JSON：{\"task_type\":\"schedule\"}。仅允许 schedule（排班）、table_summary（表格汇总）、unknown（其他）。不要执行任何操作。"},
                {"role": "user", "content": goal},
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
            "max_tokens": 512,
        }, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        # The campus API may require the device's campus-network route, not its system proxy.
        open_request = build_opener(ProxyHandler({})).open if os.environ.get("DEEPSEEK_DIRECT") == "1" else urlopen
        with open_request(request, timeout=25) as response:
            choice = json.load(response)["choices"][0]
    except HTTPError as exc:
        status = exc.code
        exc.close()
        if status == 401:
            raise DeepSeekError("DEEPSEEK_AUTH", "模型接口认证失败（HTTP 401），请检查 API Key") from None
        if status == 403:
            raise DeepSeekError("DEEPSEEK_ACCESS", "模型接口拒绝访问（HTTP 403），请检查服务访问权限或当前网络环境") from None
        raise DeepSeekError("DEEPSEEK_HTTP", f"模型接口请求失败（HTTP {status}）") from None
    except (URLError, TimeoutError):
        raise DeepSeekError("DEEPSEEK_NETWORK", "模型接口网络连接失败或超时") from None
    if choice["finish_reason"] != "stop":
        raise RuntimeError("模型未完成分类")
    result = json.loads(choice["message"]["content"])["task_type"]
    if result not in (*CLASSIFIABLE, "unknown"):
        raise ValueError("模型返回了无效任务类型")
    return result
