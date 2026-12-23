---
title: 在用文件入库
group: Documents
order: 3
summary: 开始使用之前就已批准的文件，核对清单后签一次字入库。
try:
  - id: draft
    text: 以 **周静**（质量）登录。在“待审核”标签页打开一份程序文件或表单，选择“确认”，让它成为有编号、有版本的草稿。
    to: /documents?tab=review
    expect: 状态是“草稿”，“批准”框里还多了一条“它以前批准过，已在使用”。
  - id: list
    text: 以 **王丹**（负责人）登录，打开“在用文件入库”，看这份草稿那一行。
    to: /documents/in-force
    expect: 编号、版本、标题和生效日期与文件一致。红字说明为什么还不能入库，黄字只是提示。
    tour:
      - target: '[data-help="in-force-list"]'
        path: /documents/in-force
        text: 已确认的草稿。请与您自己的主清单核对。
        elsewhere: 请先确认一份程序文件或表单；这里只列草稿。
  - id: sign
    text: 勾选这份草稿，写明原批准记录在哪里，输入密码，选择“签字”。
    expect: 文件变为“生效”，日期是它原来的日期；签字记录列在“已签字”下面。
    tour:
      - target: '[data-help="in-force-sign"]'
        path: /documents/in-force
        text: 勾选的文件一起签一次字，并写明原批准记录在哪里。
        elsewhere: 有文件等待、且您的角色可以签字时，才显示这个框。
blocks:
  - text: 上传或确认过这些文件的人自己签时，要写明为什么一个人就够，理由随签字留存；新版本仍由别人批准。
    test: tests/test_documents_in_force.py::test_one_person_may_sign_and_says_why
  - text: 上传或确认过某份文件的人，不能为它签字。
    test: tests/test_documents_in_force.py::test_one_signature_brings_the_list_in_force
  - text: 带提示的文件（例如封面印着另一个版本）要写明原因才能入库，原因留在它的历史里。
    test: tests/test_documents_in_force.py::test_remarks_need_a_reason_and_stay_in_the_history
  - text: 同一编号的两个版本不能都作为现行版入库。
    test: tests/test_documents_in_force.py::test_what_stops_a_document
  - text: 关闭这个入口后，新文件只能走批准。
    test: tests/test_documents_in_force.py::test_closed_means_approval_only
questions:
  - q: 文件上没有生效日期怎么办？
    a: 您的主清单里有，就先打开文件补上再签字。没人知道的，写明原因签字；这份文件在有人做过一次评审之前，没有下次评审日期。
  - q: 大家要把这些文件重新读一遍吗？
    a: 不用。签清单不会派阅读任务。之后您再加进来的阅读人才会收到任务。
  - q: 我们的规格也有版本和批准，能像程序文件一样管吗？
    a: 能。在“我的阅读”的“设置”里，给这个类型勾选“需要批准”并保存。此前只是保留的规格会出现在这个清单里。
---

开始使用时，公司手里已经有批准过的文件。它们不需要再批准一次，只需要原样入库、保留原来的日期，并且有人对清单的正确负责。

## 签字之前

1. 在“问题”标签页设好您的编号格式，系统就能从文件里读出编号、版本和类型。
2. 导入文件并分类。文件名和封面的编号、版本一致的，可以一起确认；其余的逐个打开。
3. 旧版本在“问题”标签页里选择“作废保留”。

## 签一次字

清单列出所有已确认的草稿。请与您自己的主清单核对。签字只管您勾选的文件，并写明原批准记录在哪里。每个文件都原样冻结。

已批准、但生效日在以后的版本，入库后是“已批准”，到那天自动生效，并取代现行版。

## 关闭入口

在用文件都进来以后，写明原因关闭这个入口。以后也可以写明原因重新打开；两次都有记录。
