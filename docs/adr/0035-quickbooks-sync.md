# ADR-0035：QuickBooks Online 双向同步

- 状态：已接受（项目负责人 2026-12-12 09:57“这些都批准了。你来做”；原为提议：2026-12-10 总控起草，待项目负责人审）
- 日期：2026-12-10
- 补充：ADR-0033 第 4 条

## 背景

美国小机械厂几乎都用 QuickBooks 记账，不会为了用我们换掉；MRPeasy、JobBOSS²、Fishbowl 都有同步，我们只能一次性导入。

## 决策（草案）

通过 QuickBooks Online 官方接口（OAuth）同步：客户、供应商、物料单向导入；销售发票、采购账单推到 QuickBooks；付款状态拉回；冲突以 QuickBooks 为准并记录；每次同步留记录，失败可重试；密钥只放企业本机。

## 施工方案（2026-12-14，按已接受的决策细化）

### 35a 连接与主数据导入
- 连接：Intuit 官方 OAuth 2.0（授权码），范围只要 `com.intuit.quickbooks.accounting`。应用的 Client ID / Secret 只从环境变量读
  （`WQO_QBO_CLIENT_ID`、`WQO_QBO_CLIENT_SECRET`、`WQO_QBO_ENV=sandbox|production`、`WQO_PUBLIC_URL`）；回调地址
  `<WQO_PUBLIC_URL>/auth/quickbooks/callback`。只有 Owner 能连接和断开。换来的令牌存在企业本机的中枢数据库里，用由
  Client Secret 派生的密钥加密，数据库单独拿走解不开；刷新令牌每次轮换都写回。
- 导入：客户、供应商、物料从 QuickBooks 单向导入，由人点“导入”。没装 ERPNext 时写进中枢自带主数据；装了 ERPNext 时生成
  ERPNext 草稿（客户、供应商、物料），由人在“草稿”页确认才写入。每条记下 QuickBooks 的编号和版本（SyncToken）。
- 冲突以 QuickBooks 为准：本地改过、QuickBooks 也改过的，按 QuickBooks 写入，并把双方的值记进冲突记录供人查看。

### 35b 发票、账单与付款
- 推送：ERPNext 已提交的销售发票、采购发票列成“待推送”，由人勾选确认后推到 QuickBooks（Invoice / Bill，单号沿用 ERPNext 的）。
  客户、供应商、物料必须已和 QuickBooks 对上号，对不上的不推、写明缺哪个，不猜。只装质量模块（没有发票）时这一块不出现。
- 付款状态：已推送的发票、账单定时从 QuickBooks 拉回余额，显示已付 / 部分付 / 未付；只读，不改 ERPNext。QuickBooks 里金额被
  改过的，记为冲突、以 QuickBooks 为准显示。
- 每次调用留记录（时间、动作、结果、错误）；失败的推送由人点“重试”，不自动重发。

### 验收
- 测试不联网：用模拟的 QuickBooks（录制格式的回复）走通连接、刷新令牌、导入（含翻页和冲突）、推送、拉付款；令牌在库里是密文；
  非 Owner 不能连接；对不上号的发票不推并写明原因；失败可重试且留记录。
- 真实 QuickBooks 沙箱的联调要企业或项目负责人提供 Intuit 开发者应用的 Client ID / Secret，在服务器上做，不进仓库。

## 施工记录

- 35a、35b（2026-12-14）：按上面方案做完。`wqops/hub/qbo.py`（Intuit OAuth 与接口客户端、令牌加密）、`wqops/hub/qbo_sync.py`
  （连接、导入、推送、付款状态、冲突与日志）、接口中心页的 QuickBooks 一节；付款状态在中枢的定时循环里每小时拉一次。
  导入为 ERPNext 草稿时新增可起草的“客户”（权限同销售查看）。验收：`tests/test_quickbooks.py`（模拟的 QuickBooks：连接、
  令牌是密文且换密钥打不开、过期刷新并保存轮换后的刷新令牌、三件物料分两页导入、两边都改时以 QuickBooks 为准并记录、
  有 ERPNext 时生成 5 张草稿、对不上号的发票不发且不发请求、失败一次后重试成功、不能重复发、部分付款和金额被改的差异、
  只有 Owner 能连接和发送、登录状态只能用一次）。说明书第 7 章。

## 后果

拆成 35a、35b 两步施工，验收如上；plan.md 第 8 项按此更新。
