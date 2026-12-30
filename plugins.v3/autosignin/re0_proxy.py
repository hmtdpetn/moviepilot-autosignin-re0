"""Manage the domain allowlist and nodes of the private Mihomo instance."""

from hashlib import sha256
from http.client import HTTPConnection, HTTPException
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import socket
from threading import RLock
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .re0 import CF4_PROXY, Re0Error, save_private


MAX_UPLOAD = 2 * 1024 * 1024
MAX_PROFILE = 512 * 1024
MAX_NODES = 100
CONTROL_SOCKET = "control.sock"
CONFIG = "config.json"
LOCK = RLock()
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
DNS_TLD = re.compile(r"[a-z]{2,63}|xn--[a-z0-9-]+")
LOCAL_TLDS = {"arpa", "corp", "home", "internal", "intranet", "lan", "local", "localdomain", "localhost", "private"}
PROTOCOL_FIELDS = {
    "vless": {"uuid", "flow", "encryption", "network"},
    "vmess": {"uuid", "alterId", "cipher", "network"},
    "ss": {"cipher", "password"},
    "trojan": {"password", "network"},
    "hysteria2": {"password", "obfs", "obfs-password", "up", "down"},
    "tuic": {"uuid", "password", "congestion-controller", "udp-relay-mode"},
    "anytls": {"password"},
    "socks5": {"username", "password"},
    "http": {"username", "password"},
}
TLS_FIELDS = {"tls", "sni", "servername", "client-fingerprint", "fingerprint"}
MAP_FIELDS = {
    "grpc-opts": {"grpc-service-name"},
    "reality-opts": {"public-key", "short-id"},
}


def node_key(name: str) -> str:
    return "node-" + sha256(name.encode("utf-8")).hexdigest()[:32]


def proxy_url() -> str:
    return CF4_PROXY


def proxies_dict() -> dict:
    return {"http": proxy_url(), "https": proxy_url()}


def playwright_proxy() -> dict:
    return {"server": proxy_url()}


def _normalize_domain(host):
    if not isinstance(host, str) or not host.isascii():
        return None
    host = host.lower().removesuffix(".")
    labels = host.split(".")
    if (len(host) > 253 or len(labels) < 2 or labels[-1] in LOCAL_TLDS
            or not DNS_TLD.fullmatch(labels[-1]) or not all(DNS_LABEL.fullmatch(label) for label in labels)):
        return None
    return host


