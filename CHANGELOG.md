# 更新记录（CHANGELOG）

本项目基于官方 [jxxghp/MoviePilot-Plugins](https://github.com/jxxghp/MoviePilot-Plugins) 的 `AutoSignIn v3.0.8`（commit `69c7c7dc6fa6e23f639e1dc850fdfbc779f1c98d`）进行本地定制与问题修复。

## v3.0.8.14（2027-01-02）
- 修复 **PT时间（`pttime.org`）** 重复签到误判（`plugins.v3/autosignin/sites/pttime.py`）：补齐 `今日已签到` / `已经签到` / `已签到` / `无需再签` 识别，将 `拒绝访问：已签到，无需再签` 正确返回为 `今日已签到`。
- 修复 **学校（`pt.btschool.club`）** 同日重复检查覆盖成功状态（`plugins.v3/autosignin/__init__.py`）：由于站端已签后不再显示一次性到账提示，同一天已确认 `签到成功` 时，后续重复检查仅确认登录不会再将其覆写为「登录成功，签到未确认」（保留为 `今日已签到`），首次验证标准不变。
- 新增离线测试 `tests/test_pttime_btschool.py`，并将 `tests/test_ptqq_integration.py` 中旧版本硬编码改为正则断言。

## v3.0.8.13（2027-01-02）
- 将 **PTQQ（`ptqq.cc`）** 作为内置独立站点集成进 `AutoSignIn`（无需添加到 MoviePilot 原生站点表，复用 `Re0` 同款模式）：
  - 新增 `ptqq-checkin.cookie` 私有存储（`0600` 权限）、可选 `ptqq_ua`、默认关闭的 `ptqq_enabled` 开关与北京时间 **08:05** 独立定时任务 `AutoSignIn_PTQQ`；
  - 新增受认证保护的 `POST /plugin/AutoSignIn/re0/ptqq/cookie`（只读登录校验后保存）和 `POST /plugin/AutoSignIn/re0/ptqq/checkin`（当天已签跳过重复提交），并在 `GET /re0/status` 返回非敏感状态；
  - 在「插件代理」多选列表中新增 `PTQQ`（默认直连，勾选后按精确域名 `ptqq.cc` 走专用代理）；
  - 将 `PTQQ` 合并至与 `Re0` 和 PT 站点共用的「签到状态」表格及 14 天历史；
  - 更新 `frontend/Config.vue` 新增「PTQQ 签到」配置区块并重新构建 `dist/assets/`。

## v3.0.8.12（2027-01-02）
- 新增 **PTQQ（`ptqq.cc`）** 专用处理器（`plugins.v3/autosignin/sites/ptqq.py`）与离线单元测试（`tests/test_ptqq.py`）：
  - 先读取 `GET /me` 校验登录态与 `#sign` 状态（排除隐藏元素干扰），已显示「今日已签到」时直接返回、不重复提交；
  - 未签时从原始 HTML 提取 `#sign` 表单隐藏 `_csrf`，提交 `POST /me/sign`（禁止跟随非 `/me` 跳转），提交后必须再次确认「今日已签到」徽标才计为成功。

## v3.0.8.11（2027-01-01）
- 修复 **猫站（PTerClub）** 域名兼容（`plugins.v3/autosignin/sites/pterclub.py`）：
  - `match()` 同时兼容 `pterclub.net` 与 `pterclub.com`（原版仅匹配 `.com`）；
  - 签到请求地址改为按站点配置 URL 拼接 `/attendance-ajax.php`（主机校验限定于 `.net`/`.com`），避免硬编码旧域名。

## v3.0.8.10（2026-12-30）
- 修复 **U2（`u2.dmhy.org`）** 签到状态双重误判问题（`plugins.v3/autosignin/sites/u2.py`）：
  1. 历史上用于日期查询的 `<form action="showup.php">` 不再被误判为待签到提交表单，仅排除 `input[name="req"]` 或 `action=show` 表单；
  2. 改用 `visible_html()` 后检查可见 `<a href="showup.php">` 链接文本是否命中 `{"已签到", "已簽到", "Show Up", "Показать"}`，避免页面帮助说明文本中的“签到失败”触发通用负向正则 `sign_in_result()`。

## v3.0.8.9（2026-12-30）
- 修复 **天空（`hdsky.me`）** 签到超时与误报问题（`plugins.v3/autosignin/sites/hdsky.py`）：
  - 为 `showup.php` POST 增加 `timeout=timeout or 20`；
  - 区分无响应/超时、非 200 HTTP 状态码、非 JSON 响应、异常格式、验证码错误、已签到（`date_unmatch`）及未知业务提示，不再一律误报“未获取到验证码”；
  - 修复获取 `image_hash` 的重试循环在无响应或非 200 时未递增 `res_times` 的问题，并增加 JSON 安全解析与 `code` 非空校验。

## v3.0.8.8（2026-12-30）
- 重构代理设置，从仅支持 Re0 扩展为 **多站点按域名隔离的「插件代理」**（`__init__.py`、`re0_proxy.py`、`sites/__init__.py`、18 个站点处理器及 `frontend/Config.vue`）：
  - 在设置页最上方独立列出「插件代理」区块：包含「代理节点」（直连 / 节点库节点）、「代理站点」（多选 `Re0` 与 MoviePilot 中已添加的站点）和「代理文件」节点导入；
  - 在 `sites/__init__.py` 中新增基于 `ContextVar` 的 `proxy_override()` 与 `resolve_proxies()`，覆盖全部 18 个专用站点处理器，使被勾选站点走 `http://127.0.0.1:17891`（且不可用时不回退直连），未勾选站点完全沿用 MoviePilot 原有代理设置；
  - `re0_proxy.py` 支持动态将已选站点的精确域名同步为 Mihomo 规则 `DOMAIN,<host>,RE0`，末尾固定 `MATCH,REJECT`，拒绝 IP、内网主机名、通配符和非法域名，并在重载失败时自动回滚控制端配置。

## v3.0.8.7（2026-12-30）
- 将 Re0 合并到与 PT 站点共用的「签到状态」表格与今日统计中，移除旧的顶部单行展示；历史保留最近 14 天，矩阵展示近 7 天。

## v3.0.8.6（2026-12-30）
- 修复 Re0 签到 Server Action 业务返回解析：准确区分首次签到成功、今日已签到与失败，仅在返回明确奖励字段时展示积分奖励。

## v3.0.8.5（2026-12-30）
- 修复 Re0 登录态判定：改以首页返回的 `currentUser` 账户身份确认登录，避免把缺少 `checked_in_today` 误判为未登录。

## v3.0.8.4（2026-12-30）
- 新增 Re0 持久化节点库与前端导入接口（`POST /plugin/AutoSignIn/re0/proxies`）：
  - 支持含 `proxies` 的 Clash JSON / YAML 及包含 `profiles/` 的 FlClash 本地 ZIP 备份；
  - 严格白名单过滤独立节点字段（禁用 `dialer-proxy` / `plugin` / 不支持传输项），限制上传大小 2 MB、单文件 512 KB、节点上限 100；
  - 通过私有 Unix Socket 热重载 Mihomo，目录权限 `0700`、配置文件权限 `0600`，不修改 MoviePilot 全局代理。

## v3.0.8.3（2026-12-30）
- 新增 Re0 专用代理路由选项（默认节点 `cf4` 或直连 `direct`），仅通过本地回环 `http://127.0.0.1:17891` 的私有 Mihomo sidecar 访问 `re0.me`。

## v3.0.8.2（2026-12-30）
- 完成 Vue 3 模块联邦前端页面（`Config.vue`、`Page.vue`、`NativeParts.js`），保留原有 PT 设置表单与签到/登录历史详情表。

## v3.0.8.1（2026-12-29）
- 基于官方 `AutoSignIn v3.0.8` 集成 Re0 普通每日签到（每天北京时间 08:00 独立调度）、Cookie 格式校验、只读登录验证与 `0600` 私有 Cookie 文件存储。

## 上游基线：v3.0.8
- 源自 `jxxghp/MoviePilot-Plugins` 的 `AutoSignIn v3.0.8`（`69c7c7dc6fa6e23f639e1dc850fdfbc779f1c98d`），原作者 `thsrite`。完整上游历史见 `package.v3.json`。
