---
title: Certificates of analysis and skip-lot
group: Quality
order: 14
summary: A supplier's certificate becomes data checked against the plan; general characteristics may be tested on one lot in N once earned.
video: coa-and-skip-lot
needs: quality:view
try:
- id: coa
  text: Sign in as **Jordan** (Quality). Open an incoming inspection, add the supplier's certificate under *Certificates of analysis*, *Read with AI*, check the values against the certificate and save.
  to: /quality/iqc
  expect: each value compared with the plan's limits only after a person checked it.
  tour:
  - target: '[data-help="iqc-tabs"]'
    text: Open an inspection from here; certificates are on its page. AI reads, a person checks, code compares.
- id: skip
  text: Set the skip-lot rule (lots in a row to qualify, then one lot in N) under incoming inspection settings.
  to: /quality/iqc
  expect: on an inspection, code suggests the switch and a person confirms it.
  tour:
  - target: '[data-help="iqc-tabs"]'
    text: 'The skip-lot rule is under the settings tab: off until the company sets it, and only for characteristics a plan marks skip-lot.'
blocks:
- text: Whether a supplier's item has earned skip-lot, and loses it, is worked out by code.
  test: tests/test_coa_skiplot.py::test_skip_lot_rules_by_hand
- text: A certificate is compared with the plan only after a person checked what was read from it.
  test: tests/test_coa_skiplot.py::test_coa_read_checked_then_compared
questions:
- q: Which characteristics may be skipped?
  a: Only those the plan marks skip-lot (general ones); critical and major ones are tested on every lot.
- q: Does a failed lot reset skip-lot?
  a: A rejected lot, or a skip-lot characteristic that does not conform, makes code suggest going back to every lot; a person confirms it, and the item qualifies again from there.
---

Suppliers send certificates of analysis with their lots. Kept as data, they show trends and can be compared with your own measurements. Skip-lot rewards a supplier with a good record: general characteristics are tested less often, and a failure brings back every lot.
