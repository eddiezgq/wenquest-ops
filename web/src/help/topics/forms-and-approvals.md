---
title: Forms and approvals
group: Daily work
order: 5
summary: 'Office forms with an approval route: purchase requests, leave, expenses and more; your to-do list, notices, and AI drafting a form you check.'
video: forms-and-approvals
try:
- id: setup
  text: 'In a company without forms yet, *Forms and approvals* opens with *Set up the office forms*: tick the forms, name who approves when no manager or role is set, and sign once.'
  to: /forms
  expect: the ticked forms under *Start a form*, ready for everyone.
- id: template
  text: Sign in as **Dana** (Owner). Open *Forms and approvals*, add the ready-made *Purchase request* under *Ready-made form types*, then have someone who did not edit it enable it with their password.
  to: /forms
  expect: the form type enabled, version 1, fixed from now on.
  tour:
  - target: '[data-help="forms-types"]'
    text: Every form type with its version; the ready-made ones are added from here. A change is a new version.
- id: start
  text: Start a purchase request, or type what you need under *Draft with AI* and check the draft before you submit it.
  to: /forms
  expect: the form under approval, waiting at its first step; nothing was submitted for you.
  tour:
  - target: '[data-help="forms-start"]'
    text: 'Start any enabled form here. With AI on, *Draft with AI* appears here too: it fills in a draft; you check every field and submit it yourself.'
- id: decide
  text: Sign in as the approver, open *To do*, open the form and approve it with your password, send it back, hand it over or add an approver.
  to: /todo
  expect: the form moves to the next step; the applicant gets a notice.
  tour:
  - target: '[data-help="todo-list"]'
    text: Everything waiting on you, from every module, earliest due first.
  - target: '[data-help="notices"]'
    text: 'Notices: submitted, approved, sent back, reminders and escalations.'
- id: monitor
  text: 'Back on *Forms and approvals*, look at *Process monitoring*: how many are under approval, overdue, and where they wait.'
  to: /forms
  expect: counts per form type and the steps where forms wait longest.
  tour:
  - target: '[data-help="forms-mine"]'
    text: Your forms by tab. Once forms are running, *Process monitoring* appears below; its counts are worked out by code.
blocks:
- text: The ready-made forms are enabled together with one signature, or not at all; a form someone changed still needs another person's signature.
  test: tests/test_forms.py::test_office_forms_in_one_step
- text: When no manager or role is set, the person named under *Set up* approves; nobody approves their own form.
  test: tests/test_forms.py::test_who_approves_when_nobody_is_set
- text: A form type is checked before it can be enabled, enabled by someone who did not edit it, and fixed after that.
  test: tests/test_forms.py::test_configuration_is_checked
- text: Each approval step is signed with the approver's password and follows the route the form type sets; an approved purchase request becomes an ERPNext material request draft that a person confirms in Drafts.
  test: tests/test_forms.py::test_a_purchase_request_through_its_route
- text: Rejecting or sending back needs a reason; a withdrawn form cannot be decided.
  test: tests/test_forms.py::test_returned_rejected_withdrawn
- text: 'AI only drafts a form: the person checks it and submits it; an AI summary using a number that is not in the records is not shown.'
  test: tests/test_forms_ai_bots.py::test_ai_drafts_a_form_and_the_person_submits_it
- text: Chat group bots get only the kind of notice, the form name, its number and a link.
  test: tests/test_forms_ai_bots.py::test_chat_bots_get_title_number_and_link_only
questions:
- q: Can a form go to someone outside WenQuest Ops?
  a: No. Approvers are people with an account here. Emails and chat bots only point to the form; the decision is made here after signing in.
- q: Are nonconformances and CAPA forms too?
  a: No. They keep their own pages with their own rules (decided 2026-12-14); forms are for office work.
---

Forms replace the paper and chat approvals of an office: a purchase request, leave, an expense claim, a meeting's actions. A form type sets the fields, who approves, in what order and on what condition (for example, over an amount). *To do* gathers everything waiting on you from every module; *Notices* tells you what happened to your forms. Email and chat-group notices are off until the owner turns them on in the *Integration centre*.
