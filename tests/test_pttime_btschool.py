"""Offline tests for PTTime repeat-sign detection and preserving same-day confirmed sign-in success."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parent.parent / "plugins.v3"

_STUB_NAMES = [
    "ruamel",
    "ruamel.yaml",
    "ruamel.yaml.error",
    "chardet",
    "app",
    "app.sdk",
    "app.sdk.config",
    "app.sdk.logging",
    "app.sdk.network",
    "app.sdk.utilities",
    "app.adapters",
    "app.adapters.network",
    "app.adapters.network.browser",
    "app.plugins",
    "app.plugins.autosignin",
    "app.plugins.autosignin.result",
    "app.plugins.autosignin.re0",
    "app.plugins.autosignin.re0_proxy",
    "app.plugins.autosignin.sites",
    "app.plugins.autosignin.sites.pttime",
]
_SAVED = {}
_ADDED_ROOT = False
pttime_mod = None


class FakeLogger:
    def info(self, *a, **kw): pass
    def warn(self, *a, **kw): pass
    def error(self, *a, **kw): pass
    def debug(self, *a, **kw): pass


class FakeSettings:
    PROXY = None
    PROXY_SERVER = None


class FakeStringUtils:
    @staticmethod
    def url_equal(url, host):
        return host in (url or "")


def _put(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def setUpModule():
    global _ADDED_ROOT, pttime_mod
    for name in _STUB_NAMES:
        _SAVED[name] = sys.modules.get(name)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
        _ADDED_ROOT = True
    _put("ruamel")
    _put("ruamel.yaml", CommentedMap=dict, YAML=object)
    _put("ruamel.yaml.error", YAMLError=Exception)
    _put("chardet", detect=lambda b: {"encoding": "utf-8"})
    _put("app")
    _put("app.sdk")
    _put("app.sdk.config", settings=FakeSettings())
    _put("app.sdk.logging", logger=FakeLogger())
    _put("app.sdk.network", RequestUtils=object, SiteUtils=object)
    _put("app.sdk.utilities", StringUtils=FakeStringUtils)
    _put("app.adapters")
    _put("app.adapters.network")
    _put("app.adapters.network.browser", PlaywrightHelper=object)
    _put("app.plugins")
    _put("app.plugins.autosignin", __path__=[str(ROOT / "autosignin")])
    spec = importlib.util.spec_from_file_location(
        "app.plugins.autosignin.sites",
        ROOT / "autosignin/sites/__init__.py",
        submodule_search_locations=[str(ROOT / "autosignin/sites")],
    )
    sites_mod = importlib.util.module_from_spec(spec)
    sys.modules["app.plugins.autosignin.sites"] = sites_mod
    spec.loader.exec_module(sites_mod)
    import app.plugins.autosignin.sites.pttime as _pttime_mod
    pttime_mod = _pttime_mod


def tearDownModule():
    global _ADDED_ROOT
    for name, prev in _SAVED.items():
        if prev is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = prev
    _SAVED.clear()
    if _ADDED_ROOT and str(ROOT) in sys.path:
        sys.path.remove(str(ROOT))
        _ADDED_ROOT = False


class PTTimeFixTest(unittest.TestCase):
    def _run(self, html_text):
        h = pttime_mod.PTTime()
        h.get_page_source = lambda **kw: html_text
        return h.signin({"name": "PT时间", "url": "https://www.pttime.org/", "cookie": "c=1"})

    def test_first_signin_success(self):
        ok, msg = self._run("<html><body>签到成功</body></html>")
        self.assertTrue(ok)
        self.assertEqual(msg, "签到成功")

    def test_repeat_signin_message_counts_as_already_signed(self):
        ok, msg = self._run("拒绝访问：已签到，无需再签")
        self.assertTrue(ok)
        self.assertEqual(msg, "今日已签到")

    def test_login_page_and_failure_still_fail(self):
        ok, msg = self._run("<html><a href='login.php'>登录</a></html>")
        self.assertFalse(ok)
        self.assertIn("Cookie已失效", msg)

        ok, msg = self._run("<html><body>签到失败，系统维护</body></html>")
        self.assertFalse(ok)
        self.assertEqual(msg, "签到失败")
