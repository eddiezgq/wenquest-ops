---
title: QuickBooks 同步
group: Documents
order: 5
summary: 连接 QuickBooks Online：导入客户、供应商和物料，由您决定何时发送发票和账单，并读回是否已付款。
video: quickbooks
needs: integrations:manage
try:
- id: connect
  text: 以 **王丹**（老板）的身份登录。打开 *接口中心*，点 *连接 QuickBooks*，登录 Intuit 并授权公司。
  to: /integrations
  expect: 显示“QuickBooks 已连接”和公司名。
  tour:
  - target: '[data-help="quickbooks"]'
    text: 连接、导入、发送、查付款；差异记录在下面。
    elsewhere: 只有老板可以管理。
- id: sync
  text: 点 *导入客户、供应商和物料*，在待发送列表里勾选发票或账单并发送，再点 *立即查付款*。
  to: /integrations
  expect: 每张发出的单据带上 QuickBooks 编号；付款状态读回来。
blocks:
- text: QuickBooks 令牌加密保存、自动续期；断开时吊销。
  test: tests/test_quickbooks.py::test_connect_tokens_sealed_and_refreshed
- text: 不经老板发送，什么都不会进 QuickBooks；两边不一致时以 QuickBooks 为准，并留下差异记录。
  test: tests/test_quickbooks.py::test_import_without_erpnext_and_quickbooks_wins
questions:
- q: 公司要准备什么？
  a: 公司自己的 Intuit 应用：密钥放在服务器的 WQO_QBO_CLIENT_ID 和 WQO_QBO_CLIENT_SECRET 里。没放之前页面会说明尚未配置。
- q: 没有 ERPNext 也能用吗？
  a: 能。导入的客户、供应商和物料保存在这里，供质量等模块使用。
---

QuickBooks Online 管账，WenQuest Ops 管运营和质量。客户、供应商和物料在老板导入时进来；发票和账单只在老板发送时出去；是否付款每小时读回一次。两边不一致时以 QuickBooks 为准，并留下差异记录。
