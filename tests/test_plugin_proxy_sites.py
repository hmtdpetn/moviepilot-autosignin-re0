"""Offline coverage of the MoviePilot plugin's per-site Mihomo routing."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import importlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from urllib.parse import urlsplit

from test_re0_proxy_import import NODE, re0_proxy


PLUGIN = Path(__file__).resolve().parent.parent / "plugins.v3" / "autosignin"
PROXY = "http://127.0.0.1:17891"
PROXIES = {"http": PROXY, "https": PROXY}
SIGNED = '<a href="logout.php">退出登录</a><a href="showup.php">已签到</a>'
ATTENDANCE = '<a href="logout.php">退出登录</a><p>签到成功</p>'


def stub_modules(specification):
    modules = {}
    for name, attrs in specification.items():
        parent = None
        segments = name.split(".")
        for index, segment in enumerate(segments, 1):
            path = ".".join(segments[:index])
            module = modules.setdefault(path, ModuleType(path))
            module.__path__ = []
            if parent:
                setattr(parent, segment, module)
            parent = module
        vars(module).update(attrs)
    return modules


class OfflineTestCase(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.enter_context = stack.enter_context
        self.directory = Path(self.enter_context(TemporaryDirectory()))


class PluginProxyFixture(OfflineTestCase):
    def setUp(self):
        super().setUp()
        self.settings = SimpleNamespace(PROXY={"https": "http://mp-proxy.invalid"},
                                        PROXY_SERVER={"server": "http://mp-proxy.invalid"}, API_TOKEN="fixture")
        self.database = Mock()
        self.database.list_order_by_pri.return_value = [
            SimpleNamespace(id=10, name="U2", url="https://U2.DMHY.ORG/", is_active=False,
                            cookie="fixture-cookie", token="fixture-token"),
            SimpleNamespace(id=11, name="Other", url="https://other.example/"),
        ]
        self.indexer = Mock()
        self.indexer.get_indexers.return_value = [dict(id=10, url="https://u2.dmhy.org/attendance.php")]
        self.request = Mock()
        self.browser = Mock()
        self.logger = Mock()
        self.auth = Mock()
        modules = stub_modules({
            "app.plugins": {},
            "app.schemas": {"Response": SimpleNamespace},
            "app.schemas.message": {"NotificationBlock": object, "NotificationContent": object},
            "app.schemas.types": {"EventType": SimpleNamespace(PluginAction=1, SiteDeleted=2), "MessageType": object},
            "app.api.dependencies.auth": {"get_current_active_superuser_async": self.auth},
            "app.sdk.config": {"settings": self.settings},
            "app.sdk.events": {"eventmanager": SimpleNamespace(register=lambda _: lambda function: function), "Event": object},
            "app.sdk.logging": {"logger": self.logger},
            "app.sdk.plugin": {"_PluginBase": object},
            "app.db.oper.site": {"SiteOper": lambda: self.database},
            "app.adapters.network.browser": {"PlaywrightHelper": self.browser},
            "app.adapters.network.cloudflare": {"under_challenge": lambda _: False},
            "app.foundation.reflection": {"ModuleHelper": object},
            "app.sdk.network": {"SitesHelper": lambda: self.indexer, "RequestUtils": self.request,
                                "SiteUtils": SimpleNamespace(is_logged_in=lambda page: "logout.php" in page)},
            "app.sdk.utilities": {"StringUtils": SimpleNamespace(get_url_domain=lambda url: urlsplit(url).hostname,
                                                                 url_equal=lambda url, host: urlsplit(url).hostname == host),
                                  "TimerUtils": object},
            "apscheduler.schedulers.background": {"BackgroundScheduler": object},
            "apscheduler.triggers.cron": {"CronTrigger": object},
            "chardet": {"detect": lambda _: {"encoding": "utf-8"}},
        })
        modules["app.plugins"].__path__ = [str(PLUGIN.parent)]
        self.enter_context(patch.dict(sys.modules, modules))
        self.module = importlib.import_module("app.plugins.autosignin")
        self.sites = importlib.import_module("app.plugins.autosignin.sites")
        self.proxy = self.module.re0_proxy
        self.plugin = self.module.AutoSignIn()
        self.plugin.get_data_path = lambda: self.directory
        self.plugin.get_data = Mock(return_value=None)
        self.plugin.update_config = Mock()
        self.plugin.get_config = Mock(return_value={"enabled": True, "sites": [
            dict(id="custom", name="Custom", url="https://custom.example/signup", apikey="fixture-key"),
        ]})
        self.sync = self.enter_context(patch.object(self.proxy, "sync_and_select"))

    def site(self, site_id=10, url="https://u2.dmhy.org/", **kwargs):
        return {"id": site_id, "name": "Tracker", "url": url, "cookie": "fixture", **kwargs}


class PluginProxyTest(PluginProxyFixture):
    def test_config_compatibility_and_safe_status_options(self):
        original = dict(enabled=False, notify=True, rich_notify=False, cron="1 8 * * *", onlyonce=False,
                        queue_cnt=1, sign_sites=[10], login_sites=["all"], retry_keyword="retry", auto_cf=0,
                        clean=False, re0_enabled=True, re0_route="cf4")
        for extra, expected in (({}, ["re0"]), ({"proxy_sites": None}, ["re0"]), ({"proxy_sites": []}, []),
                                ({"proxy_sites": ["re0", 10]}, ["re0", 10]),
                                ({"proxy_sites": [10, {}, True, "custom", "re0", 10, 99]}, [10, "custom", "re0"])):
            with self.subTest(extra=extra):
                self.plugin.init_plugin({**original, **extra})
                self.plugin.update_config.assert_called_with({**original, "proxy_sites": expected,
                                                              "ptqq_enabled": False, "ptqq_ua": ""})
                status = self.plugin.re0_status()
                self.assertEqual(status["proxy_sites"], expected)
                self.assertEqual(status["route"], "cf4")
                self.assertEqual(status["proxy_site_options"], [
                    {"title": "Re0", "value": "re0"}, {"title": "PTQQ", "value": "ptqq"},
                    {"title": "U2", "value": 10},
                    {"title": "Other", "value": 11}, {"title": "Custom", "value": "custom"},
                ])
        endpoint = next(api for api in self.plugin.get_api() if api["path"] == "/re0/status")
        self.assertEqual(endpoint["auth"], "bear")
        self.assertIs(endpoint["endpoint"].__func__.__defaults__[0].dependency, self.auth)

    def test_domains_normalize_deduplicate_and_keep_inactive_db_site(self):
        invalid = ["http://127.0.0.1", "http://10.0.0.1", "http://[::1]", "http://localhost",
                   "http://internal.lan", "http://nas.home.arpa", "http://a.localhost", "http://127.0.0.0x1",
                   "https://*.example", "https://a.example:443", "https://a.example/path\n",
                   "https://a.\texample", "https://a.example@evil.example", "ftp://a.example",
                   "https://a..example", "https://K.example", "//a.example", "https://a.example\\foo"]
        self.indexer.get_indexers.return_value = [
            dict(id=10, url="https://U2.DMHY.ORG./browse.php"), dict(id=10, url="https://mirror.example/"),
            dict(id=11, url="https://unselected.example/"),
            *(dict(id=10, url=url) for url in invalid),
        ]
        self.plugin.init_plugin({"proxy_sites": ["re0", "custom", 10]})
        self.assertEqual(self.plugin._allowed_proxy_domains(), ["re0.me", "u2.dmhy.org", "mirror.example", "custom.example"])
        self.plugin.init_plugin({"proxy_sites": []})
        self.assertEqual(self.plugin._allowed_proxy_domains(), [])

    def test_init_sync_failure_warns_without_blocking(self):
        directory = self.plugin._re0_proxy_path()
        directory.mkdir()
        (directory / self.proxy.CONFIG).write_text("{}")
        with patch.object(self.proxy, "sync_rules", side_effect=self.proxy.Re0Error("offline")) as sync:
            self.plugin.init_plugin({"proxy_sites": [10]})
        sync.assert_called_once_with(directory, ["u2.dmhy.org"])
        self.logger.warning.assert_called_once()
        self.assertEqual(self.plugin._proxy_sites, [10])

    def test_re0_route_depends_on_saved_selection(self):
        with patch.object(self.module.re0, "access") as access:
            for ids, route in (([], "direct"), (["re0"], "cf4")):
                self.plugin.init_plugin({"proxy_sites": ids, "re0_route": "cf4"})
                self.plugin._re0_access({}, checkin=True)
                access.assert_called_with({}, checkin=True, route=route)
                if route == "direct":
                    self.sync.assert_not_called()
        self.sync.assert_called_once_with(self.plugin._re0_proxy_path(), "cf4", ["re0.me"])

    def test_u2_get_post_and_readback_use_plugin_proxy(self):
        handler = importlib.import_module("app.plugins.autosignin.sites.u2")
        self.plugin._site_schema = [handler.U2]
        self.plugin.init_plugin({"proxy_sites": [10], "re0_route": "cf4"})
        pending = ('<a href="logout.php">退出登录</a><form>'
                   + ''.join(f'<input name="{name}" value="fixture">' for name in ('req', 'hash', 'form', '_csrf'))
                   + '<table><tr><td><input type="submit" name="answer" value="1"></td></tr></table></form>')
        self.request.return_value.get_res.side_effect = [SimpleNamespace(text=page, status_code=200, content=b"")
                                                        for page in (pending, SIGNED)]
        self.request.return_value.post_res.return_value = SimpleNamespace(
            status_code=200, text="window.location.href = 'showup.php'")
        site = self.site(proxy=False)
        snapshot = site.copy()
        with patch.object(handler.datetime, "datetime", SimpleNamespace(now=lambda: datetime(2026, 12, 30, 12))), \
                patch.object(handler.random, "randint", return_value=0):
            self.assertTrue(self.plugin.signin_site(site).success)
        self.assertEqual(self.request.return_value.get_res.call_count, 2)
        self.request.return_value.post_res.assert_called_once()
        self.assertEqual([item.kwargs["proxies"] for item in self.request.call_args_list], [PROXIES] * 3)
        self.assertEqual(site, snapshot)
        self.assert_host_proxy_unchanged()

    def assert_host_proxy_unchanged(self):
        self.assertEqual(self.settings.PROXY, {"https": "http://mp-proxy.invalid"})
        self.assertIsNone(self.sites.resolve_proxies(False))
        self.assertIs(self.sites.resolve_proxies(True), self.settings.PROXY)

    def test_base_signin_login_and_fallback_use_matching_http_and_browser_proxies(self):
        self.plugin.init_plugin({"proxy_sites": [10], "re0_route": "cf4"})
        for render in (False, True):
            for site, expected in ((self.site(render=render), {"server": PROXY} if render else PROXIES),
                                   (self.site(11, "https://other.example/", render=render, proxy=False), None),
                                   (self.site(11, "https://other.example/", render=render, proxy=True),
                                    self.settings.PROXY_SERVER if render else self.settings.PROXY)):
                with self.subTest(render=render, site_id=site["id"], expected=expected):
                    self.request.reset_mock()
                    self.browser.reset_mock()
                    if render:
                        self.browser.return_value.get_page_source.side_effect = [ATTENDANCE, "", SIGNED, SIGNED]
                    else:
                        self.request.return_value.get_res.side_effect = [SimpleNamespace(text=text, status_code=200)
                                                                        for text in (ATTENDANCE, "", SIGNED, SIGNED)]
                    self.assertTrue(self.plugin.signin_site(site).success)
                    fallback = self.plugin.signin_site(site)
                    self.assertFalse(fallback.success)
                    self.assertTrue(fallback.logged_in)
                    self.assertTrue(self.plugin.login_site(site).success)
                    requests = (self.browser.return_value.get_page_source if render else self.request).call_args_list
                    self.assertEqual([item.kwargs["proxies"] for item in requests], [expected] * 4)
        self.assertEqual(self.sync.call_count, 6)
        self.assert_host_proxy_unchanged()

    def test_proxy_failure_and_invalid_url_do_not_attempt_requests(self):
        self.plugin.init_plugin({"proxy_sites": [10], "re0_route": "cf4"})
        self.sync.side_effect = self.proxy.Re0Error("offline")
        for run in (self.plugin.signin_site, self.plugin.login_site):
            failed = run(self.site(proxy=True))
            self.assertFalse(failed.completed)
            self.assertIn("插件代理不可用", failed.message)
            invalid = run(self.site(url="https://off-list.example/"))
            self.assertFalse(invalid.completed)
            self.assertIn("允许列表", invalid.message)
        self.assertEqual(self.sync.call_count, 2)
        self.request.assert_not_called()
        self.browser.assert_not_called()
        self.assert_host_proxy_unchanged()

    def test_domain_api_uses_same_proxy_path(self):
        self.plugin.init_plugin({"proxy_sites": [10], "re0_route": "cf4"})
        self.indexer.get_indexer.return_value = self.site()
        self.request.return_value.get_res.return_value = SimpleNamespace(text=ATTENDANCE, status_code=200)
        result = self.plugin.signin_by_domain("https://u2.dmhy.org/", self.settings.API_TOKEN)
        self.assertTrue(result.success)
        self.assertEqual(self.request.call_args.kwargs["proxies"], PROXIES)

    def test_thread_and_task_isolation(self):
        self.plugin.init_plugin({"proxy_sites": [10], "re0_route": "cf4"})
        requesting, release, second_started = Event(), Event(), Event()

        def observe(site):
            if site["name"] == "first":
                requesting.set()
                if not release.wait(5):
                    raise AssertionError("proxy request not released")
            return self.sites.resolve_proxies(site.get("proxy"))

        def run_second():
            second_started.set()
            return self.plugin.login_site(self.site())

        with patch.object(self.plugin, "_signin_site", side_effect=observe), \
                patch.object(self.plugin, "_login_site", side_effect=observe), ThreadPoolExecutor(3) as pool:
            first = pool.submit(self.plugin.signin_site, {**self.site(), "name": "first"})
            try:
                self.assertTrue(requesting.wait(5))
                second = pool.submit(run_second)
                self.assertTrue(second_started.wait(5))
                direct = pool.submit(self.plugin.signin_site, self.site(11, "https://other.example/"))
                self.assertIsNone(direct.result(5))
                self.assertEqual(self.sync.call_count, 1)
            finally:
                release.set()
            self.assertEqual(first.result(5), PROXIES)
            self.assertEqual(second.result(5), PROXIES)
            self.assertEqual(self.sync.call_count, 2)

        async def in_context(enabled):
            with self.sites.proxy_override(enabled):
                await asyncio.sleep(0)
                return self.sites.resolve_proxies(False)

        async def check_tasks():
            return await asyncio.gather(in_context(True), in_context(False))

        self.assertEqual(asyncio.run(check_tasks()), [PROXIES, None])
        self.assert_host_proxy_unchanged()


class MihomoRuleTest(OfflineTestCase):
    def setUp(self):
        super().setUp()
        self.file = self.directory / re0_proxy.CONFIG
        self.original = {"proxies": [dict(NODE, name="Default")],
                         "proxy-groups": [{"name": "RE0", "proxies": ["Default"]}],
                         "rules": ["DOMAIN,re0.me,RE0", "MATCH,REJECT"],
                         "bind-address": "127.0.0.1", "allow-lan": False}
        self.file.write_bytes(json.dumps(self.original).encode())
        self.controller = self.enter_context(patch.object(re0_proxy, "_control"))
        if os.name != "posix":
            self.enter_context(patch.object(re0_proxy, "save_private", side_effect=Path.write_bytes))

    def test_sync_strict_rules_preserves_settings_and_only_reloads_changes(self):
        domains = ["U2.DMHY.ORG", "u2.dmhy.org.", "tracker.example", "a.example/path", "a.example:443",
                   "a.example,REJECT", "*.example", "192.168.1.1", "nas.internal", "re0.me\n", None]
        re0_proxy.sync_and_select(self.directory, "cf4", domains)
        config = re0_proxy.read_config(self.directory)
        self.assertEqual(config, {**self.original, "rules": ["DOMAIN,u2.dmhy.org,RE0", "DOMAIN,tracker.example,RE0",
                                                               "MATCH,REJECT"]})
        self.assertEqual(self.controller.call_args_list, [
            call(self.directory, "/configs?force=true", {"payload": json.dumps(config)}),
            call(self.directory, "/proxies/RE0", {"name": "Default"}),
        ])
        self.controller.reset_mock()
        re0_proxy.sync_and_select(self.directory, "cf4", domains)
        self.controller.assert_called_once_with(self.directory, "/proxies/RE0", {"name": "Default"})
        self.controller.reset_mock()
        re0_proxy.sync_and_select(self.directory, "direct", [])
        self.assertEqual(re0_proxy.read_config(self.directory)["rules"], ["MATCH,REJECT"])
        self.assertEqual(self.controller.call_count, 1)
        self.assertEqual(self.controller.call_args.args[1], "/configs?force=true")

    def test_write_failure_restores_disk_and_controller_before_node_selection(self):
        original_bytes = self.file.read_bytes()
        failure = (patch.object(os, "replace", side_effect=OSError) if os.name == "posix"
                   else patch.object(re0_proxy, "save_private", side_effect=OSError))
        with failure, self.assertRaisesRegex(re0_proxy.Re0Error, "写入失败"):
            re0_proxy.sync_and_select(self.directory, "cf4", ["tracker.example"])
        self.assertEqual(self.file.read_bytes(), original_bytes)
        self.assertEqual(list(self.directory.iterdir()), [self.file])
        self.assertEqual([item.args[1] for item in self.controller.call_args_list], ["/configs?force=true"] * 2)
        self.assertEqual(json.loads(self.controller.call_args.args[2]["payload"]), self.original)

    def test_rejected_reload_restores_original_and_skips_node_selection(self):
        self.controller.side_effect = [re0_proxy.Re0Error("reload rejected"), None]
        with self.assertRaisesRegex(re0_proxy.Re0Error, "reload rejected"):
            re0_proxy.sync_and_select(self.directory, "cf4", ["tracker.example"])
        self.assertEqual(re0_proxy.read_config(self.directory), self.original)
        self.assertEqual(self.controller.call_count, 2)
        self.assertEqual(json.loads(self.controller.call_args.args[2]["payload"]), self.original)

    def test_merge_keeps_nondefault_rules(self):
        re0_proxy.sync_rules(self.directory, ["tracker.example"])
        re0_proxy.merge(self.directory, json.dumps([NODE]).encode())
        self.assertEqual(re0_proxy.read_config(self.directory)["rules"], ["DOMAIN,tracker.example,RE0", "MATCH,REJECT"])
        re0_proxy.select(self.directory, re0_proxy.node_key(NODE["name"]))
        self.controller.assert_called_with(self.directory, "/proxies/RE0", {"name": NODE["name"]})
        if os.name == "posix":
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
