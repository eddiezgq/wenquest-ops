---
title: 估价与报价
group: Daily work
order: 6
summary: 按本厂费率和历史给零件估价，AI 起草明细，人确认后生成 ERPNext 报价单和工单草稿。
video: estimates-and-quotes
needs: sales:quote
try:
- id: rates
  text: 以 **赵磊**（销售）的身份登录。打开 *估价与报价*，填写 *本厂费率*：各工作中心每小时费率和加价。
  to: /quotes
  expect: 费率连同设定人一起留存；缺费率时价格是“未知”，绝不当 0。
  tour:
  - target: '[data-help="quote-rates"]'
    text: 没有缺省费率：只用本厂自己的数。
- id: estimate
  text: 为一个零件和几个数量新建估价，附上图纸，点 *用 AI 起草明细*。凡是标着 *AI 估的、没有依据* 的行都要改。
  to: /quotes
  expect: 每个数量的价格由代码按明细和费率算出。
  tour:
  - target: '[data-help="quote-new"]'
    text: 零件、数量和客户；明细在下一步。
- id: confirm
  text: 确认估价，然后生成 ERPNext 报价单草稿（中标后再生成工单草稿）。
  expect: 草稿在 *草稿* 里等人确认。
  tour:
  - target: '[data-help="quote-prices"]'
    text: 各数量的价格；算不出时写明缺什么。
blocks:
- text: 成本和价格由代码算；缺费率或工时，价格就是未知。
  test: tests/test_quotes.py::test_costing_by_hand
- text: AI 起草的没有依据的行，确认前必须改；ERPNext 报价单只是草稿，由人确认。
  test: tests/test_quotes.py::test_estimate_ai_confirm_and_drafts
questions:
- q: 每件工时从哪里来？
  a: 有本厂报工记录时取 *本厂历史*；没有就用您或 AI 填的数，并标明来源。
- q: 报价单会从这里直接发给客户吗？
  a: 不会。报价单在 ERPNext 里起草，发不发由您在那里决定。
---

估价按零件、数量和本厂费率来做。每一行是一项成本：材料、在某个工作中心的一道工序及其工时、外协。AI 可以按图纸起草明细；凡是它找不到依据的行都会标出来让您改。各数量的价格由代码算。
