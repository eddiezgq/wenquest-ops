---
title: Work reports and process data
group: Quality
order: 13
summary: Report each batch of work by lot and operation; machines send curves and process parameters that code judges as they come in.
video: work-reports-and-process-data
needs: quality:view
try:
- id: report
  text: Open *Work reports*, scan the lot, give the operation, good and scrap pieces and minutes (and the program for a CNC operation), and submit.
  to: /quality/work
  expect: the report kept; a wrong one is voided with a reason, never edited.
  tour:
  - target: '[data-help="work-report"]'
    text: One report per batch of work. A first piece waiting after a change stops good parts here.
  - target: '[data-help="work-lot"]'
    text: 'A lot per operation: good, scrap, scrap share, minutes per good piece and the programs used.'
- id: process
  text: 'Open *Process data*: set the windows for a curve, and look at the signals on process parameters.'
  to: /quality/process
  expect: curves judged against the windows; parameters checked with the Western Electric rules; you decide to stop the line or go on.
  tour:
  - target: '[data-help="process-windows"]'
    text: Windows a curve must pass through, come in across, go out across or avoid.
  - target: '[data-help="process-signals"]'
    text: 'Signals wait for a person: stop the line or go on, with what was found.'
blocks:
- text: Scrap share and minutes per good piece are worked out by code; voided reports do not count.
  test: tests/test_work_reports.py::test_summary_by_hand
- text: Curves are judged by code against their windows; a parameter breaking a rule raises a signal a person decides on.
  test: tests/test_process_data.py::test_machine_data_signals_and_decisions
- text: A work report names only an approved program, and a different program than last time opens a first piece to check.
  test: tests/test_cam_offsets.py::test_first_piece_rules
questions:
- q: Where do minutes per piece go?
  a: Into estimates (*Shop history*) and the scheduling board's progress.
- q: Who sends curves?
  a: A press, a welder or a test bench with an access token allowed *process:send*.
---

Work reports are the shop floor's record of what was made: lot, operation, how many good and scrap, how long. Process data are what machines measure while they work. Both are kept as they came; judgements are made by code and decisions by people.
