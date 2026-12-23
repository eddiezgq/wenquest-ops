---
title: Documents already in force
group: Documents
order: 3
summary: Bring in the documents you approved before you started here, with one signature.
try:
  - id: draft
    text: Sign in as **Jordan** (quality). On **To review**, open a procedure or form and choose **Confirm**, so that it is a draft with a number and a version.
    to: /documents?tab=review
    expect: The status is Draft, and the Approval box also offers "It was approved before and is in force already".
  - id: list
    text: Sign in as **Dana** (owner) and open **Documents already in force**. Read the line of the draft.
    to: /documents/in-force
    expect: Number, version, title and effective date as in the file. Red text says what stops it; amber text is only a remark.
    tour:
      - target: '[data-help="in-force-list"]'
        path: /documents/in-force
        text: The confirmed drafts. Compare them with your own master list.
        elsewhere: Confirm a procedure or form first; the list shows drafts only.
  - id: sign
    text: Tick the draft, write where its original approval is, enter your password and choose **Sign**.
    expect: The document is effective with its own date, and the signature stands under Signed.
    tour:
      - target: '[data-help="in-force-sign"]'
        path: /documents/in-force
        text: One signature for all the ticked documents. It names where the original approvals are.
        elsewhere: The box is there when a document waits and your role may sign.
blocks:
  - text: Whoever uploaded or confirmed the documents signs for them only with a reason, which stays with the signature; new revisions are still approved by someone else.
    test: tests/test_documents_in_force.py::test_one_person_may_sign_and_says_why
  - text: Whoever uploaded or confirmed a document cannot sign for it.
    test: tests/test_documents_in_force.py::test_one_signature_brings_the_list_in_force
  - text: A document with a remark, such as another version printed on its cover, comes in only with a reason. The reason stays in its history.
    test: tests/test_documents_in_force.py::test_remarks_need_a_reason_and_stay_in_the_history
  - text: Two versions of one number cannot both come in as the version in force.
    test: tests/test_documents_in_force.py::test_what_stops_a_document
  - text: Once this page is closed, a new document comes in by approval only.
    test: tests/test_documents_in_force.py::test_closed_means_approval_only
questions:
  - q: The file shows no effective date. What do I do?
    a: If your master list has the date, open the document and add it before signing. If nobody knows it, sign with a remark; the document then has no next review date until someone records a review.
  - q: Do people have to read these documents again?
    a: No. Signing the list asks nobody to read anything. People you add as readers afterwards are asked.
  - q: Our specifications have versions and approvals too. Can they work like procedures?
    a: Yes. On My reading, Settings, tick Needs approval for that type and save. Specifications that were only kept until then appear in this list.
---

A company that starts here already has approved documents. They do not need a second approval. They need to come in as
they are, with their own dates, and someone has to answer for the list being right.

## Before you sign

1. Set your number formats on the **Problems** tab, so that number, version and type are read from the files.
2. Import the files and classify them. Where the file name and the title block give the same number and version, you
   can confirm the files together. Open the others one by one.
3. Keep older versions as obsolete on the **Problems** tab.

## Sign once

The list shows every confirmed draft. Compare it with your own master list. The signature covers the documents you
tick and records where the original approvals are. Each file is frozen exactly as it is.

A version approved for a later day comes in as approved. It takes effect on its day and replaces the one in force.

## Close the page

When everything in force is in the library, close the page with a reason. It can be opened again, also with a reason,
and both are recorded.
