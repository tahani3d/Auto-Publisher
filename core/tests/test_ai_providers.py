import base64
import json
import unittest

from autopublisher_core.ai import GeminiProvider, OllamaProvider
from autopublisher_core.ai.errors import (AuthError, ConfigError, ContentRejected, NetworkError,
                                          QuotaExceeded, TemporaryError)

from fakes import FakeServer, closed_port_url, gem_ok

KEY = "SECRET-KEY-123"
GEN = "/v1beta/models/gemini-test:generateContent"


def quota_body(retry=None, daily=False):
    details = []
    if retry is not None:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{retry}s"})
    if daily:
        details.append({"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]})
    return {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota", "details": details}}


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.srv = FakeServer()
        self.p = GeminiProvider(lambda: KEY, "gemini-test", base_url=self.srv.url + "/v1beta", timeout=5)

    def tearDown(self):
        self.srv.close()

    def test_request_format_and_key_only_in_header(self):
        self.srv.add("POST", GEN, 200, gem_ok('{"captions":[]}'))
        out = self.p.generate("PROMPT", [b"\xff\xd8abc"], system="SYS")
        self.assertEqual(out.text, '{"captions":[]}')
        self.assertEqual(out.model, "gemini-test")
        r = self.srv.requests[0]
        self.assertEqual(r.headers["x-goog-api-key"], KEY)
        self.assertNotIn(KEY, r.path)
        parts = r.body["contents"][0]["parts"]
        self.assertEqual(parts[0]["inline_data"]["mime_type"], "image/jpeg")
        self.assertEqual(base64.b64decode(parts[0]["inline_data"]["data"]), b"\xff\xd8abc")
        self.assertEqual(parts[-1]["text"], "PROMPT")
        self.assertEqual(r.body["systemInstruction"]["parts"][0]["text"], "SYS")
        self.assertEqual(r.body["generationConfig"]["responseMimeType"], "application/json")

    def test_thought_parts_are_skipped(self):
        self.srv.add("POST", GEN, 200, {"candidates": [{"content": {"parts": [
            {"text": "thinking...", "thought": True}, {"text": "answer"}]}}]})
        self.assertEqual(self.p.generate("p", []).text, "answer")

    def test_quota_per_minute(self):
        self.srv.add("POST", GEN, 429, quota_body(retry=30))
        with self.assertRaises(QuotaExceeded) as cm:
            self.p.generate("p", [])
        self.assertEqual(cm.exception.retry_after, 30)
        self.assertFalse(cm.exception.daily)

    def test_quota_per_day(self):
        self.srv.add("POST", GEN, 429, quota_body(retry=12, daily=True))
        with self.assertRaises(QuotaExceeded) as cm:
            self.p.generate("p", [])
        self.assertTrue(cm.exception.daily)

    def test_auth_errors(self):
        self.srv.add("POST", GEN, 403, {"error": {"message": "denied"}})
        with self.assertRaises(AuthError):
            self.p.generate("p", [])
        self.srv.routes.clear()
        self.srv.add("POST", GEN, 400, {"error": {"message": "API key not valid. Please pass a valid API key."}})
        with self.assertRaises(AuthError):
            self.p.generate("p", [])

    def test_model_not_found_overload_and_bad_request(self):
        for status, exc in [(404, ConfigError), (503, TemporaryError), (400, ContentRejected)]:
            self.srv.routes.clear()
            self.srv.add("POST", GEN, status, {"error": {"message": "x"}})
            with self.assertRaises(exc):
                self.p.generate("p", [])

    def test_safety_block_is_content_rejection(self):
        self.srv.add("POST", GEN, 200, {"promptFeedback": {"blockReason": "SAFETY"}})
        with self.assertRaises(ContentRejected):
            self.p.generate("p", [])
        self.srv.routes.clear()
        self.srv.add("POST", GEN, 200, {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]})
        with self.assertRaises(ContentRejected):
            self.p.generate("p", [])

    def test_no_key(self):
        p = GeminiProvider(lambda: None, "gemini-test", base_url=self.srv.url + "/v1beta")
        self.assertFalse(p.is_available().ok)
        with self.assertRaises(AuthError):
            p.generate("p", [])
        self.assertEqual(self.srv.requests, [])

    def test_network_error_and_no_key_leak(self):
        p = GeminiProvider(lambda: KEY, "m", base_url=closed_port_url() + "/v1beta", timeout=3)
        with self.assertRaises(NetworkError) as cm:
            p.generate("p", [])
        self.assertNotIn(KEY, cm.exception.technical + cm.exception.user_message)

    def test_unsupported_location_is_config_error_not_content_error(self):
        self.srv.add("POST", GEN, 400, {"error": {"status": "FAILED_PRECONDITION",
                                                  "message": "User location is not supported for the API use."}})
        with self.assertRaises(ConfigError):
            self.p.generate("p", [])

    def test_verify_uses_models_get(self):
        self.srv.add("GET", "/v1beta/models/gemini-test", 200, {"name": "models/gemini-test"})
        self.assertTrue(self.p.verify().ok)
        self.assertEqual(self.srv.count(GEN), 0)
        self.srv.routes.clear()
        self.srv.add("GET", "/v1beta/models/gemini-test", 403, {"error": {"message": "no"}})
        self.assertFalse(self.p.verify().ok)

    def test_quota_day_boundary_is_in_the_future_and_within_a_day(self):
        now = 1_700_000_000.0
        nxt = self.p.next_day_start(now)
        self.assertGreater(nxt, now)
        self.assertLessEqual(nxt - now, 86400 + 3600)
        self.assertLessEqual(self.p.day_start(now), now)


class OllamaTests(unittest.TestCase):
    def setUp(self):
        self.srv = FakeServer()
        self.p = OllamaProvider("gemma3:4b", self.srv.url, timeout=5)

    def tearDown(self):
        self.srv.close()

    def test_available_when_model_installed(self):
        self.srv.add("GET", "/api/tags", 200, {"models": [{"name": "gemma3:4b"}]})
        self.assertTrue(self.p.is_available().ok)

    def test_unavailable_when_model_missing(self):
        self.srv.add("GET", "/api/tags", 200, {"models": [{"name": "llama3:8b"}]})
        a = self.p.is_available()
        self.assertFalse(a.ok)
        self.assertIn("ollama pull gemma3:4b", a.reason)

    def test_unavailable_when_server_down(self):
        p = OllamaProvider("m", closed_port_url(), timeout=2)
        self.assertFalse(p.is_available().ok)

    def test_chat_request_and_response(self):
        self.srv.add("POST", "/api/chat", 200, {"message": {"content": "hello"}})
        out = self.p.generate("PROMPT", [b"img1", b"img2"], system="SYS")
        self.assertEqual(out.text, "hello")
        body = self.srv.requests[0].body
        self.assertFalse(body["stream"])
        self.assertEqual(body["messages"][0], {"role": "system", "content": "SYS"})
        user = body["messages"][1]
        self.assertEqual([base64.b64decode(i) for i in user["images"]], [b"img1", b"img2"])

    def test_chat_errors(self):
        self.srv.add("POST", "/api/chat", 404, {"error": "model not found"})
        with self.assertRaises(ConfigError):
            self.p.generate("p", [])
        self.srv.routes.clear()
        self.srv.add("POST", "/api/chat", 500, {"error": "boom"})
        with self.assertRaises(TemporaryError):
            self.p.generate("p", [])
        p = OllamaProvider("m", closed_port_url(), timeout=2)
        with self.assertRaises(NetworkError):
            p.generate("p", [])

    def test_supports_vision(self):
        self.srv.add("POST", "/api/show", 200, {"capabilities": ["completion", "vision"]})
        self.assertTrue(self.p.supports_vision())
        self.srv.routes.clear()
        self.srv.add("POST", "/api/show", 200, {"capabilities": ["completion"]})
        self.assertFalse(self.p.supports_vision())
        self.srv.routes.clear()
        self.srv.add("POST", "/api/show", 200, {})
        self.assertIsNone(self.p.supports_vision())


if __name__ == "__main__":
    unittest.main()
