"""Re0 browser-Cookie validation and ordinary daily sign-in."""

import base64
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from threading import Lock
from time import monotonic

import requests


ORIGIN = "https://re0.me"
CF4_PROXY = "http://127.0.0.1:17891"
COOKIE_LIMIT = 16_384
COOKIE_NAME = "re0-checkin.cookie"
COOKIE_FIELDS = {"token", "refresh_token", "csrf_access_token", "hdh_uid", "hdh_locale"}
COOKIE_VALUE = re.compile(r"[\x21\x23-\x2B\x2D-\x3A\x3C-\x5B\x5D-\x7E]+")
CHUNK = re.compile(r"/_next/static/chunks/app/(?:\(app\)|%28app%29)/layout-[\w-]+\.js")
ACTION = re.compile(r'createServerReference\)\("([0-9a-f]{40,64})"[^;]{0,300}?"checkIn"', re.S)
FLIGHT_FRAME = re.compile(r"<script(?:\s[^>]*)?>\s*self\.__next_f\.push\(\s*")
CURRENT_USER = re.compile(r'(?<!\\)"currentUser"\s*:\s*(?=\{)')
FLIGHT_ROW = re.compile(r"^([0-9a-f]+):\s*(.*)$")
ACTION_REFERENCE = re.compile(r"\$@([0-9a-f]+)")
ALREADY_CODES = {"ALREADY_CHECKED_IN", "CHECKIN_ALREADY_COMPLETED"}
ALREADY_MESSAGE = re.compile(r"(?:(?:今日|今天)\s*)?已(?:经)?签到(?:过)?|(?:今日|今天)已签过|already checked in", re.I)
REWARD_MESSAGE = re.compile(r"(?:获得了?|奖励|\+)\s*([0-9]{1,6})\s*(?:点)?\s*积分")
ROUTER_STATE = "%5B%22%22%2C%7B%22children%22%3A%5B%22(app)%22%2C%7B%22children%22%3A%5B%22__PAGE__%22%2C%7B%7D%2Cnull%2Cnull%5D%7D%2Cnull%2Cnull%5D%7D%2Cnull%2Cnull%2Ctrue%5D"
_access_lock = Lock()
_last_request = float("-inf")


class Re0Error(Exception):
    """A message that can safely be returned to the user."""


def parse_cookie(header: str) -> dict[str, str]:
    if not isinstance(header, str) or len(header) > COOKIE_LIMIT or not header.isascii():
        raise Re0Error("请输入从 Re0 浏览器请求复制的完整 Cookie。")
    header = header.strip(" ")
    if header.lower().startswith("cookie:"):
        header = header[7:].lstrip(" ")
    if not header or any(ord(char) < 32 or ord(char) == 127 for char in header):
        raise Re0Error("Cookie 必须是单行文本。")
    values = {}
    for part in header.split(";"):
        name, sep, value = part.strip().partition("=")
        if name not in COOKIE_FIELDS:
            continue
        if not sep or not COOKIE_VALUE.fullmatch(value) or name in values:
            raise Re0Error("Cookie 含无效或重复的登录字段。")
        values[name] = value
    if "token" not in values:
        raise Re0Error("Cookie 缺少 Re0 的 token，请复制整条 Cookie 请求头。")
    return values


def load_cookie(path: Path) -> str:
    if path.parent.is_symlink():
        raise Re0Error("Re0 Cookie 数据目录不可用。")
    windows = os.name == "nt"
    original = path.lstat() if windows else None
    if windows and not stat.S_ISREG(original.st_mode):
        raise Re0Error("Re0 Cookie 文件权限异常。")
    flags = os.O_RDONLY | (os.O_BINARY if windows else os.O_NOFOLLOW | os.O_NONBLOCK)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stored:
        info = os.fstat(stored.fileno())
        if (not stat.S_ISREG(info.st_mode)
                or (windows and not os.path.samestat(original, info))
                or (not windows and stat.S_IMODE(info.st_mode) != 0o600)):
            raise Re0Error("Re0 Cookie 文件权限异常。")
        if info.st_size > COOKIE_LIMIT:
            raise Re0Error("Re0 Cookie 文件长度异常。")
        return stored.read(COOKIE_LIMIT + 1).decode("ascii")


