"""Offline unit tests for PTQQ (ptqq.cc) handler."""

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
    "app.plugins.autosignin.sites.ptqq",
]
_SAVED = {}
_ADDED_ROOT = False
ptqq_mod = None
sites_mod = None

UNSIGNED_HTML = """
<html><body>
<form method="post" action="/logout"><input type="hidden" name="_csrf" value="logout-csrf"/></form>
<a href="/me/security">账号安全</a>
<div class="card sign-card" id="sign">
  <h2>每日签到</h2>
  <form method="post" action="/me/sign">
    <input type="hidden" name="_csrf" value="sign-csrf-token"/>
    <button type="submit">立即签到</button>
  </form>
</div>
</body></html>
"""

SIGNED_HTML = """
<html><body>
<form method="post" action="/logout"><input type="hidden" name="_csrf" value="logout-csrf"/></form>
<a href="/me/security">账号安全</a>
<div class="card sign-card" id="sign">
  <h2>每日签到</h2>
  <span class="badge ok">今日已签到</span>
</div>
</body></html>
"""

HIDDEN_SIGNED_HTML = """
<html><body>
<form method="post" action="/logout"><input type="hidden" name="_csrf" value="logout-csrf"/></form>
<a href="/me/security">账号安全</a>
<div class="card sign-card" id="sign">
  <div style="display:none"><span class="badge ok">今日已签到</span></div>
</div>
</body></html>
"""


class FakeResp:
    def __init__(self, status_code, text="", headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}


class FakeSession:
    queue = []
    calls = []

    def __init__(self):
        self.headers = {}
        self.proxies = {}
        self.trust_env = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, timeout=None, allow_redirects=True):
        FakeSession.calls.append(("GET", url, allow_redirects, dict(self.proxies), None))
        return FakeSession.queue.pop(0)

    def post(self, url, data=None, headers=None, timeout=None, allow_redirects=True):
        FakeSession.calls.append(("POST", url, allow_redirects, dict(self.proxies), dict(data or {})))
        return FakeSession.queue.pop(0)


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
    global _ADDED_ROOT, ptqq_mod, sites_mod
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
    import app.plugins.autosignin.sites.ptqq as _ptqq_mod
    ptqq_mod = _ptqq_mod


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


class PTQQHandlerTest(unittest.TestCase):
    def setUp(self):
        FakeSession.queue = []
        FakeSession.calls = []
        self._orig_session = ptqq_mod.requests.Session
        ptqq_mod.requests.Session = FakeSession
        self.site_info = {"name": "PTQQ", "url": "https://ptqq.cc/", "cookie": "pt_sess=fake", "ua": "UA", "proxy": 0, "timeout": 15}

    def tearDown(self):
        ptqq_mod.requests.Session = self._orig_session

    def test_already_signed_skips_post(self):
        FakeSession.queue = [FakeResp(200, SIGNED_HTML)]
        ok, msg = ptqq_mod.PTQQ().signin(self.site_info)
        self.assertTrue(ok)
        self.assertEqual(msg, "今日已签到")
        self.assertEqual([c[0] for c in FakeSession.calls], ["GET"])
        self.assertFalse(FakeSession.calls[0][2])

    def test_hidden_signed_badge_is_not_trusted(self):
        FakeSession.queue = [FakeResp(200, HIDDEN_SIGNED_HTML)]
        ok, msg = ptqq_mod.PTQQ().signin(self.site_info)
        self.assertFalse(ok)
        self.assertIn("CSRF", msg)
        self.assertEqual([c[0] for c in FakeSession.calls], ["GET"])

    def test_unsigned_submits_csrf_and_confirms_after_303(self):
        FakeSession.queue = [
            FakeResp(200, UNSIGNED_HTML),
            FakeResp(303, "", headers={"Location": "/me"}),
            FakeResp(200, SIGNED_HTML),
        ]
        ok, msg = ptqq_mod.PTQQ().signin(self.site_info)
        self.assertTrue(ok)
        self.assertEqual(msg, "签到成功")
        self.assertEqual([c[0] for c in FakeSession.calls], ["GET", "POST", "GET"])
        self.assertEqual(FakeSession.calls[1][1], "https://ptqq.cc/me/sign")
        self.assertEqual(FakeSession.calls[1][4], {"_csrf": "sign-csrf-token"})
        self.assertFalse(FakeSession.calls[1][2])

    def test_unsigned_post_200_without_badge_fails(self):
        FakeSession.queue = [FakeResp(200, UNSIGNED_HTML), FakeResp(200, UNSIGNED_HTML)]
        ok, msg = ptqq_mod.PTQQ().signin(self.site_info)
        self.assertFalse(ok)
        self.assertIn("未确认", msg)

    def test_redirect_and_errors_do_not_report_success(self):
        FakeSession.queue = [FakeResp(302, "", headers={"Location": "/login"})]
        ok, msg = ptqq_mod.PTQQ().signin(self.site_info)
        self.assertFalse(ok)
        self.assertIn("Cookie 已失效", msg)

        FakeSession.queue = [FakeResp(403, "Just a moment", headers={"cf-mitigated": "challenge"})]
        ok, msg = ptqq_mod.PTQQ().signin(self.site_info)
        self.assertFalse(ok)
        self.assertIn("Cloudflare", msg)

        FakeSession.queue = [FakeResp(429, "Too Many Requests")]
        ok, msg = ptqq_mod.PTQQ().signin(self.site_info)
        self.assertFalse(ok)
        self.assertIn("频率受限", msg)

    def test_login_and_proxy_override(self):
        FakeSession.queue = [FakeResp(200, UNSIGNED_HTML)]
        with sites_mod.proxy_override(True):
            ok, msg = ptqq_mod.PTQQ().login(self.site_info)
        self.assertTrue(ok)
        self.assertEqual(msg, "模拟登录成功")
        self.assertEqual(FakeSession.calls[0][3]["https"], "http://127.0.0.1:17891")

    def test_match_and_signin_is_login_flag(self):
        self.assertTrue(ptqq_mod.PTQQ.match("https://ptqq.cc/"))
        self.assertTrue(ptqq_mod.PTQQ.match("https://ptqq.cc/me"))
        self.assertTrue(ptqq_mod.PTQQ.signin_is_login)
