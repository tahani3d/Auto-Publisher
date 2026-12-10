import unittest
from contextlib import closing

from autopublisher_core import Database
from autopublisher_core.ai import ProviderManager
from autopublisher_core.ai.errors import (AuthError, ContentRejected, NetworkError,
                                          NoProviderAvailable, QuotaExceeded, TemporaryError)

from fakes import FakeClock, ScriptedProvider


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.clock = FakeClock()

    def tearDown(self):
        self.db.close()

    def mgr(self, *providers):
        return ProviderManager(self.db, list(providers), clock=self.clock)

    def test_first_provider_used_when_healthy(self):
        a, b = ScriptedProvider("a", ["A"]), ScriptedProvider("b", ["B"])
        r = self.mgr(a, b).generate("p", [])
        self.assertEqual((r.text, r.provider, r.model), ("A", "a", "m-a"))
        self.assertEqual(b.calls, 0)

    def test_quota_falls_back_and_blocked_provider_is_not_contacted_again(self):
        a = ScriptedProvider("a", [QuotaExceeded("q", retry_after=30)])
        b = ScriptedProvider("b", ["B"])
        m = self.mgr(a, b)
        self.assertEqual(m.generate("p", []).provider, "b")
        self.assertEqual(m.generate("p", []).provider, "b")
        self.assertEqual(a.calls, 1)  # NO second request while quota is exhausted
        self.clock.advance(32)
        m.generate("p", [])
        self.assertEqual(a.calls, 2)  # tried again only after the wait

    def test_daily_quota_blocks_until_next_quota_day(self):
        a = ScriptedProvider("a", [QuotaExceeded("q", daily=True)])
        m = self.mgr(a)
        with self.assertRaises(NoProviderAvailable) as cm:
            m.generate("p", [])
        self.assertEqual(cm.exception.retry_at, a.next_day_start(self.clock()))
        self.clock.advance(3600)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        self.assertEqual(a.calls, 1)

    def test_quota_without_retry_info_uses_default_wait(self):
        a = ScriptedProvider("a", [QuotaExceeded("q")])
        m = self.mgr(a)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        self.assertAlmostEqual(m.state("a").blocked_until, self.clock() + 60)

    def test_all_blocked_raises_with_earliest_retry_and_makes_no_calls(self):
        a = ScriptedProvider("a", [QuotaExceeded("q", retry_after=100)])
        b = ScriptedProvider("b", [QuotaExceeded("q", retry_after=40)])
        m = self.mgr(a, b)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        calls = (a.calls, b.calls)
        with self.assertRaises(NoProviderAvailable) as cm:
            m.generate("p", [])
        self.assertEqual((a.calls, b.calls), calls)
        self.assertAlmostEqual(cm.exception.retry_at, self.clock() + 41)

    def test_local_rpm_limit(self):
        a = ScriptedProvider("a", ["x"], rpm=2)
        m = self.mgr(a)
        m.generate("p", [])
        m.generate("p", [])
        with self.assertRaises(NoProviderAvailable) as cm:
            m.generate("p", [])
        self.assertEqual(a.calls, 2)
        self.assertGreater(cm.exception.retry_at, self.clock())
        self.clock.advance(61)
        m.generate("p", [])
        self.assertEqual(a.calls, 3)

    def test_local_rpd_limit(self):
        a = ScriptedProvider("a", ["x"], rpd=3)
        m = self.mgr(a)
        for _ in range(3):
            m.generate("p", [])
        with self.assertRaises(NoProviderAvailable) as cm:
            m.generate("p", [])
        self.assertEqual(a.calls, 3)
        self.assertEqual(m.usage_today("a"), 3)
        self.assertEqual(cm.exception.retry_at, a.next_day_start(self.clock()))

    def test_auth_error_blocks_permanently_until_reset(self):
        a = ScriptedProvider("a", [AuthError("bad key"), "ok"])
        m = self.mgr(a)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        self.clock.advance(10 * 86400)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        self.assertEqual(a.calls, 1)
        m.reset_provider("a")
        self.assertEqual(m.generate("p", []).text, "ok")

    def test_network_error_short_cooldown_and_not_counted_as_usage(self):
        a = ScriptedProvider("a", [NetworkError("offline"), "ok"], rpd=5)
        m = self.mgr(a)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        self.assertEqual(m.usage_today("a"), 0)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        self.assertEqual(a.calls, 1)
        self.clock.advance(31)
        self.assertEqual(m.generate("p", []).text, "ok")

    def test_temporary_error_cooldown(self):
        a = ScriptedProvider("a", [TemporaryError("busy"), "ok"])
        m = self.mgr(a)
        with self.assertRaises(NoProviderAvailable):
            m.generate("p", [])
        self.clock.advance(61)
        self.assertEqual(m.generate("p", []).text, "ok")

    def test_content_rejection_does_not_block_provider(self):
        a = ScriptedProvider("a", [ContentRejected("nsfw"), "ok"])
        m = self.mgr(a)
        with self.assertRaises(ContentRejected):
            m.generate("p", [])
        self.assertIsNone(m.state("a"))
        self.assertEqual(m.generate("p", []).text, "ok")

    def test_rejection_by_one_provider_then_success_by_next(self):
        a = ScriptedProvider("a", [ContentRejected("no")])
        b = ScriptedProvider("b", ["B"])
        self.assertEqual(self.mgr(a, b).generate("p", []).provider, "b")

    def test_unavailable_provider_is_skipped_not_blocked(self):
        a = ScriptedProvider("a", ["A"], available=False)
        b = ScriptedProvider("b", ["B"])
        m = self.mgr(a, b)
        self.assertEqual(m.generate("p", []).provider, "b")
        self.assertEqual(a.calls, 0)
        self.assertIsNone(m.state("a"))
        m2 = self.mgr(a)
        with self.assertRaises(NoProviderAvailable) as cm:
            m2.generate("p", [])
        self.assertIn("a", cm.exception.reasons)
        self.assertIsNotNone(cm.exception.retry_at)

    def test_state_persists_across_manager_instances_and_restart(self):
        a = ScriptedProvider("a", [QuotaExceeded("q", retry_after=300)])
        with self.assertRaises(NoProviderAvailable):
            self.mgr(a).generate("p", [])
        m2 = self.mgr(a)
        with self.assertRaises(NoProviderAvailable):
            m2.generate("p", [])
        self.assertEqual(a.calls, 1)

    def test_generation_log_records_attempts(self):
        a = ScriptedProvider("a", [QuotaExceeded("q", retry_after=5, ), "ok"])
        b = ScriptedProvider("b", ["B"])
        self.mgr(a, b).generate("p", [], content_id="c1")
        rows = self.db.query("SELECT provider, success FROM generation_log ORDER BY id")
        self.assertEqual([(r["provider"], r["success"]) for r in rows], [("a", 0), ("b", 1)])

    def test_duplicate_names_rejected(self):
        with self.assertRaises(ValueError):
            self.mgr(ScriptedProvider("a"), ScriptedProvider("a"))


if __name__ == "__main__":
    unittest.main()