def save_cookie(path: Path, values: dict[str, str]) -> None:
    content = "; ".join(f"{name}={value}" for name, value in values.items())
    save_private(path, content.encode("ascii"))


def save_private(path: Path, content: bytes) -> None:
    if path.parent.is_symlink() or path.is_symlink():
        raise Re0Error("Re0 数据目录不可用。")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".re0-", delete=False)
    staged = Path(temp.name)
    try:
        with temp:
            if os.name != "nt":
                os.fchmod(temp.fileno(), 0o600)
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _user_id(value):
    if type(value) is int and value > 0:
        return str(value)
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value):
        return value
    return None


def _cookie_subject(token: str) -> str:
    # The unverified claim is only used to match the identity returned by Re0.
    try:
        _, encoded, _ = token.split(".")
        claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    except (ValueError, RecursionError):
        raise Re0Error("Cookie 中的 Re0 登录令牌格式无效，请复制首页请求的完整 Cookie。") from None
    account_id = _user_id(claims.get("user_id")) if isinstance(claims, dict) else None
    if not account_id:
        raise Re0Error("Cookie 中缺少 Re0 账号标识，请复制首页请求的完整 Cookie。")
    return account_id


def _current_user(page: str, expected_id: str) -> dict:
    decoder = json.JSONDecoder()
    fragments = []
    for match in FLIGHT_FRAME.finditer(page):
        try:
            frame, _ = decoder.raw_decode(page, match.end())
        except ValueError:
            continue
        if (isinstance(frame, list) and len(frame) == 2
                and frame[0] == 1 and isinstance(frame[1], str)):
            fragments.append(frame[1])

    flight = "".join(fragments)
    for match in CURRENT_USER.finditer(flight):
        try:
            user, _ = decoder.raw_decode(flight, match.end())
        except ValueError:
            continue
        if _user_id(user.get("id")) == expected_id:
            return user
    raise Re0Error("Re0 返回的页面没有确认此 Cookie 对应的登录账号。请确认浏览器仍处于登录状态。")


def _read(session: requests.Session, method: str, path: str, **kwargs) -> str:
    if path != "/" and (method != "GET" or not CHUNK.fullmatch(path)):
        raise Re0Error("Re0 请求路径无效。")
    try:
        with session.request(method, ORIGIN + path, timeout=(5, 8),
                             allow_redirects=False, stream=True, **kwargs) as response:
            if response.status_code == 429:
                raise Re0Error("Re0 限制了访问频率，请稍后再试。")
            if response.status_code in (401, 403):
                raise Re0Error("Re0 拒绝了这次请求。请在浏览器确认登录状态。")
            if 300 <= response.status_code < 400:
                raise Re0Error("Re0 返回了跳转。请在浏览器确认登录状态。")
            if response.status_code != 200:
                raise Re0Error("Re0 暂时无法正常响应。")
            limit = 2 * 1024 * 1024
            body = bytearray()
            deadline = monotonic() + 15
            for chunk in response.iter_content(32 * 1024):
                body.extend(chunk)
                if len(body) > limit or monotonic() > deadline:
                    raise Re0Error("Re0 响应超过读取上限。")
            page = body.decode("utf-8", errors="replace")
    except requests.RequestException:
        raise Re0Error("MP 无法连接 Re0，请检查网络后再试。") from None
    if "cf-chl-widget" in page or "challenge-platform" in page:
        raise Re0Error("Re0 要求浏览器安全验证。")
    return page


def _action_result(text: str) -> dict:
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    if isinstance(value, dict):
        return value

    rows = {}
    for line in text.splitlines():
        match = FLIGHT_ROW.fullmatch(line)
        if match:
            try:
                rows[match[1]] = json.loads(match[2])
            except ValueError:
                continue

    root = rows.get("0")
    if isinstance(root, dict) and "a" in root:
        action = root["a"]
        if isinstance(action, str):
            reference = ACTION_REFERENCE.fullmatch(action)
            action = rows.get(reference[1]) if reference else None
        return action if isinstance(action, dict) else {}

    # Older response streams can contain a single business record without a root pointer.
    indicators = {"success", "response", "error", "checked_in", "already_checked_in"}
    direct = [row for row in rows.values() if isinstance(row, dict) and (
        indicators & row.keys() or (
            isinstance(row.get("data"), dict) and indicators & row["data"].keys()
        )
    )]
    return direct[0] if len(direct) == 1 else {}


