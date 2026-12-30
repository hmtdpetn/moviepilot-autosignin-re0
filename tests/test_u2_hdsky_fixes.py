"""Targeted offline tests for u2.py already-signed check and hdsky.py accurate error reporting."""

import datetime
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent / "plugins.v3"

# Minimal stubs for MoviePilot SDK modules used by u2.py and hdsky.py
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
    "app.adapters.external",
    "app.adapters.external.ocr",
    "app.plugins",
    "app.plugins.autosignin",
    "app.plugins.autosignin.result",
    "app.plugins.autosignin.re0",
    "app.plugins.autosignin.re0_proxy",
    "app.plugins.autosignin.sites",
    "app.plugins.autosignin.sites.u2",
    "app.plugins.autosignin.sites.hdsky",
]
_SAVED_MODULES = {}
_ADDED_ROOT = False
U2 = None
HDSky = None

def _ensure_mod(name, **attrs):
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    for k, v in attrs.items():
        setattr(mod, k, v)
    return mod

class FakeLogger:
    def info(self, *a, **kw): pass
    def warn(self, *a, **kw): pass
    def error(self, *a, **kw): pass
    def debug(self, *a, **kw): pass

class FakeSettings:
    PROXY = None
    PROXY_SERVER = None

class FakeSiteUtils:
    @staticmethod
    def is_logged_in(html): return "logout.php" in (html or "")

class FakeStringUtils:
    @staticmethod
    def url_equal(a, b): return (b or "") in (a or "")

class FakeResp:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text

class FakeRequestUtils:
    queue = []
    calls = []
    def __init__(self, **kw):
        self.kw = kw
    def post_res(self, url, data=None, **kw):
        FakeRequestUtils.calls.append(("POST", url, self.kw.get("timeout"), self.kw.get("proxies")))
        return FakeRequestUtils.queue.pop(0) if FakeRequestUtils.queue else None
    def get_res(self, url, **kw):
        FakeRequestUtils.calls.append(("GET", url, self.kw.get("timeout"), self.kw.get("proxies")))
        return FakeRequestUtils.queue.pop(0) if FakeRequestUtils.queue else None

class FakeOcr:
    value = "123456"
    def get_captcha_text(self, **kw): return FakeOcr.value

class FakePlaywright:
    pass

def setUpModule():
    global _ADDED_ROOT, U2, HDSky
    import importlib.util
    for name in _STUB_NAMES:
        _SAVED_MODULES[name] = sys.modules.get(name)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
        _ADDED_ROOT = True
    _ensure_mod("ruamel")
    _ensure_mod("ruamel.yaml", CommentedMap=dict, YAML=object)
    _ensure_mod("ruamel.yaml.error", YAMLError=Exception)
    _ensure_mod("chardet", detect=lambda b: {"encoding": "utf-8"})
    _ensure_mod("app")
    _ensure_mod("app.sdk")
    _ensure_mod("app.sdk.config", settings=FakeSettings())
    _ensure_mod("app.sdk.logging", logger=FakeLogger())
    _ensure_mod("app.sdk.network", RequestUtils=FakeRequestUtils, SiteUtils=FakeSiteUtils)
    _ensure_mod("app.sdk.utilities", StringUtils=FakeStringUtils)
    _ensure_mod("app.adapters")
    _ensure_mod("app.adapters.network")
    _ensure_mod("app.adapters.network.browser", PlaywrightHelper=FakePlaywright)
    _ensure_mod("app.adapters.external")
    _ensure_mod("app.adapters.external.ocr", OcrHelper=FakeOcr)
    _ensure_mod("app.plugins")
    _ensure_mod("app.plugins.autosignin", __path__=[str(ROOT / "autosignin")])
    spec = importlib.util.spec_from_file_location(
        "app.plugins.autosignin.sites",
        ROOT / "autosignin/sites/__init__.py",
        submodule_search_locations=[str(ROOT / "autosignin/sites")],
    )
    sites_mod = importlib.util.module_from_spec(spec)
    sys.modules["app.plugins.autosignin.sites"] = sites_mod
    spec.loader.exec_module(sites_mod)
    from app.plugins.autosignin.sites.u2 import U2 as _U2
    from app.plugins.autosignin.sites.hdsky import HDSky as _HDSky
    U2 = _U2
    HDSky = _HDSky


def tearDownModule():
    global _ADDED_ROOT
    for name, prev in _SAVED_MODULES.items():
        if prev is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = prev
    _SAVED_MODULES.clear()
    if _ADDED_ROOT and str(ROOT) in sys.path:
        sys.path.remove(str(ROOT))
        _ADDED_ROOT = False

