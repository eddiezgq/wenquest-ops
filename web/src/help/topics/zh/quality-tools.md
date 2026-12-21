---
title: 质量工具
group: Quality
order: 7
summary: 用您自己的记录生成帕累托图、直方图和散布图，并用检查表统计缺陷。
video: quality-tools
needs: quality:view
try:
  - id: pareto
    text: 以 **周静**（质量）登录。打开“质量工具”。在“帕累托图”标签页中，“统计”选 **检查表**，“按”选 **类别**，“表单”选 **包装台缺陷（演示）**。
    to: /quality/tools?tab=pareto
    expect: 各类别从多到少排列，并显示累计百分比；“纸箱压坏”排在第一，前几项合计占 80% 或以上。
    tour:
      - target: '[data-help="pareto-pick"]'
        text: 统计不合格品报告、来料检验不合格读数、投诉或检查表计数，可按物料、供应商、客户、特性或类别分组。
        elsewhere: 请先打开“帕累托图”标签页。
      - target: '[data-help="pareto-chart"]'
        text: 点击一根柱子，列出它背后的记录。
  - id: histogram
    text: 在“直方图”标签页中，选择 **BOX-12 · 纸板厚度 (incoming)**。
    to: /quality/tools?tab=histogram
    expect: 所有已签字读数的分布，以及检验计划的限值和平均值；旁边显示有多少落在限值之外，以及过程能力。
    tour:
      - target: '[data-help="hist-capability"]'
        text: 由代码计算。缺少任一限值时，过程能力显示为未知。
        elsewhere: 请先打开“直方图”标签页并选择一个特性。
  - id: sheet
    text: 在“检查表”标签页中，用 + 和 − 统计您在包装台看到的情况，输入您的密码，按“记录并签字”。
    to: /quality/tools?tab=sheets
    expect: 列表顶部出现一条新的计数记录，编号为 CS-…；该表单的帕累托图已包含它。
    tour:
      - target: '[data-help="sheets-record"]'
        text: 表单的每个类别都填一个整数；计数记录经签字后不能再修改。
        elsewhere: 请先打开“检查表”标签页。
blocks:
  - text: 所选类别没有值的记录单独成为一根柱子，即“not recorded”（未记录），绝不会被漏掉。
    test: tests/test_quality_tools.py::test_pareto_from_records
  - text: 计数记录用您的密码签字，只统计表单中的类别且只能是整数，永远不会被修改或删除；已停用的表单不再接受新的计数。
    test: tests/test_quality_tools.py::test_check_sheets
  - text: 相关性至少需要三对有变化的数据，否则为未知。它从不判断哪个值导致了另一个值。
    test: tests/test_quality_tools.py::test_rules
questions:
  - q: 数据从哪里来？
    a: 来自 WenQuest Ops 中已签字的记录——来料检验、不合格品报告、投诉、生产测量和检查表。任何数据都不需要录入两次。
  - q: 能按我们自己的缺陷类型统计不合格品报告吗？
    a: 能。在不合格品报告工作流中添加一个选项字段，例如“缺陷类型”（质量 → 工作流）；它会作为帕累托图的一个类别出现。
  - q: 怎样修改检查表的类别？
    a: 新建一个表单，并停用旧表单。表单会按创建时的样子保存，因此之前的计数记录含义不变。
---

“质量工具”页面用您已有的记录回答三个问题。**我们的问题大多出在哪里？** 帕累托图按物料、供应商、客户、特性或类别统计不合格品报告、来料检验不合格读数、投诉或检查表计数，从多到少排列，并显示累计占比；累计达到 80% 的前几根柱子，就是应该先着手的地方。**某个尺寸的分散程度如何？** 直方图显示某一特性所有已签字的读数及其限值，旁边是控制图计算出的过程能力。**两个尺寸是否一起变化？** 散布图把在同一件产品上测得的两个特性配成对，并给出相关性；它只说明二者一起变化，不说明原因。

检查表是一张由您自己定义类别的表单，用来统计人们看到的情况，例如包装台上的缺陷。每次计数都经签字并保存；它的帕累托图显示应该先处理哪个类别。
