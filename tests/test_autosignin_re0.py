"""Offline checks for the isolated Re0 HTTP and credential handling."""

import base64
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch


spec = importlib.util.spec_from_file_location(
    "re0", Path(__file__).resolve().parent.parent / "plugins.v3/autosignin/re0.py",
)
re0 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(re0)

def flight_page(user, *, split=False):
    record = '7:' + json.dumps({"currentUser": user}) + "\n"
    parts = (record[:12], record[12:]) if split else (record,)
    return "".join("<script>self.__next_f.push(" + json.dumps([1, part]) + ")</script>" for part in parts)


TOKEN = "test." + base64.urlsafe_b64encode(b'{"user_id":42}').decode("ascii").rstrip("=") + ".test"
META = {"points": 10, "signin_days_total": 3}
PAGE = flight_page({"id": 42, "user_meta": {**META, "checked_in_today": False}})
PATH = "/_next/static/chunks/app/(app)/layout-test.js"


class Re0Test(unittest.TestCase):
    def setUp(self):
        re0._last_request = float("-inf")

    def test_cookie_allowlist(self):
        header = "Cookie: token=a.b-C_d; refresh_token=-x; extra=ignore; hdh_sa_token=old"
        self.assertEqual(re0.parse_cookie(header), {"token": "a.b-C_d", "refresh_token": "-x"})
        for invalid in ("foo=x", "token=a\r\nx=1", "token=a; token=b", "token=abc\\"):
            with self.assertRaises(re0.Re0Error):
                re0.parse_cookie(invalid)

    def test_read_only_validation_and_throttle(self):
        page = flight_page({"id": 42, "user_meta": META}, split=True)
        with patch.object(re0, "_read", return_value=page) as read:
            self.assertEqual(re0.access({"token": TOKEN}), "登录状态验证通过")
            with self.assertRaisesRegex(re0.Re0Error, "1 分钟"):
                re0.access({"token": TOKEN})
        session, method, path = read.call_args.args
        self.assertFalse(session.trust_env)
        self.assertEqual((method, path), ("GET", "/"))
        self.assertEqual(read.call_count, 1)

    def test_login_requires_current_account_identity(self):
        for page in (flight_page(None), flight_page({"id": 99, "user_meta": META}),
                     '{"currentUser":{"id":42}}', flight_page("$L4")):
            with self.assertRaises(re0.Re0Error):
                re0._current_user(page, "42")
        self.assertEqual(re0._current_user(flight_page({"id": 42}), "42"), {"id": 42})

    def test_malformed_token_does_not_send_request(self):
        with patch.object(re0, "_read") as read:
            with self.assertRaises(re0.Re0Error):
                re0.access({"token": "invalid"})
            read.assert_not_called()

    def test_cf4_only_selects_for_fixed_origin(self):
        from requests.utils import select_proxy

        with re0._session("cf4") as session:
            self.assertFalse(session.trust_env)
            self.assertEqual(select_proxy("https://re0.me/", session.proxies), re0.CF4_PROXY)
            self.assertIsNone(select_proxy("https://example.com/", session.proxies))
            self.assertIsNone(select_proxy("http://re0.me/", session.proxies))
        with re0._session("direct") as session:
            self.assertEqual(session.proxies, {})

    def test_redirect_is_not_followed_and_path_is_limited(self):
        session = MagicMock()
        response = session.request.return_value.__enter__.return_value
        response.status_code = 302
        with self.assertRaises(re0.Re0Error):
            re0._read(session, "GET", "/")
        self.assertEqual(session.request.call_args.args, ("GET", "https://re0.me/"))
        self.assertIs(session.request.call_args.kwargs["allow_redirects"], False)
        with self.assertRaises(re0.Re0Error):
            re0._read(session, "GET", "//external.example")
        self.assertEqual(session.request.call_count, 1)

    def test_single_ordinary_checkin_without_credentials_on_static_files(self):
        script = f'jsx.createServerReference)("{40 * "a"}",x,void 0,"checkIn")'
        result = '1:{"success":true,"data":{"checked_in":true}}'
        with patch.object(re0, "_read", side_effect=[PAGE + PATH, script, result]) as read:
            self.assertEqual(re0.access({"token": TOKEN}, checkin=True), "签到成功")
        script_call = read.call_args_list[1]
        self.assertEqual(script_call.args[1:], ("GET", PATH))
        self.assertFalse(script_call.args[0].cookies)
        self.assertEqual(read.call_args.args[1:], ("POST", "/"))
        self.assertEqual(read.call_args.kwargs["data"], "[false]")

    def test_already_checked_skips_post(self):
        with patch.object(re0, "_read", return_value=PAGE.replace("false", "true")) as read:
            self.assertEqual(re0.access({"token": TOKEN}, checkin=True), "今日已签到")
        self.assertEqual(read.call_count, 1)

    def test_server_action_response_reports_reward(self):
        result = '0:{"a":"$@2","f":["$","other",null,{"success":false}]}\n'
        result += '2:{"response":{"success":true,"data":{"message":"签到成功，获得了 3 点积分","points":81}}}'
        self.assertEqual(re0._result(result), "签到成功，获得 3 积分")
        self.assertEqual(re0._result('1:{"success":true,"data":{"reward_points":2}}'), "签到成功，获得 2 积分")
        self.assertEqual(re0._result('1:{"success":true,"data":{"points":81}}'), "签到成功")

    def test_duplicate_signin_is_not_reported_as_failure(self):
        cases = (
            '0:{"a":"$@1"}\n1:{"error":{"message":"今天已经签到过了"}}',
            '{"response":{"success":false,"error":{"code":"ALREADY_CHECKED_IN"}}}',
            '1:{"data":{"already_checked_in":true}}',
        )
        for payload in cases:
            self.assertEqual(re0._result(payload), "今日已签到")

    def test_only_action_evidence_counts(self):
        for result in (
            '0:{"a":"$@9","f":{"success":true}}',
            '0:{"a":"$@2"}\n1:{"success":true}\n2:{"error":{"message":"签到失败"}}',
            '{"data":{"points":65}}',
            '{"success":true,"data":{"checked_in":false}}',
            '{"response":{"message":"未签到成功"}}',
        ):
            with self.subTest(result=result), self.assertRaises(re0.Re0Error):
                re0._result(result)

    @unittest.skipUnless(re0.os.name == "posix", "production uses a POSIX data directory")
    def test_atomic_cookie_store(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / re0.COOKIE_NAME
            re0.save_cookie(path, {"token": "old"})
            with patch.object(re0.os, "replace", side_effect=OSError):
                with self.assertRaises(OSError):
                    re0.save_cookie(path, {"token": "new"})
            self.assertEqual(re0.load_cookie(path), "token=old")
            self.assertEqual(list(Path(directory).iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
