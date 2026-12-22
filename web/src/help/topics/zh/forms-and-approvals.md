---
title: 表单与审批
group: Daily work
order: 5
summary: 带审批流程的办公表单：采购申请、请假、报销等；待办、通知，以及由 AI 起草、您核对后提交的表单。
video: forms-and-approvals
try:
- id: setup
  text: '还没有表单的公司，打开“表单与审批”就是“开通办公表单（OA）”：勾选表单，指定没有设上级或角色时由谁批，签一次字。'
  to: /forms
  expect: 勾选的表单出现在“发起表单”下面，人人可用。
- id: template
  text: 以 **王丹**（老板）的身份登录。打开 *表单与审批*，在 *现成的表单模板* 里添加 *采购申请*，再由没有改过它的人用密码启用。
  to: /forms
  expect: 表单类型已启用，版本 1，从此固定。
  tour:
  - target: '[data-help="forms-types"]'
    text: 所有表单类型及其版本；现成模板也从这里添加。修改就是出新版本。
- id: start
  text: 发起一张采购申请，或者在 *用 AI 起草* 里写下需要什么，核对 AI 起草的内容后再提交。
  to: /forms
  expect: 表单进入审批，停在第一步；AI 没有替您提交任何东西。
  tour:
  - target: '[data-help="forms-start"]'
    text: 在这里发起任一已启用的表单。开了 AI 时，这里还有 *用 AI 起草*：它只起草，每个字段由您核对、由您提交。
- id: decide
  text: 以审批人的身份登录，打开 *待办*，打开这张表单，用密码批准，或者退回、转交、加签。
  to: /todo
  expect: 表单进入下一步；申请人收到通知。
  tour:
  - target: '[data-help="todo-list"]'
    text: 所有模块里等您处理的事，按到期先后排列。
  - target: '[data-help="notices"]'
    text: 通知：已提交、已批准、被退回、催办和升级。
- id: monitor
  text: 回到 *表单与审批*，看 *流程监控*：多少张在审批、多少张超期、卡在哪一步。
  to: /forms
  expect: 按表单类型的统计，以及等得最久的步骤。
  tour:
  - target: '[data-help="forms-mine"]'
    text: 按页签列出您的表单。有表单在走流程后，下方出现 *流程监控*，统计由代码算出。
blocks:
- text: 现成表单签一次字一起启用，要么全成，要么一张也不动；有人改过的表单，仍要另一个人签字。
  test: tests/test_forms.py::test_office_forms_in_one_step
- text: 没有设上级或角色时，由“开通设置”里指定的人批；自己不能批自己的表单。
  test: tests/test_forms.py::test_who_approves_when_nobody_is_set
- text: 表单类型启用前先检查，由没改过它的人启用，启用后固定。
  test: tests/test_forms.py::test_configuration_is_checked
- text: 每一步审批都要审批人输密码签字，按表单类型定的路线走；采购申请批完后生成 ERPNext 物料申请草稿，由人在草稿里确认。
  test: tests/test_forms.py::test_a_purchase_request_through_its_route
- text: 拒绝或退回必须写原因；撤回的表单不能再审批。
  test: tests/test_forms.py::test_returned_rejected_withdrawn
- text: AI 只起草表单：由人核对、由人提交；AI 摘要里出现记录中没有的数字就不显示。
  test: tests/test_forms_ai_bots.py::test_ai_drafts_a_form_and_the_person_submits_it
- text: 群机器人只收到通知类别、表单名、编号和链接。
  test: tests/test_forms_ai_bots.py::test_chat_bots_get_title_number_and_link_only
questions:
- q: 表单能发给 WenQuest Ops 以外的人审批吗？
  a: 不能。审批人必须是这里有账号的人。邮件和群机器人只给出链接，审批要登录这里做。
- q: 不合格品和纠正预防也是表单吗？
  a: 不是。它们保留自己的页面和规则（2026-12-14 定）；表单用于办公事务。
---

表单取代办公室里纸面和聊天工具里的审批：采购申请、请假、报销、会议行动项等。表单类型规定字段、谁来批、按什么顺序、什么条件下要加批（例如超过某个金额）。*待办* 汇集所有模块里等您处理的事；*通知* 告诉您您的表单怎么样了。邮件和群机器人通知默认关闭，由老板在 *接口中心* 开启。
