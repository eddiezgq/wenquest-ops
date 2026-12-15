---
title: 特性清单与首件检验
group: Quality
order: 11
summary: 每张图纸一份特性清单（Excel、QIF 或问渠 CAD 导入）；每个特性怎么检；首件检验报告由代码判定。
needs: quality:view
try:
- id: list
  text: 以 **周静**（质量）的身份登录。打开 *特性清单*，导入 Excel 模板或 QIF 文件（问渠 CAD 可直接发来），核对上下限后接受清单。
  to: /quality/characteristics
  expect: 每个特性带上下限，并写明怎么来的（ISO 286、ISO 2768、图上给定）。
  tour:
  - target: '[data-help="chars-import"]'
    text: Excel、QIF，或直接从问渠 CAD 的检验气泡发来。
- id: spec
  text: 编写检验规程：每个特性的方法、量具、抽样和频次；CC / SC 由您标；用密码发布。
  to: /quality/characteristics
  expect: 检验规程发布并固定；修改就出新版本。
- id: fai
  text: 从检验规程发起首件检验报告，录入实测值并签字。
  to: /quality/characteristics
  expect: 表 3 由代码判合格、不合格或未知；不合格的报告会提议开不合格品报告。
  tour:
  - target: '[data-help="chars-compare"]'
    text: 新版图纸与旧版比对；只有改动的特性要重做首件。
blocks:
- text: 上下限由代码按 ISO 286、ISO 2768 算；算不出的标未知并写明原因。
  test: tests/test_characteristics.py::test_limits_each_way_and_unknown_with_the_reason
- text: AI 从 PDF 读出的特性，必须人核对后清单才能接受；有未知上下限的检验规程发布不了。
  test: tests/test_characteristics.py::test_ai_read_items_need_a_person_and_unknown_limits_block_release
- text: 首件报告每个特性都判定了才能签字；量具过了校准期，结果判未知。
  test: tests/test_first_article.py::test_equipment_out_of_calibration_is_unknown
- text: 问渠 CAD 发来的清单是草稿；它能取回每个气泡的判定结果。
  test: tests/test_char_sync.py::test_cad_sends_a_list_and_reads_results
questions:
- q: 问渠 CAD 怎么把清单发过来？
  a: 它的 *检验气泡* 命令给图上的尺寸、公差和粗糙度编号；*发送特性* 用允许 *chars:send* 的令牌发来；*取回检验结果* 按首件判定给气泡上色。
- q: 首件检验报告包括什么？
  a: 按 AS9102 排的三张表：零件；产品（材料、特殊工艺、试验和数控程序）；特性。可导出 PDF 和 Excel。
---

每次检验都从这张图纸的同一份清单取特性，所以同一个特性在来料检验、过程检验和首件里编号和上下限都一致。检验规程规定每个特性怎么检；它要用密码发布，发布后固定。
