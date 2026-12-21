---
title: Control plans
group: Quality
order: 12
summary: Operation by operation, what is checked, how, how often and what to do when it fails; drafted from the flow chart, PFMEA, inspection spec or WenQuest CAM, and kept current by 8D.
video: control-plans
needs: quality:view
try:
- id: draft
  text: Sign in as **Jordan** (Quality). Open *Control plans*, start a new one and draft rows from the flow chart and the inspection spec (or tick *from WenQuest CAM*).
  to: /quality/control-plans
  expect: rows per operation; what the sources do not say is left for you.
  tour:
  - target: '[data-help="control-plans"]'
    text: Every plan with its version; *New control plan* opens the form where you choose the sources.
- id: approve
  text: Fill method, frequency and reaction plan on every row, then have someone who did not edit the plan approve it with their password.
  expect: the plan fixed with a fingerprint; a change is a new version.
  tour:
  - target: '[data-help="cp-rows"]'
    text: A row without method, frequency or reaction blocks approval.
  - target: '[data-help="cp-approve"]'
    text: Approval is signed by someone who did not own or edit the plan.
- id: lot
  text: 'For a lot, open *Checks for a lot*: what is due comes from the work reports; record each check.'
  expect: checks due and done per row; a failed check shows the reaction plan and can open a nonconformance.
  tour:
  - target: '[data-help="cp-lot"]'
    text: Due checks worked out from pieces, hours and shifts reported.
blocks:
- text: How many checks are due is worked out by code from the work reports.
  test: tests/test_control_plans.py::test_due_by_hand
- text: An 8D completes only when D7 links each controlled document to a new version that passes its check, or a reason someone else signed; a CAM program revision counts for the CAM template.
  test: tests/test_writeback.py::test_write_back_checked_by_code
- text: Drafted from WenQuest CAM's operations table, the rows follow the characteristics each operation finishes, and cannot be approved until a person fills method, frequency and reaction.
  test: tests/test_cam_plan.py::test_control_plan_skeleton_from_cam
questions:
- q: What does an 8D change here?
  a: If the root cause was in how often something is checked, D7 links to the new control plan version, and code checks that it really checks something more or less often than before.
- q: Can AI write the reaction plan?
  a: It may draft one, marked as written by AI and not checked; the plan is approved only by a person.
---

A control plan is the operating list for process inspection. It is drafted from what the company already has, completed by a person, approved by someone else, and then drives the checks of each lot.