def domain_from_url(url):
    if (not isinstance(url, str) or "\\" in url
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"}:
            return _normalize_domain(parsed.netloc)
    except ValueError:
        return None
    return None


def _scalar(value):
    return type(value) in (bool, int) or isinstance(value, str) and len(value) <= 2048


def _clean_node(node):
    if not isinstance(node, dict):
        return None
    protocol = node.get("type")
    if not isinstance(protocol, str) or protocol not in PROTOCOL_FIELDS:
        return None
    if node.get("dialer-proxy") or node.get("plugin"):
        return None
    name = node.get("name")
    server = node.get("server")
    port = node.get("port")
    if (not isinstance(name, str) or not name.strip() or len(name) > 120
            or any(ord(char) < 32 for char in name)
            or name.strip().upper() in {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE", "GLOBAL", "RE0"}
            or not isinstance(server, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,253}", server)
            or type(port) is not int or not 1 <= port <= 65535):
        return None
    if node.get("network", "tcp") not in ("tcp", "ws", "grpc"):
        return None
    if any(node.get(option) for option in ("http-opts", "h2-opts", "smux", "ech-opts", "xhttp-opts", "udp-over-tcp")):
        return None
    normalized = {"name": name.strip(), "type": protocol, "server": server, "port": port,
                  "skip-cert-verify": False, "udp": False}
    for field in (PROTOCOL_FIELDS[protocol] | TLS_FIELDS) & node.keys():
        if not _scalar(node[field]):
            return None
        normalized[field] = node[field]
    for field, allowed in MAP_FIELDS.items():
        options = node.get(field)
        if options is not None:
            if not isinstance(options, dict) or not all(key in allowed and _scalar(value)
                                                       for key, value in options.items()):
                return None
            normalized[field] = dict(options)
    ws = node.get("ws-opts")
    if ws is not None:
        if not isinstance(ws, dict) or any(key not in {"path", "headers", "max-early-data", "early-data-header-name"} for key in ws):
            return None
        headers = ws.get("headers", {})
        if (not isinstance(headers, dict)
                or any(not isinstance(key, str) or key.lower() != "host"
                       or not isinstance(value, str) or len(value) > 253
                       for key, value in headers.items())):
            return None
        if any(not _scalar(value) for key, value in ws.items() if key != "headers"):
            return None
        normalized["ws-opts"] = {**ws, "headers": dict(headers)}
    if "alpn" in node:
        alpn = node["alpn"]
        if not isinstance(alpn, list) or len(alpn) > 8 or any(not isinstance(x, str) or len(x) > 24 for x in alpn):
            return None
        normalized["alpn"] = list(alpn)
    return normalized


def _profile_bytes(upload: bytes):
    if not upload.startswith(b"PK"):
        if len(upload) > MAX_PROFILE:
            raise Re0Error("节点配置文件超过 512 KB。")
        yield upload
        return
    with ZipFile(BytesIO(upload)) as archive:
        members = [entry for entry in archive.infolist()
                   if len(PurePosixPath(entry.filename).parts) == 2
                   and PurePosixPath(entry.filename).parts[0] == "profiles"
                   and PurePosixPath(entry.filename).suffix.lower() in (".yaml", ".yml", ".json")
                   and not entry.is_dir()]
        if len(members) > 30 or sum(entry.file_size for entry in members) > MAX_UPLOAD:
            raise Re0Error("备份中的配置文件过多或过大，请单独导出所需配置。")
        for entry in members:
            if entry.file_size > MAX_PROFILE:
                raise Re0Error("备份中有配置超过 512 KB，请单独导出所需配置。")
            with archive.open(entry) as member:
                yield member.read(MAX_PROFILE + 1)


def _rows(content: bytes):
    try:
        data = json.loads(content)
    except (ValueError, UnicodeError):
        yaml = YAML(typ="safe", pure=True)
        data = yaml.load(content.decode("utf-8-sig"))
    if isinstance(data, dict):
        if "proxies" in data:
            data = data["proxies"]
        elif "type" in data and "server" in data:
            data = [data]
    return data if isinstance(data, list) else []


def imported_nodes(upload: bytes) -> tuple[dict, int]:
    nodes = {}
    skipped = 0
    try:
        for profile in _profile_bytes(upload):
            rows = _rows(profile)
            for row in rows:
                node = _clean_node(row)
                if not node:
                    skipped += 1
                    continue
                key = node_key(node["name"])
                if key in nodes and nodes[key] != node:
                    raise Re0Error("文件内有同名但不同的节点，请重命名后再导入。")
                nodes[key] = node
                if len(nodes) > MAX_NODES:
                    raise Re0Error("单次最多导入 100 个节点。")
    except (ValueError, TypeError, OSError, RuntimeError, YAMLError, BadZipFile, RecursionError):
        raise Re0Error("无法读取代理文件，请使用包含节点的 Clash JSON、YAML 或 FlClash 本地备份。") from None
    if not nodes:
        raise Re0Error("文件中没有可导入的独立节点。请导出含 proxies 的配置或本地备份。")
    return nodes, skipped


class ControllerConnection(HTTPConnection):
    def __init__(self, directory: Path):
        super().__init__("localhost", timeout=6)
        self.path = directory / CONTROL_SOCKET

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(os.fspath(self.path))


def _control(directory: Path, url: str, payload):
    conn = ControllerConnection(directory)
    try:
        conn.request("PUT", url, body=json.dumps(payload),
                     headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 204:
            raise Re0Error("Re0 代理未接受配置，请检查节点格式或代理状态。")
    except (OSError, HTTPException):
        raise Re0Error("MP 无法连接 Re0 专用代理。") from None
    finally:
        conn.close()


def read_config(directory: Path) -> dict:
    return json.loads((directory / CONFIG).read_bytes())


def choices(directory: Path) -> list:
    try:
        return _choices(read_config(directory))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _choices(config: dict) -> list:
    return [{"title": item["name"], "value": ("cf4" if index == 0 else node_key(item["name"]))}
            for index, item in enumerate(config["proxies"])]


def _load_config(directory: Path) -> dict:
    try:
        config = read_config(directory)
        if not isinstance(config, dict):
            raise ValueError
        return config
    except (OSError, ValueError):
        raise Re0Error("Re0 代理配置不可用。") from None


def _select(directory: Path, route: str, config: dict):
    try:
        selected = next((item["title"] for item in _choices(config) if item["value"] == route), None)
        members = config["proxy-groups"][0]["proxies"]
        if not isinstance(members, list):
            raise TypeError
    except (KeyError, IndexError, TypeError, AttributeError):
        raise Re0Error("Re0 代理配置不可用。") from None
    if not selected or selected not in members:
        raise Re0Error("所选 Re0 节点已不可用，请重新选择。")
    _control(directory, "/proxies/RE0", {"name": selected})


def select(directory: Path, route: str):
    with LOCK:
        _select(directory, route, _load_config(directory))


def _reload_and_save(directory: Path, original: str, generated: str, write_error: str):
    try:
        _control(directory, "/configs?force=true", {"payload": generated})
        try:
            save_private(directory / CONFIG, generated.encode("utf-8"))
        except (OSError, Re0Error):
            raise Re0Error(write_error) from None
    except Re0Error:
        try:
            _control(directory, "/configs?force=true", {"payload": original})
        except Re0Error:
            raise Re0Error("插件代理配置更新失败，且无法恢复控制端配置。") from None
        raise


def _sync_rules(directory: Path, domains) -> dict:
    config = _load_config(directory)
    validated_domains = dict.fromkeys(host for domain in domains if (host := _normalize_domain(domain)))
    rules = [f"DOMAIN,{host},RE0" for host in validated_domains] + ["MATCH,REJECT"]
    if config.get("rules") != rules:
        original = json.dumps(config, ensure_ascii=False)
        config["rules"] = rules
        _reload_and_save(directory, original, json.dumps(config, ensure_ascii=False), "插件代理规则写入失败。")
    return config


def sync_rules(directory: Path, domains):
    with LOCK:
        _sync_rules(directory, domains)


def sync_and_select(directory: Path, route: str, domains):
    with LOCK:
        config = _sync_rules(directory, domains)
        if route != "direct":
            _select(directory, route, config)


def merge(directory: Path, upload: bytes) -> dict:
    nodes, skipped = imported_nodes(upload)
    with LOCK:
        try:
            config = read_config(directory)
        except (OSError, ValueError):
            raise Re0Error("Re0 代理配置不可用，无法导入。") from None
        original = json.dumps(config, ensure_ascii=False)
        existing = {node_key(node["name"]): node for node in config["proxies"]}
        existing.update(nodes)
        if len(existing) > MAX_NODES:
            raise Re0Error("Re0 最多保存 100 个代理节点。")
        config["proxies"] = list(existing.values())
        config["proxy-groups"][0]["proxies"] = [node["name"] for node in existing.values()]
        generated = json.dumps(config, ensure_ascii=False)
        _reload_and_save(directory, original, generated, "Re0 节点配置写入失败。")
    return {"count": len(nodes), "skipped": skipped, "nodes": choices(directory)}
