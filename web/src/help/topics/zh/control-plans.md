---
title: 控制计划
group: Quality
order: 12
summary: 逐道工序写明检什么、怎么检、多久检一次、不合格怎么办；可从流程图、PFMEA、检验规程或问渠 CAM 起草，由 8D 保持更新。
video: control-plans
needs: quality:view
try:
- id: draft
  text: 以 **周静**（质量）的身份登录。打开 *控制计划*，新建一份，从流程图和检验规程起草（或勾选“再从问渠 CAM 取工序、设备、刀具”）。
  to: /quality/control-plans
  expect: 按工序列出的行；来源里没有的留给您填。
  tour:
  - target: '[data-help="control-plans"]'
    text: 所有控制计划及其版本；点 *新建控制计划* 选择起草来源。
- id: approve
  text: 每行填好方法、频次和反应计划，再由没改过这份计划的人用密码批准。
  expect: 计划带指纹固定；修改就出新版本。
  tour:
  - target: '[data-help="cp-rows"]'
    text: 缺方法、频次或反应计划的行会挡住批准。
  - target: '[data-help="cp-approve"]'
    text: 批准人必须不是这份计划的负责人或修改人。
- id: lot
  text: 对一个批次打开 *批次检验*：应检多少由报工算出；逐项记录检验。
  expect: 每行应检和已检；不合格的检验显示反应计划，并可开不合格品报告。
  tour:
  - target: '[data-help="cp-lot"]'
    text: 应检次数按报工的件数、时长、班次算出。
blocks:
- text: 应检次数由代码按报工算。
  test: tests/test_control_plans.py::test_due_by_hand
- text: 8D 要完成，D7 必须把每类受控文件链到通过核对的新版本，或写明不改的理由并由他人签字；数控程序改版可算作 CAM 工艺模板的新版。
  test: tests/test_writeback.py::test_write_back_checked_by_code
- text: 从问渠 CAM 工序表起草时，行按各工序最终加工的特性排；方法、频次、反应计划人不填完就批不了。
  test: tests/test_cam_plan.py::test_control_plan_skeleton_from_cam
questions:
- q: 8D 会改到这里什么？
  a: 根本原因在检验频次时，D7 链到新版控制计划，代码核对它确实比旧版多检或少检了某项。
- q: 反应计划能让 AI 写吗？
  a: 可以起草，标明“AI 写的、未核对”；计划只能由人批准。
---

控制计划是过程检验的执行清单。它从企业已有的资料起草，由人补全，由另一个人批准，然后指导每个批次的检验。
