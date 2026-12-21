---
title: 报工与过程数据
group: Quality
order: 13
summary: 按批次、工序报工；设备发来的曲线和工艺参数，到达时由代码判定。
video: work-reports-and-process-data
needs: quality:view
try:
- id: report
  text: 打开 *报工*，扫批号，填工序、合格数、报废数和分钟数（数控工序再填程序），提交。
  to: /quality/work
  expect: 报工留存；报错的只能作废并写原因，不能改。
  tour:
  - target: '[data-help="work-report"]'
    text: 每做完一批报一次。换刀、换程序后有待检首件时，这里报不了合格数。
  - target: '[data-help="work-lot"]'
    text: 按工序看批次：合格、报废、报废率、每件工时和所用程序。
- id: process
  text: 打开 *过程数据*：给曲线设定判窗，查看工艺参数的报警信号。
  to: /quality/process
  expect: 曲线按判窗判定；工艺参数按西电规则检查；停线还是继续由您决定。
  tour:
  - target: '[data-help="process-windows"]'
    text: 曲线必须穿过、从某边进、从某边出或避开的判窗。
  - target: '[data-help="process-signals"]'
    text: 报警等人处理：停线或继续，并写明发现了什么。
blocks:
- text: 报废率和每件工时由代码算；作废的报工不计。
  test: tests/test_work_reports.py::test_summary_by_hand
- text: 曲线由代码按判窗判定；工艺参数违反判异规则就报警，由人处理。
  test: tests/test_process_data.py::test_machine_data_signals_and_decisions
- text: 报工只收批准过的程序；与上次不同的程序会触发待检首件。
  test: tests/test_cam_offsets.py::test_first_piece_rules
questions:
- q: 每件工时用在哪里？
  a: 用于估价（*本厂历史*）和排产看板的进度。
- q: 曲线由谁发来？
  a: 压机、焊机或测试台，使用允许 *process:send* 的令牌。
---

报工是车间做了什么的记录：批次、工序、合格多少、报废多少、用了多久。过程数据是设备加工时测到的数据。两者都按原样保存；判定由代码做，决定由人做。
