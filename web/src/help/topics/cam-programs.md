---
title: CAM programs and the machine
group: Quality
order: 15
summary: Programs from WenQuest CAM approved before they run; a check at the machine; characteristics tied to operations and tools; offsets, first pieces and probe results.
video: cam-programs
needs: quality:view
try:
- id: approve
  text: Sign in as **Jordan** (Quality). Open *CAM programs*; a program WenQuest CAM sent waits under *Waiting for approval*. Look at its text and approve it with your password.
  to: /quality/programs
  expect: the program approved; the version approved before is superseded.
  tour:
  - target: '[data-help="program-upload"]'
    text: Programs come from WenQuest CAM by themselves; one can also be added by hand.
- id: check
  text: Before running, paste the program read from the control (or its SHA-256) under *Check at the machine*.
  to: /quality/programs
  expect: '*Run* when it is the approved version; *Do not run* with the lines that differ; *Unknown* when there is no approved version.'
  tour:
  - target: '[data-help="program-check"]'
    text: One character different is a different program.
- id: loop
  text: Look at *First pieces to check*, *Offset proposals* and *On-machine probe results to confirm* on the same page, and decide each.
  to: /quality/programs
  expect: a first piece released, an offset approved for CAM to apply, probe results confirmed into SPC.
  tour:
  - target: '[data-help="first-pieces"]'
    text: After a tool, program or fixture change, good parts wait for a passing first piece.
  - target: '[data-help="offsets"]'
    text: An offset counts only once approved; a failed check cannot be approved.
  - target: '[data-help="probe"]'
    text: Probe values judged by code; counted only once confirmed.
  - target: '[data-help="cam-operations"]'
    text: Which operation and tool finish each characteristic, from WenQuest CAM.
blocks:
- text: A program is approved with a password and never changed afterwards; changing one F word fails the check at the machine, and a lot records only an approved program.
  test: tests/test_cam_programs.py::test_approve_check_and_report
- text: Characteristics are tied to operations and tools by code; one without features is not tied, never guessed.
  test: tests/test_cam_operations.py::test_housing_table_matches_the_hand_count
- text: An offset proposal that is not approved does not reach the machine; a failed check cannot be approved.
  test: tests/test_cam_offsets.py::test_an_offset_counts_only_once_approved
- text: Probe results are judged per ISO 14253-1 with the probe's uncertainty and count only once confirmed.
  test: tests/test_probe.py::test_results_wait_to_be_confirmed
questions:
- q: What is a program's identity?
  a: The SHA-256 of its text with line breaks and trailing blanks made uniform, as WenQuest CAM computes it. Saving the file on Windows does not change it; changing one digit does.
- q: Does WenQuest Ops write to the machine?
  a: No. It approves and checks; WenQuest CAM or the DNC puts programs and offsets on the machine and reports back what it did.
---

WenQuest CAM (in WenQuest CAD) makes the programs; quality decides which may run. Each released program is a controlled document identified by its hash. Lots record the program they ran with, and every change of tool, program or fixture asks for a first piece. The calls WenQuest CAM uses are in docs/integration-api.md, chapter 4.
