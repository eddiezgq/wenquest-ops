---
title: Scheduling board
group: Daily work
order: 7
summary: Jobs and their steps on a board per work centre; drag to move, code flags overlaps and late jobs.
video: scheduling
needs: production:draft
try:
- id: job
  text: Sign in as **Sam** (Operations manager). Open *Scheduling board* and make a job, by hand or *From a won estimate*, with its steps and minutes.
  to: /schedule
  expect: the job listed as not scheduled yet.
- id: place
  text: Press *Schedule all from now (suggestion)*, then drag a step to another time or work centre.
  to: /schedule
  expect: overlapping steps shown in red and jobs that finish after their due date flagged.
  tour:
  - target: '[data-help="schedule-board"]'
    text: One row per work centre; a step starting before the one before it ends is flagged.
blocks:
- text: Start and end times, overlaps and lateness are worked out by code.
  test: tests/test_schedule.py::test_plan_and_conflicts_by_hand
- text: Moves are kept, and progress comes from the work reports.
  test: tests/test_schedule.py::test_jobs_moves_and_progress
questions:
- q: Does it know our shifts?
  a: 'Not yet: times run on a continuous clock. Shift calendars come later.'
- q: Does a move change ERPNext?
  a: No. The board is a plan; ERPNext work orders are drafted separately.
---

The board lays out jobs, step by step, on the work centres. The suggestion places every step as early as its work centre and the step before it allow; you move what you know better. Nothing is decided for you: the board shows conflicts and lateness and leaves the choice to you.
