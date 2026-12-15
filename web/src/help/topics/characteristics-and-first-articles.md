---
title: Characteristic lists and first articles
group: Quality
order: 11
summary: One list of characteristics per drawing, from Excel, QIF or WenQuest CAD; how each is inspected; and first article reports judged by code.
needs: quality:view
try:
- id: list
  text: Sign in as **Jordan** (Quality). Open *Characteristic lists*, import the Excel template or a QIF file (WenQuest CAD sends it directly), check the limits and accept the list.
  to: /quality/characteristics
  expect: each characteristic with its limits and how they were worked out (ISO 286, ISO 2768, given).
  tour:
  - target: '[data-help="chars-import"]'
    text: Excel, QIF, or straight from WenQuest CAD's inspection balloons.
- id: spec
  text: 'Make the inspection specification: method, gauge, sampling and frequency per characteristic; mark CC / SC yourself; release it with your password.'
  to: /quality/characteristics
  expect: the specification released and fixed; a change is a new version.
- id: fai
  text: Start a first article report from the specification, enter the measured values and sign it.
  to: /quality/characteristics
  expect: form 3 judged pass, fail or unknown by code; a failed report proposes a nonconformance.
  tour:
  - target: '[data-help="chars-compare"]'
    text: A new drawing revision is compared with the old one; only what changed needs a new first article.
blocks:
- text: Limits are worked out by code from ISO 286 and ISO 2768; one that cannot be worked out is unknown and says why.
  test: tests/test_characteristics.py::test_limits_each_way_and_unknown_with_the_reason
- text: Characteristics an AI read from a PDF must be checked by a person before the list can be accepted; unknown limits block releasing the specification.
  test: tests/test_characteristics.py::test_ai_read_items_need_a_person_and_unknown_limits_block_release
- text: A first article is signed only when every characteristic is judged; equipment out of calibration makes a result unknown.
  test: tests/test_first_article.py::test_equipment_out_of_calibration_is_unknown
- text: WenQuest CAD sends a list as a draft and reads back how each balloon was judged.
  test: tests/test_char_sync.py::test_cad_sends_a_list_and_reads_results
questions:
- q: How does WenQuest CAD send the list?
  a: Its *Inspection balloons* command numbers the dimensions, tolerances and roughness on the drawing; *Send characteristics* sends them with an access token allowed *chars:send*. *Inspection results* colours the balloons by the first article's judgement.
- q: What is in the first article report?
  a: 'Three forms laid out after AS9102: the part, the product (materials, special processes, tests and the CAM programs), and the characteristics. Exported as PDF and Excel.'
---

Every inspection takes its characteristics from one list per drawing, so the same characteristic has the same number and limits in incoming inspection, process checks and the first article. The inspection specification says how each is checked; it is released with a password and fixed.
