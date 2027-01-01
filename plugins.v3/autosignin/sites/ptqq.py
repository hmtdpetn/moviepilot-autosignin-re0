"""PTQQ (ptqq.cc) Go 自研站每日签到与模拟登录处理器。"""

import re
from typing import Optional, Tuple
from urllib.parse import urlsplit

from lxml import etree
import requests
from ruamel.yaml import CommentedMap

from app.sdk.logging import logger
from app.plugins.autosignin.re0 import COOKIE_LIMIT
from app.plugins.autosignin.result import visible_html
from app.plugins.autosignin.sites import _ISiteSigninHandler, resolve_proxies
from app.sdk.utilities import StringUtils


ORIGIN = "https://ptqq.cc"
PROFILE_URL = f"{ORIGIN}/me"
SIGN_URL = f"{ORIGIN}/me/sign"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)


def validate_cookie(header: str) -> str:
    if (not isinstance(header, str) or len(header) > COOKIE_LIMIT
            or not re.fullmatch(r"[\x20-\x7e]+", header)):
        raise ValueError("Invalid PTQQ Cookie header")
    header = header.strip()
    if header.lower().startswith("cookie:"):
        header = header[7:].lstrip()
    if not re.search(r'(?:^|;) *pt_sess=(?:"[^"; ]+"|[^"; ]+) *(?:;|$)', header):
        raise ValueError("Missing PTQQ session Cookie")
    return header


