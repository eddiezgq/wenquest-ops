---
title: Temperature and humidity
group: Quality
order: 60
summary: Reports from your warehouse sensors, judged by your limits and signed by the day, the week or the month.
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
  - text: By the week, one signature covers all seven days.
    test: tests/test_environment.py::test_a_week_is_signed_once
  - text: The weekly mail of the monitoring system is read like a file you load.
    test: tests/test_environment.py::test_the_weekly_mail_is_read_like_a_file
questions:
  - q: The weekly mail came but nothing was read. Why?
    a: "Under *Settings*, *Weekly report by email* shows the last mails and the reason. The export has to be attached as a CSV file."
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

## How often you sign

Under *Settings*, choose how often the reports are signed. Every day is still judged by the same rules.

- **Every day**: each day waits for a signature.
- **Once a week**: the week runs from Sunday to Saturday and can be signed when all its data are here. One password and
  one note cover the seven days. If data are still missing on Tuesday, those days are reported as incomplete.
- **Once a month**: weeks without a finding wait until the month is over and are signed together. A week with a warning,
  a failure or missing data is signed at once.

A reading out of limits opens an investigation as soon as it is known, however often you sign.

If your sensors should report at a fixed interval, enter it there too. Sensors that report less often are listed in the
report, for example after a calibration reset their settings.

## The weekly report by email

If your system can receive email, make an address under *Settings*, *Weekly report by email*, and add it as a recipient of
the weekly report in your monitoring system. The CSV file attached to the mail is loaded by itself.

## Readings that arrive by themselves

Under *Settings*, make an address and give it to the administrator of your monitoring system. Each reading then arrives
the moment it is taken. The signer is told the first time a sensor reaches a warning level that day; everyone you named
is told the first time a reading is out of limits, and the investigation opens at once.

## The week

The *Week* tab shows the highest and lowest reading of each sensor and day. You can download it as a PDF with the review of
each day, and copy the text for the email.