class FixTests(unittest.TestCase):
    def setUp(self):
        FakeRequestUtils.queue = []
        FakeRequestUtils.calls = []
        FakeOcr.value = "123456"

    def test_u2_signed_page_with_history_date_form_is_already_signed(self):
        html = '''
        <html><body>
        <a href="logout.php">退出</a>
        [<a href="showup.php">已签到</a>]
        <p>如问题已经过期或出现其他错误，则视为签到失败而非回答错误。</p>
        <form action="showup.php"><input type="date" name="date"><input type="submit"></form>
        </body></html>
        '''
        self.assertTrue(U2._has_signed_state(html))
        hidden = '<html><body><a href="logout.php">退出</a><div style="display:none"><a href="showup.php">已签到</a></div></body></html>'
        self.assertFalse(U2._has_signed_state(hidden))

    def test_u2_unsigned_page_with_action_show_form_is_not_signed(self):
        html = '''
        <html><body>
        <a href="logout.php">退出</a>
        <a href="showup.php">已签到</a>
        <form action="showup.php?action=show"><input name="req" value="abc"></form>
        </body></html>
        '''
        self.assertFalse(U2._has_signed_state(html))

    def test_hdsky_timeout_reports_timeout_and_passes_timeout(self):
        FakeRequestUtils.queue = [FakeResp(200, json.dumps({"success": True, "code": "abc"})), None]
        with patch.object(HDSky, "get_page_source", return_value="<html><body>首页未签到</body></html>"):
            ok, msg = HDSky().signin({"name": "天空", "cookie": "a=b", "timeout": 18, "url": "https://hdsky.me/"})
        self.assertFalse(ok)
        self.assertIn("超时或无响应", msg)
        self.assertNotIn("未获取到验证码", msg)
        self.assertEqual(FakeRequestUtils.calls[1][2], 18)

    def test_hdsky_http_error_and_other_message_and_ocr_fail(self):
        FakeRequestUtils.queue = [FakeResp(200, json.dumps({"success": True, "code": "abc"})), FakeResp(502, "bad gw")]
        with patch.object(HDSky, "get_page_source", return_value="<html><body>首页</body></html>"):
            ok, msg = HDSky().signin({"name": "天空", "cookie": "a=b", "timeout": 20, "url": "https://hdsky.me/"})
        self.assertEqual((ok, msg), (False, "签到失败：签到接口返回 HTTP 502"))

        FakeRequestUtils.queue = [FakeResp(200, json.dumps({"success": True, "code": "abc"})), FakeResp(200, json.dumps({"success": False, "message": "too_frequent"}))]
        with patch.object(HDSky, "get_page_source", return_value="<html><body>首页</body></html>"):
            ok, msg = HDSky().signin({"name": "天空", "cookie": "a=b", "timeout": 20, "url": "https://hdsky.me/"})
        self.assertEqual((ok, msg), (False, "签到失败：too_frequent"))

        FakeRequestUtils.queue = [FakeResp(200, json.dumps({"success": True, "code": "abc"}))]
        FakeOcr.value = ""
        with patch.object(HDSky, "get_page_source", return_value="<html><body>首页</body></html>"), patch("app.plugins.autosignin.sites.hdsky.time.sleep"):
            ok, msg = HDSky().signin({"name": "天空", "cookie": "a=b", "timeout": 20, "url": "https://hdsky.me/"})
        self.assertEqual((ok, msg), (False, "签到失败：验证码识别失败"))

    def test_hdsky_success_and_image_hash_loop_terminates_on_none(self):
        FakeRequestUtils.queue = [FakeResp(200, json.dumps({"success": True, "code": "abc"})), FakeResp(200, json.dumps({"success": True}))]
        with patch.object(HDSky, "get_page_source", return_value="<html><body>首页</body></html>"):
            ok, msg = HDSky().signin({"name": "天空", "cookie": "a=b", "timeout": 20, "url": "https://hdsky.me/"})
        self.assertEqual((ok, msg), (True, "签到成功"))

        FakeRequestUtils.queue = []
        FakeRequestUtils.calls.clear()
        with patch.object(HDSky, "get_page_source", return_value="<html><body>首页</body></html>"), patch("app.plugins.autosignin.sites.hdsky.time.sleep"):
            ok, msg = HDSky().signin({"name": "天空", "cookie": "a=b", "timeout": 20, "url": "https://hdsky.me/"})
        self.assertEqual((ok, msg), (False, "签到失败：未获取到验证码"))
        self.assertEqual(len(FakeRequestUtils.calls), 4)

if __name__ == "__main__":
    unittest.main(verbosity=2)
