# 可选：私有 Mihomo Sidecar 部署参考

本插件在「插件代理」中选择 **直连** 或未勾选任何站点时，**不需要**运行任何额外代理容器。

只有当你希望让 `Re0` 或指定 PT 站点（例如直连不通的 `u2.dmhy.org`）通过本插件专用代理出口访问时，才需要部署一个与 MoviePilot 共享网络命名空间、仅监听回环地址 `127.0.0.1:17891` 的私有 Mihomo sidecar。

## 目录与权限约定

插件读取以下数据目录（`<MP_CONFIG>` 为 MoviePilot 的 `/config` 挂载目录）：

- `<MP_CONFIG>/plugins/AutoSignIn/re0-proxy/`（目录权限建议 `0700`）
  - `config.json`（文件权限 `0600`）：当前节点列表、代理组 `RE0` 与域名白名单规则
  - `control.sock`：Mihomo 的私有 Unix Domain Socket 控制接口（不要暴露 HTTP `external-controller` 端口）
- `<MP_CONFIG>/plugins/AutoSignIn/re0-checkin.cookie`（文件权限 `0600`）：由前端验证后自动保存的 Re0 Cookie

## 初始 `config.json` 占位示例

请将占位字段替换为你自己的节点信息，**不要**把真实节点凭据提交到 Git 仓库。

```json
{
  "mixed-port": 17891,
  "bind-address": "127.0.0.1",
  "allow-lan": false,
  "mode": "rule",
  "log-level": "warning",
  "ipv6": false,
  "external-controller-unix": "/data/control.sock",
  "proxies": [
    {
      "name": "Default-Node",
      "type": "vless",
      "server": "example-node.invalid",
      "port": 443,
      "uuid": "00000000-0000-0000-0000-000000000000",
      "tls": true,
      "skip-cert-verify": false,
      "udp": false
    }
  ],
  "proxy-groups": [
    {
      "name": "RE0",
      "type": "select",
      "proxies": ["Default-Node"]
    }
  ],
  "rules": [
    "DOMAIN,re0.me,RE0",
    "MATCH,REJECT"
  ]
}
```

## 安全边界说明

1. **回环隔离**：`bind-address: 127.0.0.1` + `allow-lan: false`，并让 sidecar 加入 `network_mode: "service:moviepilot"`（或对应容器名），确保只有 MoviePilot 容器内可访问 `127.0.0.1:17891`。
2. **精确域名白名单**：插件保存配置时会通过 `/configs?force=true` 自动将 `rules` 同步为：
   - 每个已勾选站点的 `DOMAIN,<host>,RE0`
   - 末尾固定 `MATCH,REJECT`
   非白名单域名、IP、内网主机名与跳转域名会被代理直接拒绝，且**不会**静默回退到直连。
3. **无密钥监听**：控制面仅通过挂载目录中的 Unix Socket `control.sock` 通信，依赖目录 `0700` 权限保护。
4. **不影响 MP 全局代理**：未勾选「代理站点」的其他 PT 站点仍按 MoviePilot 原有站点代理设置运行。
5. **节点排序提醒**：插件内部将 `proxies[0]` 映射到路由键 `cf4`（兼容早期版本配置），后续导入的节点使用 `node-<sha256前32位>` 作为键名；导入同名节点会自动更新该节点。
