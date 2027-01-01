# MoviePilot AutoSignIn 定制版（Re0 + 多站点插件代理）

基于官方 [jxxghp/MoviePilot-Plugins](https://github.com/jxxghp/MoviePilot-Plugins) 的 **AutoSignIn `v3.0.8`**（commit `69c7c7dc6fa6e23f639e1dc850fdfbc779f1c98d`，原作者 `thsrite`）维护的个人定制版，当前版本 **`3.0.8.14`**，适配 **MoviePilot `>= 3.1.6`（V3 插件机制）**。

> 本仓库为干净源码包：**不包含**任何真实 Cookie、API Key、节点凭据、代理订阅、NAS IP 或个人路径信息。

## 相比上游 `v3.0.8` 的主要改动

| 模块 | 版本 | 改动说明 |
| --- | --- | --- |
| **Re0 每日签到集成** | `3.0.8.1` / `3.0.8.2` | 新增 `re0.py` 与 Vue 3 联邦前端页面。支持 Re0 浏览器 Cookie 校验与只读验证，保存为 `0600` 权限私有文件，独立按 **北京时间 08:00** 定时执行普通签到。 |
| **Re0 登录与结果解析修复** | `3.0.8.5` / `3.0.8.6` | 登录校验改为依据首页 `currentUser` 账户身份，避免误判；签到解析区分首次成功、今日已签到与失败，仅在返回明确积分奖励字段时显示奖励。 |
| **统一签到状态表** | `3.0.8.7` | 将 Re0 合并至与 PT 站点共用的「签到状态」表格及今日统计，移除顶部单行显示；历史保留最近 14 天，矩阵展示近 7 天。 |
| **节点库与文件导入** | `3.0.8.4` | 新增 `re0_proxy.py` 与导入接口，支持上传包含 `proxies` 的 Clash JSON/YAML 或包含 `profiles/` 的 FlClash 本地 ZIP 备份（上限 2 MB / 单文件 512 KB / 100 个节点），仅保留白名单节点字段并通过私有 Unix Socket 热重载 Mihomo。 |
| **多站点按域名隔离代理** | `3.0.8.8` | 将代理区块提升为独立「插件代理」：可选「直连」或节点库节点，并多选 `Re0` 或任意 MoviePilot 站点。底层使用 `ContextVar`（`proxy_override` / `resolve_proxies`）覆盖全部 18 个专用站点处理器；动态同步精确域名白名单（`DOMAIN,<host>,RE0` + `MATCH,REJECT`），代理不可用时不回退直连，未选站点保持 MP 原代理设置。 |
| **天空（HDSky）签到修复** | `3.0.8.9` | 为 `showup.php` POST 增加超时参数（`timeout or 20`）；按无响应/超时、HTTP 状态码、非 JSON、验证码错误、已签到（`date_unmatch`）及业务消息精准报错；修复获取验证码哈希失败时 `res_times` 未递增的问题。 |
| **U2（幼儿园）签到判定修复** | `3.0.8.10` | 仅排除真正的答题提交表单（`input[name="req"]` 或 `action=show`），避免历史查询表单误判；改用 `visible_html()` 检查可见 `<a href="showup.php">` 文本是否命中 `已签到 / 已簽到 / Show Up / Показать`，避免页面帮助文案中的“签到失败”触发通用负向正则。 |
| **猫站（PTerClub）域名兼容** | `3.0.8.11` | `sites/pterclub.py` 同时匹配 `pterclub.net` 与 `pterclub.com`，并按站点实际 URL 拼接 `/attendance-ajax.php`，避免硬编码旧域名导致无法命中专用处理器。 |
| **PTQQ 每日签到与内置集成** | `3.0.8.12` / `3.0.8.13` | 新增 `sites/ptqq.py` 并按 `Re0` 同款独立模式集成（无需 MP 原生站点表支持）：`0600` 独立 Cookie 与可选 UA、北京时间 `08:05` 独立调度、插件代理可选 `ptqq.cc`（默认直连）、受认证管理接口、合并进入统一「签到状态」表及前端「PTQQ 签到」区块。 |
| **PT时间与学校重复签到修复** | `3.0.8.14` | `sites/pttime.py` 补齐 `已签到 / 无需再签` 识别；`__init__.py` 保护同日已确认的 `签到成功` 不被后续重复检查的「登录成功，签到未确认」覆写（解决学校等仅首次返回提示的站点在第二轮被覆盖的问题）。 |

完整逐版本记录见 [CHANGELOG.md](CHANGELOG.md)。

## 仓库目录结构

```text
.
├── package.v3.json              # MoviePilot V3 插件索引（含 3.0.8.14 及上游历史）
├── plugins.v3/
│   └── autosignin/              # 完整插件运行目录（37 个文件，含预构建 dist/assets/）
│       ├── __init__.py          # 插件主入口、调度、接口路由与代理同步
│       ├── re0.py               # Re0 Cookie 解析、身份验证、签到 Action 解析
│       ├── re0_proxy.py         # 节点白名单过滤、ZIP/YAML/JSON 导入与 Mihomo 热重载
│       ├── notification.py      # 富文本通知与失败语义分类
│       ├── result.py            # 可见 HTML 与签到证据判定
│       ├── dist/assets/         # Vue 联邦组件构建产物（无需容器内再编译）
│       └── sites/               # 全部 PT 站点处理器（已统一接入 resolve_proxies）
├── frontend/                    # Vue 3 + Vite 模块联邦前端源码（Config.vue / Page.vue）
├── tests/                       # 4 组离线单元测试（不联网、不使用真实凭据）
├── docs/
│   └── mihomo-sidecar.md        # 可选私有 Mihomo sidecar 部署与权限参考
├── CHANGELOG.md
└── README.md
```

## 插件配置说明

打开 MoviePilot 插件「站点自动签到」设置页，分为三个区块：

1. **插件代理**
   - **代理节点**：选择「直连」或节点库中的任意节点。选「直连」时不启用插件专用代理。
   - **代理站点**：多选需要使用所选节点的 `Re0` 或 MoviePilot 中已添加的站点。修改节点或站点勾选后需点击「保存配置」生效（同步写入并热重载 Mihomo 规则）。
   - **代理文件**：可导入 Clash JSON/YAML 或 FlClash 本地 ZIP 备份中的独立节点；导入同名节点会自动更新。
2. **Re0 签到**
   - 若修改了代理节点或 Re0 的代理勾选，请先保存配置，再粘贴浏览器中的完整 Cookie 请求头点击「验证并保存 Cookie」。
   - 验证通过后可开启「启用 Re0 每日签到」（每天北京时间 `08:00` 执行一次普通签到）。
3. **PT 站点签到**
   - 保留上游全部功能：签到站点、登录站点、周期（留空则按 09:00–23:00 随机双时间点）、重试关键词、富文本优化通知等。

### 私有代理（可选）

仅在需要让 Re0 或指定 PT 站点经专用节点出口访问时部署；详细目录权限（`0700`/`0600`）与 `config.json` 占位示例见 [docs/mihomo-sidecar.md](docs/mihomo-sidecar.md)。

## 安装与复用

### 方式一：本地目录安装（推荐私密仓库使用）
将仓库中的 `plugins.v3/autosignin/` 与 `package.v3.json` 放入 MoviePilot 可见的本地插件目录（例如 `/localrepo`），通过 MoviePilot 的本地插件安装入口安装 `local://AutoSignIn?path=/localrepo&version=v3`。

### 方式二：作为 GitHub 插件源安装
如果将该仓库改为 **Public**，可在 MoviePilot 插件市场源中添加本仓库地址并安装 `AutoSignIn`。私密仓库无法被无认证的 MoviePilot 容器直接拉取。

> 升级前建议先备份 MoviePilot 数据目录下的 `plugins/AutoSignIn/`（包含 `re0-checkin.cookie` 与 `re0-proxy/`）以及当前插件目录。

## 重新构建前端

```bash
cd frontend
npm ci
npm run build
```

构建产物会直接输出到 `plugins.v3/autosignin/dist/assets/`（已在 `vite.config.js` 中配置 `outDir`）。

## 运行离线测试

需先安装测试依赖（`requests`、`lxml`、`ruamel.yaml`、`chardet`），然后执行：

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

- 在 Windows 下，`test_plugin_proxy_sites.py` 中依赖 POSIX Unix Socket 权限的 2 项测试会自动跳过，可在 Linux/WSL 下完整执行。
- 全部测试均为离线模拟，不会访问真实站点或读取真实 Cookie/API Key。

## 安全与致谢

- 上游插件代码与思路版权归原项目 [jxxghp/MoviePilot-Plugins](https://github.com/jxxghp/MoviePilot-Plugins) 及作者 `thsrite` 所有。
- 插件的 `POST /plugin/AutoSignIn/re0/*` 管理接口均受 MoviePilot 认证保护，匿名请求返回 401/403。
- `plugins.v3/autosignin/re0.py` 与 `re0_proxy.py` 强制禁止代理侧放行 IP、内网域名及非白名单域名；请勿将任何个人 Cookie、API Key 或真实 `config.json` 提交到本仓库。