class PTQQ(_ISiteSigninHandler):
    """PTQQ 站点签到处理器：先读取 /me 确认登录态与 #sign 状态，仅未签时提交 /me/sign。"""

    site_url = "ptqq.cc"
    signin_is_login: bool = True

    @classmethod
    def match(cls, url: str) -> bool:
        return bool(StringUtils.url_equal(url, cls.site_url))

    @staticmethod
    def _parse_doc(html_text: str):
        if not html_text:
            return None
        return etree.HTML(visible_html(html_text))

    @staticmethod
    def _extract_csrf_from_html(html_text: str) -> Optional[str]:
        """从原始 HTML 的 #sign 表单提取隐藏 _csrf（visible_html 会过滤隐藏字段）。"""
        if not html_text:
            return None
        raw_doc = etree.HTML(html_text)
        if raw_doc is None:
            return None
        values = raw_doc.xpath(
            '//div[@id="sign"]//form[@action="/me/sign"]//input[@name="_csrf"]/@value'
        )
        if not values:
            return None
        token = str(values[0] or "").strip()
        return token or None

    @staticmethod
    def _is_logged_in(doc) -> bool:
        if doc is None:
            return False
        if doc.xpath('//input[@type="password"]'):
            return False
        if doc.xpath('//form[contains(translate(@action,"LOGIN","login"),"/login")]'):
            return False
        has_account_marker = bool(
            doc.xpath('//form[@action="/logout"] | //a[@href="/me/security"]')
        )
        has_sign_card = bool(doc.xpath('//div[@id="sign"]'))
        return has_account_marker and has_sign_card

    @staticmethod
    def _is_already_signed(doc) -> bool:
        if doc is None:
            return False
        cards = doc.xpath('//div[@id="sign"]')
        if not cards:
            return False
        card = cards[0]
        if card.xpath('.//form[@action="/me/sign"]'):
            return False
        for badge in card.xpath('.//span[contains(@class,"badge") and contains(@class,"ok")]'):
            text = "".join(badge.itertext()).strip()
            if "今日已签到" in text or "已签到" in text or "signed in" in text.lower():
                return True
        return False

    @staticmethod
    def _is_me_redirect(location: str) -> bool:
        if not location:
            return False
        parsed = urlsplit(location)
        if parsed.scheme and (parsed.scheme != "https" or (parsed.hostname or "").lower() != "ptqq.cc"):
            return False
        path = parsed.path or ""
        return path == "/me" or path.startswith("/me?") or path == "/me/"

    @staticmethod
    def _is_cf_challenge(res) -> bool:
        if res is None:
            return False
        if (res.headers.get("cf-mitigated") or "").lower() == "challenge":
            return True
        text = (res.text or "")[:4000].lower()
        return "cf-chl-" in text or "just a moment" in text

    @staticmethod
    def _http_error(action: str, res) -> Tuple[bool, str]:
        if res.status_code in (301, 302, 303, 307, 308):
            return False, f"{action}失败，Cookie 已失效（跳转到登录页）"
        if res.status_code in (401, 403):
            if PTQQ._is_cf_challenge(res):
                return False, f"{action}失败，触发 Cloudflare 验证"
            return False, f"{action}失败，Cookie 已失效或无权限（HTTP {res.status_code}）"
        if res.status_code == 429:
            return False, f"{action}失败，访问频率受限（HTTP 429）"
        if res.status_code >= 500:
            return False, f"{action}失败，站点服务异常（HTTP {res.status_code}）"
        return False, f"{action}失败，状态码：{res.status_code}"

    @staticmethod
    def _build_session(site_info: CommentedMap) -> requests.Session:
        session = requests.Session()
        session.trust_env = False
        session.headers.update({
            "User-Agent": str(site_info.get("ua") or "").strip() or DEFAULT_UA,
            "Cookie": str(site_info.get("cookie") or "").strip(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })
        proxies = resolve_proxies(site_info.get("proxy"))
        if proxies:
            session.proxies.update(proxies)
        return session

    def _fetch_profile(self, session: requests.Session, timeout: int, action: str):
        try:
            res = session.get(PROFILE_URL, timeout=timeout, allow_redirects=False)
        except requests.Timeout:
            return None, None, f"{action}失败，请求超时"
        except requests.RequestException as exc:
            return None, None, f"{action}失败，网络连接异常（{type(exc).__name__}）"
        if res.status_code != 200:
            _, msg = self._http_error(action, res)
            return None, None, msg
        if self._is_cf_challenge(res):
            return None, None, f"{action}失败，触发 Cloudflare 验证"
        doc = self._parse_doc(res.text)
        if not self._is_logged_in(doc):
            return None, None, f"{action}失败，未识别到登录状态或 Cookie 已失效"
        return doc, res.text, None

    def signin(self, site_info: CommentedMap) -> Tuple[bool, str]:
        site = site_info.get("name") or "PTQQ"
        cookie = str(site_info.get("cookie") or "").strip()
        if not cookie:
            logger.error(f"{site} 签到失败，未配置 Cookie")
            return False, "签到失败，未配置 Cookie"
        timeout = int(site_info.get("timeout") or 20)

        with self._build_session(site_info) as session:
            doc, raw_html, err = self._fetch_profile(session, timeout, "签到")
            if err:
                logger.error(f"{site} {err}")
                return False, err

            if self._is_already_signed(doc):
                logger.info(f"{site} 今日已签到")
                return True, "今日已签到"

            csrf = self._extract_csrf_from_html(raw_html)
            if not csrf:
                logger.error(f"{site} 签到失败，未找到签到表单或 CSRF 令牌")
                return False, "签到失败，未找到签到表单或 CSRF 令牌"

            try:
                post_res = session.post(
                    SIGN_URL,
                    data={"_csrf": csrf},
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Origin": ORIGIN,
                        "Referer": PROFILE_URL,
                    },
                    timeout=timeout,
                    allow_redirects=False,
                )
            except requests.Timeout:
                logger.error(f"{site} 签到失败，提交签到请求超时")
                return False, "签到失败，提交签到请求超时"
            except requests.RequestException as exc:
                logger.error(f"{site} 签到失败，提交签到连接异常（{type(exc).__name__}）")
                return False, f"签到失败，提交签到连接异常（{type(exc).__name__}）"

            if post_res.status_code in (301, 302, 303, 307, 308):
                location = post_res.headers.get("Location") or ""
                if not self._is_me_redirect(location):
                    logger.error(f"{site} 签到失败，提交后跳转到非预期地址")
                    return False, "签到失败，提交后跳转到非预期地址"
                after_doc, _, after_err = self._fetch_profile(session, timeout, "签到")
                if after_err:
                    logger.error(f"{site} {after_err}")
                    return False, after_err
                if self._is_already_signed(after_doc):
                    logger.info(f"{site} 签到成功")
                    return True, "签到成功"
                logger.error(f"{site} 签到失败，提交后未确认到今日已签到状态")
                return False, "签到失败，提交后未确认到今日已签到状态"

            if post_res.status_code == 200:
                if self._is_cf_challenge(post_res):
                    logger.error(f"{site} 签到失败，触发 Cloudflare 验证")
                    return False, "签到失败，触发 Cloudflare 验证"
                after_doc = self._parse_doc(post_res.text)
                if self._is_logged_in(after_doc) and self._is_already_signed(after_doc):
                    logger.info(f"{site} 签到成功")
                    return True, "签到成功"
                logger.error(f"{site} 签到失败，返回 HTTP 200 但未确认到今日已签到状态")
                return False, "签到失败，未确认到今日已签到状态"

            _, msg = self._http_error("签到", post_res)
            logger.error(f"{site} {msg}")
            return False, msg

    def login(self, site_info: CommentedMap) -> Tuple[bool, str]:
        site = site_info.get("name") or "PTQQ"
        cookie = str(site_info.get("cookie") or "").strip()
        if not cookie:
            logger.error(f"{site} 模拟登录失败，未配置 Cookie")
            return False, "模拟登录失败，未配置 Cookie"
        timeout = int(site_info.get("timeout") or 20)

        with self._build_session(site_info) as session:
            _, _, err = self._fetch_profile(session, timeout, "模拟登录")
            if err:
                logger.error(f"{site} {err}")
                return False, err
            logger.info(f"{site} 模拟登录成功")
            return True, "模拟登录成功"
