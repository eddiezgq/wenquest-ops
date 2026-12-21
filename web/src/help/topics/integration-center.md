---
title: Integration centre
group: Quality
order: 16
summary: Tokens for machines and systems, event receivers (webhooks), email and chat-group notices, AI agents through MCP, and QuickBooks.
video: integration-center
needs: integrations:manage
try:
- id: webhook
  text: Sign in as **Dana** (Owner). Open the *Integration centre* and register an event receiver with its https address; keep the secret shown once.
  to: /integrations
  expect: the receiver listed; events sent to it in order, signed, retried when it fails.
  tour:
  - target: '[data-help="integration-center"]'
    text: Everything that talks to WenQuest Ops, in one place.
  - target: '[data-help="webhook-new"]'
    text: Off unless you register one.
- id: notices
  text: Turn on email notices with your mail server, and add a chat-group bot if the company uses one.
  to: /integrations
  expect: notices carry only the form name, number and a link.
  tour:
  - target: '[data-help="notice-email"]'
    text: Each person can turn their own emails off.
  - target: '[data-help="notice-bots"]'
    text: Teams, Slack, WeCom, DingTalk or Feishu, through an incoming webhook.
blocks:
- text: Only a hash of a token is kept; a token used for something it may not do is refused, and every call is logged.
  test: tests/test_integration_api.py::test_machine_interface
- text: Emails go only when the owner turned them on.
  test: tests/test_todo_notices.py::test_email_only_when_the_owner_turns_it_on
questions:
- q: Which permissions can a token have?
  a: Send measurements, production steps, process data, PLM parts, characteristics (WenQuest CAD), CAM programs and machine data (WenQuest CAM), training records, read events, and MCP read or draft for AI agents — each ticked separately.
- q: Can an AI agent change records through MCP?
  a: No. With *mcp:draft* it makes drafts that wait for a person; it never does more than the person it acts for may.
---

The integration centre is where the owner decides what may talk to WenQuest Ops and what it sends out. Nothing goes out until a receiver, a mail server or a bot is set up; every call in is logged with its token. The interface description is docs/integration-api.md.
