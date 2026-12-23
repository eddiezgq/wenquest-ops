---
title: 看板
group: Daily work
order: 1
summary: 一眼看清整个业务，还有给访客看的大屏。
video: dashboard
try:
  - id: as-of
    text: 以 **王丹**（负责人）登录，打开“看板”。在较宽的窗口里，读一读页面标题旁边的那行字。
    to: /
    expect: “截至”某一天，以及最近一次读取 ERPNext 的时间。
    tour:
      - target: '[data-help="dashboard-asof"]'
        text: 数字统计到哪一天，以及 WenQuest Ops 最近一次读取 ERPNext 的时间。
  - id: chain
    text: 在“从采购订单到付款”中，点击一个显示为红色的环节。
    to: /
    expect: 显示该环节卡住内容的页面，例如已过要求到货日期的采购订单。
    tour:
      - target: '[data-help="dashboard-chain"]'
        text: 每个环节显示当前在那里的内容。红色表示有东西卡住了。投诉和召回显示在链的末端上方。
  - id: lights
    text: 回到看板。把鼠标移到“采购”灯的数字上，然后点击这盏灯。
    to: /
    expect: 先显示它所依据的数字以及绿色和黄色目标值；点击后页面滚动到采购面板。
    tour:
      - target: '[data-help="dashboard-lights"]'
        text: 绿色表示达标，黄色表示需要留意，红色表示需要处理，灰色表示数据不足。
      - target: '[data-help="dashboard-panels"]'
        text: 业务的每个部分一个面板，有关键数字、曲线以及背后的记录。
  - id: waiting
    text: 找到“等待处理”，点击“逾期的质量事项”。
    to: /
    expect: “逾期的质量事项”显示为红色，因为演示纠正措施中有一个步骤已过期。点击后打开“质量”。
    tour:
      - target: '[data-help="dashboard-waiting"]'
        text: 等您处理的事项。红色的已逾期。
  - id: brief
    text: 选择“每日简报”。
    to: /
    expect: 最新一份简报及其日期，内容根据记录写成。
    tour:
      - target: '[data-help="dashboard-brief"]'
        text: 每天早上 7:30（公司时间）生成。每个角色看到自己那一部分。
        elsewhere: WenQuest Ops 写好今天的简报后，每日简报会出现在这里。
  - id: big-screen
    text: 选择“大屏”。按向右方向键，再按空格键暂停，然后按 Esc 退出。
    to: /
    expect: 大号字体，每次换一个画面，不显示金额，也不显示客户或供应商名称。
    tour:
      - target: '[data-help="dashboard-wall"]'
        text: 适合放在办公室或车间电视上的看板。
  - id: targets
    text: 在页面底部打开“目标与大屏”。
    to: /
    expect: 每盏灯各有一个绿色值和一个黄色值，还有访客模式开关。
    tour:
      - target: '[data-help="dashboard-targets"]'
        text: 只有负责人能看到这里。在您保存自己的数值之前，这些值只是起点。
  - id: sales-view
    text: 退出登录，再以 **赵磊**（销售）登录。打开“看板”。
    to: /
    expect: 只有销售、发货和库存三盏灯，没有财务面板，也没有“目标与大屏”。
blocks:
  - text: 每个角色只看到自己的指示灯和面板；默认只有负责人能看到财务。
    test: tests/test_overview.py::test_what_each_role_sees
  - text: 背后没有数据的指示灯是灰色的，绝不会是绿色。
    test: tests/test_overview.py::test_overview_for_the_owner
  - text: 只有负责人能修改目标和访客模式。
    test: tests/test_overview.py::test_overview_api
  - text: 不是数字的目标值会被拒绝。
    test: tests/test_overview.py::test_review_fixes
  - text: 在访客模式下，大屏不显示任何金额，只显示占比、数量和曲线走势。
    test: tests/test_overview.py::test_wall_and_settings
  - text: 质量首页每批只算一次，并写明哪些没能计入。
    test: tests/test_lots_bought.py::test_the_quality_page_counts_and_says_what_it_left_out
  - text: 每家企业自己选菜单；回到这个选择的入口不能隐藏。
    test: tests/test_lots_bought.py::test_the_api_the_menu_and_the_first_page
questions:
  - q: 我们的首页是质量，不是订单和收款，为什么？
    a: 还没有从 ERPNext 读到订单或发货。企业负责人可以在左上角菜单的“选择菜单”里选首页。
  - q: 为什么某盏灯是灰色的？
    a: 数据不足以判定，例如销售的订单不满 8 周，或生产还没有放行任何批次。
  - q: 数字有多新？
    a: WenQuest Ops 每 5 分钟读取一次 ERPNext。看板每分钟检查一次有没有新数字，有变化的数字会亮一下。
  - q: 目标由谁设定？
    a: 由负责人在看板底部的“目标与大屏”中设定。只保存与起点不同的数值。
---

看板把整个业务一次呈现出来。上面的每个数字都是 WenQuest Ops 根据 ERPNext 和它自己的记录统计出来的；没有任何估算，
背后没有数据的数字显示“未知”。每次与 ERPNext 同步（每 5 分钟）之后它会自动刷新；有变化的数字会短暂亮一下。

![演示公司的看板](img/dashboard.webp)

**从采购订单到付款。** 这是业务链：采购订单、收货、来料检验、库存、生产、放行、发货、开票和收款。每个环节显示当前在那里的内容；
红色的环节有东西卡住了（采购订单已过要求到货日期、批次等待太久、订单延误、发票逾期未付）。点击环节即可打开。
客户退回的投诉和召回显示在链的末端上方。

**指示灯。** 业务的每个部分一盏灯。颜色由一个数字和贵公司的目标决定：

| 指示灯 | 依据的数字 |
| --- | --- |
| 销售 | 本周订单与之前各周平均值的比较 |
| 发货 | 最近 30 天按时发货的销售订单 |
| 库存 | 未结订单缺货的物料 |
| 采购 | 最近 30 天按时收货的采购订单行 |
| 生产 | 最近 30 天放行、且没有步骤不合格的批次 |
| 质量 | 逾期的质量事项：纠正预防措施步骤、投诉上报期限、校准 |
| 财务 | 应收账款中逾期部分的占比 |

绿色表示达标，黄色表示需要留意，红色表示需要处理，灰色表示数据不足。目标值只是起点：由负责人设定公司自己的目标。
把鼠标移到指示灯上可以看到它的目标。

**面板。** 业务的每个部分各有一个面板，包含关键数字、8 周、13 周或 26 周的曲线，以及背后的订单、物料或客户。
财务（发票、应收、应付）只显示给有权查看的人（默认是负责人）。

**等待处理。** 等您处理的事项：要阅读的文件、要确认的草稿、要放行的来料批次和生产批次、要批准的变更、风险文件和校准，
以及显示为红色的逾期质量事项。

**每日简报。** 每天早上 7:30（公司时间）系统会写一份简短的简报；用“每日简报”打开。

**大屏。** “大屏”把看板全屏显示在办公室或车间的电视上：大号字体，每 20 秒换一个画面（方向键切换，空格键暂停，F 键全屏，
Esc 退出）。访客模式默认开启，除非负责人关闭；在访客模式下，大屏不显示任何金额，也不显示客户或供应商名称：
只显示占比、数量和曲线走势。
