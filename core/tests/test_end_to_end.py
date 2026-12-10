"""Full stack over real HTTP (local fake servers): service -> manager -> Gemini/Ollama providers.
These prove our wire format and fallback logic; they do NOT prove behaviour of the real Google service."""
import unittest

from autopublisher_core.ai import GeminiProvider, OllamaProvider
from autopublisher_core.secrets import MemorySecretStore

from fakes import FakeServer, caps_json, gem_ok
from helpers import ServiceCase
from test_ai_providers import quota_body

KEY = "AIza-TEST-KEY-should-never-be-stored"
GEN = "/v1beta/models/gemini-test:generateContent"


class EndToEndTests(ServiceCase):
    def setUp(self):
        self.gem, self.oll = FakeServer(), FakeServer()
        super().setUp()
        secrets = MemorySecretStore({"GEMINI_API_KEY": KEY})
        gemini = GeminiProvider(lambda: secrets.get("GEMINI_API_KEY"), "gemini-test",
                                base_url=self.gem.url + "/v1beta", timeout=5)
        ollama = OllamaProvider("gemma3:4b", self.oll.url, timeout=5)
        self.set_providers(gemini, ollama)
        self.oll.add("GET", "/api/tags", 200, {"models": [{"name": "gemma3:4b"}]})

    def tearDown(self):
        self.gem.close()
        self.oll.close()
        super().tearDown()

    def test_online_success(self):
        (cid,) = self.add_images(1)
        self.gem.add("POST", GEN, 200, gem_ok(caps_json(("کیف چرمی زیبا و بادوام", ["چرم"]))))
        self.assertEqual(self.service.generate(cid).state, "caption_ready")
        self.assertEqual(self.caps.selected_for_content(cid).provider, "gemini")
        self.assertEqual(self.oll.count("/api/chat"), 0)

    def test_quota_exhausted_uses_ollama_then_returns_to_gemini(self):
        a, b = self.add_images(2)
        self.gem.add("POST", GEN, 429, quota_body(retry=30))
        self.oll.add("POST", "/api/chat", 200, {"message": {"content": caps_json(("متن محلی شماره یک", []))}})
        self.service.generate(a)
        self.assertEqual(self.caps.selected_for_content(a).provider, "ollama")
        self.oll.routes[("POST", "/api/chat")] = [(200, {"message": {"content": caps_json(("نوشته محلی دیگری برای دوم", []))}})]
        self.service.generate(b)
        self.assertEqual(self.gem.count(GEN), 1)          # Gemini NOT contacted while quota is exhausted
        self.assertEqual(self.oll.count("/api/chat"), 2)
        # quota window passes -> Gemini is tried again
        self.clock.advance(35)
        self.gem.routes.clear()
        self.gem.add("POST", GEN, 200, gem_ok(caps_json(("پاسخ تازه از سرویس آنلاین", []))))
        self.service.generate(a)
        self.assertEqual(self.gem.count(GEN), 2)
        self.assertEqual(self.caps.selected_for_content(a).provider, "gemini")

    def test_everything_down_waits_and_recovers(self):
        (cid,) = self.add_images(1)
        self.gem.add("POST", GEN, 429, quota_body(retry=60))
        self.oll.routes.clear()  # Ollama: no routes -> 404 on /api/tags => reported unavailable
        out = self.service.generate(cid)
        self.assertEqual(out.state, "waiting")
        self.assertEqual(self.repo.get(cid).status, "pending")
        self.assertEqual(self.caps.for_content(cid), [])
        self.clock.advance(70)
        self.gem.routes.clear()
        self.gem.add("POST", GEN, 200, gem_ok(caps_json(("بعد از تمدید سهمیه", []))))
        self.assertEqual(self.service.process_pending().ready, 1)

    def test_api_key_never_reaches_the_database(self):
        (cid,) = self.add_images(1)
        self.gem.add("POST", GEN, 200, gem_ok(caps_json(("کپشن آزمایشی", []))))
        self.service.generate(cid)
        dump = "\n".join(self.db.conn.iterdump())
        self.assertNotIn(KEY, dump)
        with self.assertRaises(ValueError):
            self.settings.set("gemini_api_key", KEY)

    def test_only_free_endpoint_and_no_billing_parameters(self):
        (cid,) = self.add_images(1)
        self.gem.add("POST", GEN, 200, gem_ok(caps_json(("کپشن", []))))
        self.service.generate(cid)
        paths = {r.path for r in self.gem.requests}
        self.assertEqual(paths, {GEN})


if __name__ == "__main__":
    unittest.main()
