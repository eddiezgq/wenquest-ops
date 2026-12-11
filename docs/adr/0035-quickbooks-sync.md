# ADR-0035：QuickBooks Online 双向同步

- 状态：提议（2026-12-10 总控起草，待项目负责人审）
- 日期：2026-12-10
- 补充：ADR-0033 第 4 条

## 背景

美国小机械厂几乎都用 QuickBooks 记账，不会为了用我们换掉；MRPeasy、JobBOSS²、Fishbowl 都有同步，我们只能一次性导入。

## 决策（草案）

通过 QuickBooks Online 官方接口（OAuth）同步：客户、供应商、物料单向导入；销售发票、采购账单推到 QuickBooks；付款状态拉回；冲突以 QuickBooks 为准并记录；每次同步留记录，失败可重试；密钥只放企业本机。

## 后果

项目负责人同意后再拆 issue、写代码；验收标准在拆 issue 时写进 plan.md 第 2 期表。
