---
title: Temperature and humidity
group: Quality
order: 60
summary: One report a day from your warehouse sensors, judged by your limits and signed by the person you name.
needs: quality:view
try:
  - id: limits
    text: Sign in as **Jordan** (quality) and open **Temperature and humidity**, then **Settings**. Write one kind, for example Temperature with the word TEMP and your limits, name who signs, give a reason and choose **Save**.
    to: /quality/environment?tab=settings
    expect: The page says that the settings are saved.
    tour:
      - target: '[data-help="environment-settings"]'
        path: /quality/environment?tab=settings
        text: Your own limits, the longest time without a reading, who signs and who else is told. Every change is kept with its reason.
blocks:
  - text: A day with missing readings is never a pass.
    test: tests/test_environment.py::test_missing_data_are_never_a_pass
  - text: Only the person you name can sign, and a warning needs a note about what was done.
    test: tests/test_environment.py::test_the_named_person_signs_and_a_warning_needs_words
  - text: A reading out of limits opens an investigation by itself and tells the people you named.
    test: tests/test_environment.py::test_out_of_limits_opens_an_investigation_and_tells_people
questions:
  - q: Does AI decide whether a day passes?
    a: No. Fixed rules compare each reading with your limits.
  - q: What if readings arrive after a day was signed?
    a: If they change the result, a new revision of the day opens for signature. The signed one stays as it is.
---

Load the export of your monitoring system (CSV) on the page. Each reading is stored once, so loading a file twice does no
harm. When a day is over, its report appears on the dashboard and in the to-do list of the person who signs.

## The four results

- **Passed**: every sensor reported and every reading is inside the warning levels.
- **Passed with Warning**: a reading reached a warning level.
- **Incomplete data**: a sensor sent nothing, or was silent longer than you allow.
- **Failed**: a reading is out of limits. The investigation is a nonconformance report with the sensor, times and readings
  filled in.

## Readings that arrive by themselves

Under *Settings*, make an address and give it to the administrator of your monitoring system. Each reading then arrives
the moment it is taken. The signer is told the first time a sensor reaches a warning level that day; everyone you named
is told the first time a reading is out of limits, and the investigation opens at once.

## The week

The *Week* tab shows the highest and lowest reading of each sensor and day. You can download it as a PDF with the review of
each day, and copy the text for the email.
