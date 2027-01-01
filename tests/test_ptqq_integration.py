"""Offline coverage of PTQQ as a standalone AutoSignIn site."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
import stat
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

import requests

from test_plugin_proxy_sites import PluginProxyFixture, PROXIES
from test_ptqq import FakeResp, FakeSession, SIGNED_HTML, UNSIGNED_HTML


COOKIE = "pt_sess=offline-session; theme=dark"
DAY = "2027-01-02"
LATEST = "ptqq-last-checkin"
HISTORY = "ptqq-history"


class PTQQIntegrationTest(PluginProxyFixture):
    def setUp(self):
        super().setUp()
        self.data = {}
        self.plugin.get_data.side_effect = lambda key: self.data.get(key)
        self.plugin.save_data = self.data.__setitem__
        self.sessions = []
        FakeSession.queue = []
        FakeSession.calls = []

        def session_factory():
            session = FakeSession()
            self.sessions.append(session)
            return session

        self.enter_context(patch.object(requests, "Session", side_effect=session_factory))

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                instant = cls(2027, 1, 2, 8, 5)
                return tz.localize(instant) if tz else instant

        self.enter_context(patch.object(self.module, "datetime", FixedDateTime))

    def submit_cookie(self, payload, *, content_type="application/json", raw=False):
        async def stream():
            yield payload if raw else json.dumps(payload).encode("utf-8")

        request = SimpleNamespace(headers={"content-type": content_type}, stream=stream)
        return asyncio.run(self.plugin._ptqq_update_cookie(request))

    def store_fixture_cookie(self):
        self.module.re0.save_private(self.plugin._ptqq_cookie_path(), COOKIE.encode("ascii"))

    def test_defaults_legacy_config_and_independent_state(self):
        self.assertRegex(self.plugin.plugin_version, r"^3\.0\.8\.\d+$")
        self.assertFalse(self.plugin.get_state())
        defaults = self.plugin.get_form()[1]
        self.assertFalse(defaults["re0_enabled"])
        self.assertFalse(defaults["ptqq_enabled"])
        self.assertEqual(defaults["ptqq_ua"], "")
        self.plugin.init_plugin({"ptqq_enabled": True, "ptqq_ua": " Agent\r\n "})
        self.assertTrue(self.plugin.get_state())
        self.assertEqual(self.plugin._ptqq_ua, "Agent")
        self.plugin.init_plugin({"re0_enabled": True, "re0_route": "cf4"})
        self.assertTrue(self.plugin.get_state())
        self.assertEqual(self.plugin._proxy_sites, ["re0"])
        self.assertEqual(self.plugin.re0_status()["ptqq"],
                         {"enabled": False, "configured": False, "ua": "", "last_checkin": {}})
        self.plugin.init_plugin({"enabled": False, "ptqq_enabled": "true"})
        self.assertFalse(self.plugin.get_state())

    def test_endpoints_require_superuser_auth(self):
        endpoints = {api["path"]: api for api in self.plugin.get_api()}
        for suffix in ("cookie", "checkin"):
            endpoint = endpoints[f"/re0/ptqq/{suffix}"]
            self.assertEqual(endpoint["methods"], ["POST"])
            self.assertEqual(endpoint["auth"], "bear")
            self.assertFalse(endpoint.get("allow_anonymous"))
            self.assertIs(endpoint["endpoint"].__func__.__defaults__[0].dependency, self.auth)

    def test_cookie_rejects_bad_headers_and_bad_request_bodies(self):
        for cookie in (None, 32, "cf_clearance=offline", "fake_pt_sess=offline", "pt_sess=",
                       'pt_sess=""', "pt_sess=offline\n", "pt_sess=off\tline", "pt_sess=off\x7fline",
                       "pt_sess=离线", "pt_sess=" + "a" * 16384):
            with self.subTest(cookie_type=type(cookie)):
                response = self.submit_cookie({"cookie": cookie})
                self.assertFalse(response["success"])
        for body in (b"{invalid", b"[]", b"\xff", b"x" * 105000):
            self.assertFalse(self.submit_cookie(body, raw=True)["success"])
        self.assertFalse(self.submit_cookie({"cookie": COOKIE}, content_type="text/plain")["success"])
        self.assertFalse(self.plugin._ptqq_cookie_path().exists())
        self.assertEqual(self.sessions, [])

    def test_cookie_validation_is_get_only_stores_ua_and_hides_secret(self):
        self.plugin.init_plugin({"enabled": False})
        FakeSession.queue = [FakeResp(200, UNSIGNED_HTML)]
        response = self.submit_cookie({"cookie": f"Cookie: {COOKIE}", "ua": " \r\nUA\t\x85" + "x" * 600})
        self.assertTrue(response["success"], response)
        self.assertEqual(FakeSession.calls, [("GET", "https://ptqq.cc/me", False, {}, None)])
        self.assertFalse(self.sessions[0].trust_env)
        expected_ua = "UA" + "x" * 510
        self.assertEqual(self.sessions[0].headers["User-Agent"], expected_ua)
        self.assertEqual(self.plugin.update_config.call_args.args[0]["ptqq_ua"], expected_ua)
        path = self.plugin._ptqq_cookie_path()
        self.assertEqual(path.name, "ptqq-checkin.cookie")
        self.assertEqual(path.read_text(encoding="ascii"), COOKIE)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        status = self.plugin.re0_status()["ptqq"]
        self.assertTrue(status["configured"])
        self.assertEqual(status["ua"], expected_ua)
        self.assertEqual(self.data, {})
        public_data = (status, response, self.plugin.update_config.call_args.args, self.logger.mock_calls)
        self.assertNotIn("offline-session", repr(public_data))

    def test_rejected_replacement_preserves_cookie_and_ua(self):
        self.plugin.init_plugin({"ptqq_ua": "Original UA"})
        self.store_fixture_cookie()
        self.plugin.update_config.reset_mock()
        FakeSession.queue = [FakeResp(403, COOKIE)]
        response = self.submit_cookie({"cookie": "pt_sess=offline-replacement", "ua": "New UA"})
        self.assertFalse(response["success"])
        self.assertNotIn("offline-session", repr(response))
        self.assertEqual(self.plugin._ptqq_load_cookie(), COOKIE)
        self.assertEqual(self.plugin._ptqq_ua, "Original UA")
        self.plugin.update_config.assert_not_called()

    @skipUnless(os.name == "posix", "POSIX file permissions and symlinks")
    def test_rejects_symlink_and_nonprivate_file(self):
        target = self.directory / "target"
        self.module.re0.save_private(target, COOKIE.encode("ascii"))
        path = self.plugin._ptqq_cookie_path()
        path.symlink_to(target)
        self.assertFalse(self.plugin._ptqq_cookie_configured())
        self.assertFalse(self.submit_cookie({"cookie": COOKIE})["success"])
        self.assertTrue(path.is_symlink())
        self.assertEqual(target.read_text(encoding="ascii"), COOKIE)
        self.assertEqual(self.sessions, [])
        path.unlink()
        self.store_fixture_cookie()
        path.chmod(0o644)
        self.assertFalse(self.plugin._ptqq_cookie_configured())

    def test_schedule_is_independent_and_staggered(self):
        with patch.object(self.module, "CronTrigger", side_effect=SimpleNamespace):
            for re0_enabled, ptqq_enabled in ((False, False), (True, False), (False, True), (True, True)):
                self.plugin.init_plugin({"re0_enabled": re0_enabled, "ptqq_enabled": ptqq_enabled})
                jobs = {job["id"]: job for job in self.plugin.get_service()}
                self.assertEqual("AutoSignIn_Re0" in jobs, re0_enabled)
                self.assertEqual("AutoSignIn_PTQQ" in jobs, ptqq_enabled)
                if ptqq_enabled:
                    job = jobs["AutoSignIn_PTQQ"]
                    self.assertEqual(job["name"], "PTQQ 每日签到")
                    self.assertEqual(job["trigger"], SimpleNamespace(hour=8, minute=5, timezone="Asia/Shanghai"))
                    self.assertEqual(job["func"], self.plugin._ptqq_daily_checkin)
                if re0_enabled:
                    self.assertEqual(jobs["AutoSignIn_Re0"]["trigger"].minute, 0)

    def test_proxy_selection_applies_to_validation_and_signin(self):
        for route, selected, expected in (("cf4", [], {}), ("direct", ["ptqq"], {}),
                                           ("cf4", ["re0", 10, "ptqq", "ptqq"], PROXIES)):
            with self.subTest(route=route, selected=selected):
                self.data.clear()
                self.sync.reset_mock()
                FakeSession.calls.clear()
                self.plugin.init_plugin({"re0_route": route, "proxy_sites": selected})
                domains = self.plugin._allowed_proxy_domains()
                self.assertEqual("ptqq.cc" in domains, "ptqq" in selected)
                self.assertEqual(self.plugin._proxy_sites, list(dict.fromkeys(selected)))
                FakeSession.queue = [FakeResp(200, UNSIGNED_HTML), FakeResp(200, UNSIGNED_HTML),
                                     FakeResp(303, headers={"Location": "/me"}), FakeResp(200, SIGNED_HTML)]
                self.assertTrue(self.submit_cookie({"cookie": COOKIE})["success"])
                self.assertTrue(self.plugin._ptqq_manual_checkin()["success"])
                self.assertEqual([request[0] for request in FakeSession.calls], ["GET", "GET", "POST", "GET"])
                self.assertEqual([request[3] for request in FakeSession.calls], [expected] * 4)
                self.assertIn("Chrome/", self.sessions[-1].headers["User-Agent"])
                self.assertIsNone(self.sites.resolve_proxies(False))
                if expected:
                    self.assertEqual(self.sync.call_count, 2)
                    self.sync.assert_called_with(self.plugin._re0_proxy_path(), route, domains)
                else:
                    self.sync.assert_not_called()

    def test_daily_history_retention_and_unified_summary(self):
        self.plugin.init_plugin({"ptqq_enabled": True, "re0_enabled": True, "sign_sites": [10]})
        self.store_fixture_cookie()
        self.data["re0-last-checkin"] = {"date": DAY, "message": "签到成功"}
        self.data["1月2日"] = [{"site_id": 10, "type": "签到", "status": "签到成功"}]
        self.data[HISTORY] = {day: {"date": day, "message": "今日已签到"}
                              for day in ("2026-12-19", "2026-12-20", "2027-01-03")}
        FakeSession.queue = [FakeResp(200, SIGNED_HTML)]
        result = self.plugin._ptqq_daily_checkin()
        self.assertEqual(result, {"success": True, "message": "今日已签到", "already": True})
        self.assertEqual(self.plugin._ptqq_daily_checkin(), result)
        self.assertEqual(self.plugin._ptqq_manual_checkin(), result)
        self.assertEqual(len(FakeSession.calls), 1)
        self.assertEqual(self.data[LATEST], {"date": DAY, "message": "今日已签到"})
        self.assertEqual(set(self.data[HISTORY]), {"2026-12-20", DAY})
        self.assertEqual(self.data[HISTORY][DAY], self.data[LATEST])
        with patch.object(self.plugin, "_calculate_day_stats", wraps=self.plugin._calculate_day_stats) as stats:
            page = json.dumps(self.plugin._pt_history(), ensure_ascii=False, default=str)
        for label in ("签到状态", "Re0", "PTQQ", "U2", "今日已签到"):
            self.assertIn(label, page)
        summary_inputs = stats.call_args_list[0].kwargs
        self.assertEqual(set(summary_inputs["site_data"]), {"PTQQ", "Re0", "U2"})
        summary = self.plugin._calculate_day_stats(**summary_inputs)
        self.assertEqual((summary["total"], summary["recorded"], summary["success"]), (3, 3, 3))

    def test_enabled_without_history_shows_an_unrecorded_row(self):
        self.plugin.init_plugin({"ptqq_enabled": True})
        page = json.dumps(self.plugin._pt_history(), ensure_ascii=False, default=str)
        for label in ("签到状态", "PTQQ", "未记录"):
            self.assertIn(label, page)

    def test_failed_daily_attempt_does_not_replay_but_manual_can_retry(self):
        self.plugin.init_plugin({"ptqq_enabled": True})
        self.store_fixture_cookie()
        FakeSession.queue = [FakeResp(429), FakeResp(200, UNSIGNED_HTML), FakeResp(200, SIGNED_HTML)]
        failed = self.plugin._ptqq_daily_checkin()
        self.assertFalse(failed["success"])
        self.assertIn("429", self.data[LATEST]["message"])
        self.assertEqual(self.plugin._ptqq_daily_checkin(), failed)
        self.assertEqual(len(FakeSession.calls), 1)
        result = self.plugin._ptqq_manual_checkin()
        self.assertEqual(result, {"success": True, "message": "签到成功", "already": False})
        self.assertEqual(self.data[LATEST]["message"], "签到成功")
        self.assertTrue(self.plugin._ptqq_manual_checkin()["already"])
        self.assertEqual([request[0] for request in FakeSession.calls], ["GET", "GET", "POST"])

    def test_concurrent_manual_triggers_submit_at_most_once(self):
        self.store_fixture_cookie()
        FakeSession.queue = [FakeResp(200, UNSIGNED_HTML), FakeResp(200, SIGNED_HTML)]
        with ThreadPoolExecutor(max_workers=2) as workers:
            pending = [workers.submit(self.plugin._ptqq_manual_checkin) for _ in range(2)]
            results = [future.result() for future in pending]
        self.assertTrue(all(result["success"] for result in results))
        self.assertEqual(sum(result["already"] for result in results), 1)
        self.assertEqual([request[0] for request in FakeSession.calls], ["GET", "POST"])
