import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from campusforge.deepseek import DeepSeekError, classify


class DeepSeekAdapterTests(unittest.TestCase):
    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only", "DEEPSEEK_BASE_URL": "https://agi.tongji.edu.cn/v1", "DEEPSEEK_MODEL": "DeepSeek-V4.1-Flash", "DEEPSEEK_DIRECT": "0"})
    @patch("campusforge.deepseek.urlopen")
    def test_valid_json_response(self, open_url):
        open_url.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"task_type":"schedule"}'}}]}).encode())
        self.assertEqual(classify("帮我安排值班", "deepseek"), "schedule")
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://agi.tongji.edu.cn/v1/chat/completions")
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], "DeepSeek-V4.1-Flash")
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["messages"][1]["content"], "帮我安排值班")

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only", "DEEPSEEK_DIRECT": "0"})
    @patch("campusforge.deepseek.urlopen")
    def test_unknown_model_type_is_not_executed(self, open_url):
        open_url.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"task_type":"other"}'}}]}).encode())
        with self.assertRaises(ValueError):
            classify("其他任务", "deepseek")

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only", "DEEPSEEK_DIRECT": "0"})
    @patch("campusforge.deepseek.urlopen")
    def test_auth_error_is_sanitized(self, open_url):
        for status, code in [(401, "DEEPSEEK_AUTH"), (403, "DEEPSEEK_ACCESS")]:
            with self.subTest(status=status):
                open_url.side_effect = HTTPError("https://agi.tongji.edu.cn/v1/chat/completions", status, "Denied", {}, io.BytesIO(b"test-only"))
                with self.assertRaises(DeepSeekError) as ctx:
                    classify("排班", "deepseek")
                self.assertEqual(ctx.exception.code, code)
                self.assertNotIn("test-only", str(ctx.exception))

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only", "DEEPSEEK_DIRECT": "1"})
    @patch("campusforge.deepseek.build_opener")
    def test_direct_uses_process_local_opener(self, build):
        build.return_value.open.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"task_type":"schedule"}'}}]}).encode())
        self.assertEqual(classify("排班", "deepseek"), "schedule")
        build.assert_called_once()
        self.assertEqual(build.call_args.args[0].proxies, {})
        build.return_value.open.assert_called_once()
