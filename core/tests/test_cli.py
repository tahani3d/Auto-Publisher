import io
import unittest
from contextlib import redirect_stdout

from autopublisher_core import cli

from fakes import FakeServer, caps_json, gem_ok
from helpers import BaseCase, make_image
from test_ai_providers import quota_body

GEN = "/v1beta/models/gemini-test:generateContent"


class CliTests(BaseCase):
    def run_cli(self, *extra, env=None):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(["caption", "--folder", str(self.media_dir), "--db", str(self.tmp / "cli.db"), *extra], env=env)
        return code, buf.getvalue()

    def test_caption_with_fake_gemini(self):
        make_image(self.media_dir / "a.jpg")
        srv = FakeServer()
        try:
            srv.add("POST", GEN, 200, gem_ok(caps_json(("کپشن آزمایشی از خط فرمان", ["تست"]))))
            code, out = self.run_cli("--gemini-model", "gemini-test", "--gemini-url", srv.url + "/v1beta",
                                     env={"GEMINI_API_KEY": "k"})
        finally:
            srv.close()
        self.assertEqual(code, 0)
        self.assertIn("کپشن آزمایشی از خط فرمان", out)
        self.assertIn("gemini", out)

    def test_exit_code_2_when_waiting(self):
        make_image(self.media_dir / "a.jpg")
        srv = FakeServer()
        try:
            srv.add("POST", GEN, 429, quota_body(retry=45))
            code, out = self.run_cli("--gemini-model", "gemini-test", "--gemini-url", srv.url + "/v1beta",
                                     env={"GEMINI_API_KEY": "k"})
        finally:
            srv.close()
        self.assertEqual(code, 2)
        self.assertIn("waiting", out)

    def test_no_provider_configured(self):
        make_image(self.media_dir / "a.jpg")
        code, out = self.run_cli("--no-gemini")
        self.assertEqual(code, 1)
        self.assertIn("ارائه‌دهنده", out)


if __name__ == "__main__":
    unittest.main()
