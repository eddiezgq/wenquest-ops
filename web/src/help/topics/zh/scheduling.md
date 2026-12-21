---
title: 排产看板
group: Daily work
order: 7
summary: 按工作中心排列任务和工序；拖动调整，代码标出冲突和延期。
video: scheduling
needs: production:draft
try:
- id: job
  text: 以 **孙明**（运营经理）的身份登录。打开 *排产看板*，手工或 *从中标的估价单* 新建任务，填工序和工时。
  to: /schedule
  expect: 任务出现在列表里，标“未排”。
- id: place
  text: 点 *从现在起自动排（建议）*，再把某道工序拖到别的时间或工作中心。
  to: /schedule
  expect: 重叠的工序标红，完工晚于交期的任务被标出。
  tour:
  - target: '[data-help="schedule-board"]'
    text: 每个工作中心一行；一道工序早于上一道结束就开始，会被标出。
blocks:
- text: 开始、结束时间，重叠和延期都由代码算。
  test: tests/test_schedule.py::test_plan_and_conflicts_by_hand
- text: 每次调整都留记录，进度取自报工。
  test: tests/test_schedule.py::test_jobs_moves_and_progress
questions:
- q: 它知道我们的班次吗？
  a: 暂时不知道：时间按连续时钟算。班次日历以后加。
- q: 在看板上拖动会改 ERPNext 吗？
  a: 不会。看板只是计划；ERPNext 工单另行起草。
---

看板把任务按工序排到各工作中心上。“自动排”的建议把每道工序排在工作中心和前一道工序允许的最早时间；您更清楚的地方自己拖。看板不替您做决定：它只标出冲突和延期，怎么排由您定。