def _result(text: str) -> str:
    payload = _action_result(text)
    envelope = payload
    if isinstance(payload.get("response"), dict):
        payload = payload["response"]
    data = payload.get("data")
    error = payload.get("error")
    sources = [source for source in (payload, data, error, envelope)
               if isinstance(source, dict)]
    messages = [source[key] for source in sources
                for key in ("message", "detail", "description", "error")
                if isinstance(source.get(key), str)]
    already = any(
        source.get("already_checked_in") is True or any(
            isinstance(source.get(key), str) and source[key].strip().upper() in ALREADY_CODES
            for key in ("code", "error_code")
        ) for source in sources
    )
    if already or any(ALREADY_MESSAGE.search(message) for message in messages):
        return "今日已签到"
    if (any(source.get("success") is False or source.get("error") for source in sources)
            or any(any(word in message for word in ("签到失败", "未签到成功", "尚未签到"))
                   for message in messages)):
        raise Re0Error("Re0 返回签到失败，请在站点查看。")
    if any(source.get("checked_in") is False for source in sources):
        raise Re0Error("Re0 未确认签到结果，请在站点查看。")
    if not (any(source.get("success") is True or source.get("checked_in") is True for source in sources)
            or any("签到成功" in message for message in messages)):
        raise Re0Error("Re0 未确认签到结果，请在站点查看。")

    for source in sources:
        for key in ("signin_points", "points_change", "reward_points", "points_gained"):
            amount = source.get(key)
            if type(amount) is int and amount > 0:
                return f"签到成功，获得 {amount} 积分"
    for message in messages:
        found = REWARD_MESSAGE.search(message)
        if found:
            return f"签到成功，获得 {int(found[1])} 积分"
    return "签到成功"


def _session(route: str) -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    if route != "direct":
        session.proxies["https://re0.me"] = CF4_PROXY
    return session


def access(values: dict[str, str], *, checkin: bool = False, route: str = "direct") -> str:
    global _last_request
    account_id = _cookie_subject(values.get("token", ""))
    if not _access_lock.acquire(blocking=False):
        raise Re0Error("正在访问 Re0，请稍后再试。")
    try:
        now = monotonic()
        if now - _last_request < 60:
            raise Re0Error("请间隔至少 1 分钟再验证 Cookie。")
        _last_request = now
        with _session(route) as session:
            session.headers.update({"User-Agent": "Mozilla/5.0",
                                    "Cache-Control": "no-cache", "Pragma": "no-cache"})
            for name, value in values.items():
                session.cookies.set(name, value, domain="re0.me", path="/", secure=True)
            page = _read(session, "GET", "/")
            user = _current_user(page, account_id)
            if not checkin:
                return "登录状态验证通过"
            meta = user.get("user_meta")
            if isinstance(meta, dict) and meta.get("checked_in_today") is True:
                return "今日已签到"
            paths = list(dict.fromkeys(CHUNK.findall(page.replace(r"\/", "/"))))
            # Public JavaScript does not need the account Cookie.
            with _session(route) as public:
                for path in paths[:2]:
                    match = ACTION.search(_read(public, "GET", path))
                    if match:
                        result = _read(session, "POST", "/", data="[false]", headers={
                            "Accept": "text/x-component",
                            "Content-Type": "text/plain;charset=UTF-8",
                            "Next-Action": match.group(1),
                            "Next-Router-State-Tree": ROUTER_STATE,
                            "Origin": ORIGIN,
                            "Referer": ORIGIN + "/",
                        })
                        return _result(result)
            raise Re0Error("Re0 页面未提供可识别的签到入口。")
    finally:
        _access_lock.release()
