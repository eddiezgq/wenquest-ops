---
title: 出厂报告（COA）与隔批检验
group: Quality
order: 14
summary: 供应商的出厂报告变成数据，并对照检验计划核对；一般特性挣得资格后可以隔批检验。
video: coa-and-skip-lot
needs: quality:view
try:
- id: coa
  text: 以 **周静**（质量）的身份登录。打开一次来料检验，在 *出厂报告（COA）* 里添加供应商的报告，*用 AI 读取*，对照原件核对数值后保存。
  to: /quality/iqc
  expect: 每个数值经人核对后才与检验计划的上下限比较。
  tour:
  - target: '[data-help="iqc-tabs"]'
    text: 从这里打开一次检验；出厂报告在检验页上。AI 读取，人核对，代码比较。
- id: skip
  text: 在来料检验设置里设定隔批规则（连续多少批合格才有资格，之后每 N 批检一批）。
  to: /quality/iqc
  expect: 在检验页上由代码建议切换，由人确认。
  tour:
  - target: '[data-help="iqc-tabs"]'
    text: 隔批规则在设置页签里：企业设定之前不启用，只适用于计划里标为隔批的特性。
blocks:
- text: 供应商物料是否挣得或失去隔批资格由代码算。
  test: tests/test_coa_skiplot.py::test_skip_lot_rules_by_hand
- text: 出厂报告读出的数值经人核对后才与计划比较。
  test: tests/test_coa_skiplot.py::test_coa_read_checked_then_compared
questions:
- q: 哪些特性可以隔批？
  a: 只有计划里标了隔批的一般特性；严重和主要特性每批都检。
- q: 出现不合格会重置隔批吗？
  a: 批次被拒收，或隔批特性检出不合格时，代码建议恢复每批都检，由人确认；之后重新累计资格。
---

供应商随货附出厂报告。作为数据保存后，可以看趋势，也能和自己的实测比较。隔批检验奖励记录好的供应商：一般特性少检几批，一出不合格就回到每批检。
