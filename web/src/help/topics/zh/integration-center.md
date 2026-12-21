---
title: 接口中心
group: Quality
order: 16
summary: 设备与系统的令牌、事件接收端（webhook）、邮件和群机器人通知、通过 MCP 接入的 AI 智能体，以及 QuickBooks。
video: integration-center
needs: integrations:manage
try:
- id: webhook
  text: 以 **王丹**（老板）的身份登录。打开 *接口中心*，登记一个事件接收端的 https 地址；保存只显示一次的密钥。
  to: /integrations
  expect: 接收端出现在列表里；事件按顺序、带签名发给它，失败会重试。
  tour:
  - target: '[data-help="integration-center"]'
    text: 所有与 WenQuest Ops 打交道的接口都在这里。
  - target: '[data-help="webhook-new"]'
    text: 不登记就不会往外发任何东西。
- id: notices
  text: 用公司自己的邮件服务器开启邮件通知；公司用群聊的话再添加群机器人。
  to: /integrations
  expect: 通知只带表单名、编号和链接。
  tour:
  - target: '[data-help="notice-email"]'
    text: 每个人可以关掉自己的邮件。
  - target: '[data-help="notice-bots"]'
    text: Teams、Slack、企业微信、钉钉或飞书，通过群机器人的 webhook。
blocks:
- text: 令牌只保存哈希；用令牌做它不被允许的事会被拒绝；每次调用都有记录。
  test: tests/test_integration_api.py::test_machine_interface
- text: 老板没开启时不发邮件。
  test: tests/test_todo_notices.py::test_email_only_when_the_owner_turns_it_on
questions:
- q: 令牌可以有哪些权限？
  a: 发送测量数据、工序结果、过程数据、PLM 零件、特性清单（问渠 CAD）、数控程序与机床数据（问渠 CAM）、培训记录，读取事件，以及给 AI 智能体的 MCP 读取或起草——每项单独勾选。
- q: AI 智能体能通过 MCP 改记录吗？
  a: 不能。有 *mcp:draft* 时它只起草，等人确认；它的权限不超过它代表的那个人。
---

接口中心是老板决定谁能和 WenQuest Ops 打交道、往外发什么的地方。没设好接收端、邮件服务器或机器人之前，什么都不会发出去；每次进来的调用都连同令牌一起记录。接口说明见 docs/integration-api.md。
