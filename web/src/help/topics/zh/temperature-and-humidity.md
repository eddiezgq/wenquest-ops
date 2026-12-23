---
title: 温湿度
group: Quality
order: 60
summary: 仓库传感器的报告，按您的限值判定，可以每天、每周或每月签一次。
needs: quality:view
try:
  - id: limits
    text: 以 **周静**（质量）登录，打开“温湿度”，再选“设置”。写一类，例如名称“温度”、字样 TEMP 和您的限值，指定签字人，写明原因，选择“保存”。
    to: /quality/environment?tab=settings
    expect: 页面显示已保存。
    tour:
      - target: '[data-help="environment-settings"]'
        path: /quality/environment?tab=settings
        text: 您自己的限值、最长多久没有读数、谁签字、还通知谁。每次修改都连同原因保留。
blocks:
  - text: 有读数缺失的一天，绝不会判为通过。
    test: tests/test_environment.py::test_missing_data_are_never_a_pass
  - text: 只有您指定的人能签字；有警告时要写明做了什么。
    test: tests/test_environment.py::test_the_named_person_signs_and_a_warning_needs_words
  - text: 读数超限时会自动打开调查，并通知您指定的人。
    test: tests/test_environment.py::test_out_of_limits_opens_an_investigation_and_tells_people
  - text: 按周签时，签一次就管这七天。
    test: tests/test_environment.py::test_a_week_is_signed_once
  - text: 监控系统的每周邮件，和手动上传文件一样读入。
    test: tests/test_environment.py::test_the_weekly_mail_is_read_like_a_file
questions:
  - q: 每周邮件到了，却没有读入，怎么回事？
    a: “设置”里的“用邮件收每周报告”列出最近几封邮件和原因。导出文件要以 CSV 附件的形式附在邮件里。
  - q: 一天通不通过，是 AI 判的吗？
    a: 不是。由固定规则把每个读数和您的限值比较。
  - q: 签完字以后又来了新读数怎么办？
    a: 如果改变了结果，会出新的一版重新签字；签过的那版保持原样。
---

在页面上传监控系统导出的文件（CSV）。每个读数只存一次，同一个文件传两次也没关系。一天过完以后，报告会出现在签字人的看板和待办里。

## 四种结果

- **通过**：每个传感器都有数据，读数都在警告线以内。
- **通过，有警告**：有读数到了警告线。
- **数据不全**：某个传感器没有数据，或中断时间超过您的设定。
- **不合格**：有读数超限。调查就是一张不合格报告，传感器、时间和读数已经填好。

## 多久签一次

在“设置”里选多久签一次。每一天仍按同样的规则判定。

- **每天**：每天一份，逐天签。
- **每周一次**：从星期日到星期六，数据到齐后就可以签。一次口令、一段说明，管这七天。到星期二还缺数据的日子，按“数据不全”出报告。
- **每月一次**：没有问题的周等到月底一起签；有警告、不合格或缺数据的周当周就签。

不管多久签一次，读数超限都会马上打开调查。

传感器如果应当按固定间隔上报，也在这里填。上报太少的传感器会列在报告里，比如校准后设置被恢复出厂。

## 用邮件收每周报告

系统开通了收邮件时，在“设置”的“用邮件收每周报告”里生成一个地址，在监控系统里把它加为每周报告的收件人。邮件附带的 CSV 文件会自动读入。

## 自动采集

在“设置”里生成一个地址，交给监控系统的管理员。之后每个读数一产生就会发过来。某个传感器当天第一次到警告线，通知签字人；第一次超限，
通知您指定的所有人，并马上打开调查。

## 周报

“按周”里是每个传感器每天的最高和最低读数。可以下载 PDF，里面附每天的审核，也可以复制邮件正文。
