"""Verify imports without a real proxy, credential, or network connection."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
import json
import os
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "工具" / "re0-checks"))
package = ModuleType("re0_test_package")
package.__path__ = [str(ROOT.parent / "plugins.v3" / "autosignin")]
sys.modules[package.__name__] = package
from re0_test_package import re0_proxy
from re0_test_package.re0 import Re0Error


NODE = {"name": "example", "type": "vless", "server": "example.invalid",
        "port": 443, "uuid": "00000000-0000-4000-8000-000000000000",
        "tls": True, "network": "ws", "ws-opts": {"path": "/demo"}}


class ImportTest(unittest.TestCase):
    def test_clash_json_reads_only_node_fields(self):
        config = {"proxies": [dict(NODE, **{"skip-cert-verify": True, "interface-name": "eth0"})],
                  "proxy-providers": {"remote": {"url": "https://example.invalid/secret"}},
                  "rules": ["MATCH,DIRECT"], "external-controller": "0.0.0.0:9090"}
        nodes, skipped = re0_proxy.imported_nodes(json.dumps(config).encode())
        node, = nodes.values()
        self.assertEqual(skipped, 0)
        self.assertFalse(node["skip-cert-verify"])
        self.assertNotIn("interface-name", node)
        self.assertNotIn("rules", node)
        self.assertNotIn("proxy-providers", node)

    def test_flclash_backup_collects_all_profiles_without_scripts(self):
        zip_data = BytesIO()
        with ZipFile(zip_data, "w") as archive:
            archive.writestr("profiles/one.yaml", "proxies:\n  - {name: alpha, type: http, server: a.invalid, port: 7890}\n")
            archive.writestr("profiles/two.yaml", "proxies:\n  - {name: beta, type: socks5, server: b.invalid, port: 1080}\n")
            archive.writestr("scripts/helper.js", "this is discarded")
            archive.writestr("profiles/../not-a-profile.yaml", json.dumps([NODE]))
        nodes, skipped = re0_proxy.imported_nodes(zip_data.getvalue())
        self.assertEqual([row["name"] for row in nodes.values()], ["alpha", "beta"])
        self.assertEqual(skipped, 0)

    def test_duplicate_names_and_missing_nodes(self):
        for config in ({"profiles": []}, [NODE, {**NODE, "port": 444}], {"proxies": [{**NODE, "name": "DIRECT"}]}):
            with self.subTest(config=config):
                with self.assertRaises(Re0Error):
                    re0_proxy.imported_nodes(json.dumps(config).encode())

    def test_unsupported_entries_are_reported(self):
        data = json.dumps([NODE, dict(NODE, **{"dialer-proxy": "external"})]).encode()
        nodes, skipped = re0_proxy.imported_nodes(data)
        self.assertEqual(len(nodes), 1)
        self.assertEqual(skipped, 1)

    @unittest.skipUnless(os.name == "posix", "production permissions require POSIX")
    def test_merge_preserves_cf4_and_route_selects_by_id(self):
        with TemporaryDirectory() as path:
            folder = Path(path)
            (folder / re0_proxy.CONFIG).write_text(json.dumps({
                "proxies": [dict(NODE, name="美国 CF4")],
                "proxy-groups": [{"name": "RE0", "proxies": ["美国 CF4"]}],
                "rules": ["DOMAIN,re0.me,RE0", "MATCH,REJECT"],
            }), encoding="utf-8")
            with patch.object(re0_proxy, "_control") as controller:
                updated = re0_proxy.merge(folder, json.dumps([NODE]).encode())
                self.assertEqual(updated["count"], 1)
                self.assertEqual(updated["nodes"][0]["value"], "cf4")
                re0_proxy.select(folder, re0_proxy.node_key(NODE["name"]))
                self.assertEqual(controller.call_args.args[1:], ("/proxies/RE0", {"name": "example"}))
                self.assertEqual((folder / re0_proxy.CONFIG).stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
