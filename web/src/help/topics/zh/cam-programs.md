---
title: 数控程序与机床
group: Quality
order: 15
summary: 问渠 CAM 的程序批准后才能用；上机核对；特性对到工序和刀具；刀补、首件和在机测量。
video: cam-programs
needs: quality:view
try:
- id: approve
  text: 以 **周静**（质量）的身份登录。打开 *数控程序*；问渠 CAM 发来的程序在 *待批准* 里。看过全文后用密码批准。
  to: /quality/programs
  expect: 程序已批准；之前批准的版本被取代。
  tour:
  - target: '[data-help="program-upload"]'
    text: 程序由问渠 CAM 自动发来；也可以手工添加。
- id: check
  text: 开机前，在 *上机核对* 里粘贴从机床读出的程序（或它的 SHA-256）。
  to: /quality/programs
  expect: 与批准版一致显示 *可以开机*；不一致显示 *不得开机* 并列出不同的行；没有批准版显示 *未知*。
  tour:
  - target: '[data-help="program-check"]'
    text: 差一个字符就是不同的程序。
- id: loop
  text: 在同一页查看 *待检首件*、*刀补提议* 和 *待确认的在机测量结果*，逐项处理。
  to: /quality/programs
  expect: 首件放行、刀补批准后交 CAM 上机、在机测量结果确认后进入 SPC。
  tour:
  - target: '[data-help="first-pieces"]'
    text: 换刀、换程序、换夹具后，合格数要等首件合格才能报。
  - target: '[data-help="offsets"]'
    text: 刀补批准后才算数；有一条检查不通过就批不了。
  - target: '[data-help="probe"]'
    text: 在机测量值由代码判定；确认后才计入。
  - target: '[data-help="cam-operations"]'
    text: 每个特性由哪道工序、哪把刀最终加工，来自问渠 CAM。
blocks:
- text: 程序用密码批准，之后不可改；改一个 F 值上机核对就不过；批次只记批准过的程序。
  test: tests/test_cam_programs.py::test_approve_check_and_report
- text: 特性对工序和刀具由代码算；没给加工面的不对，不猜。
  test: tests/test_cam_operations.py::test_housing_table_matches_the_hand_count
- text: 没批准的刀补到不了机床；有检查不通过的批不了。
  test: tests/test_cam_offsets.py::test_an_offset_counts_only_once_approved
- text: 在机测量结果按 ISO 14253-1 结合测头不确定度判定，确认后才计入。
  test: tests/test_probe.py::test_results_wait_to_be_confirmed
questions:
- q: 程序的“身份”是什么？
  a: 按问渠 CAM 的算法，把换行和行尾空白统一后，对全文算出的 SHA-256。在 Windows 上另存不会变，改一个数字就会变。
- q: WenQuest Ops 会直接写机床吗？
  a: 不会。它只负责批准和核对；程序和刀补由问渠 CAM 或 DNC 上机，并回报做了什么。
---

问渠 CAM（在问渠 CAD 里）出程序，质量决定哪个能用。每个放行程序都是受控文件，以哈希为身份。批次记下用了哪个程序；换刀、换程序、换夹具都要检首件。问渠 CAM 调用的接口见 docs/integration-api.md 第 4 章。
