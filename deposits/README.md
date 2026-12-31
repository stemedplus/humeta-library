# Deposits to review

Anyone can deposit an instrument in the STEMEd+ Commons Library's
[HuMeta Instrument Library collection](https://works.hcommons.org/collections/humetainstrumentlibrary/records)
without recommending it to this catalogue. Once a day, the **Instrument deposit check** workflow
(`scripts/check_instrument_deposits.py`) lists every public deposit in that collection that the catalogue
doesn't know about yet, in one issue labeled **instrument deposits**. A deposit is known when it is

- linked from an instrument record (`commons_records` in `instruments/*.json`),
- named in a **recommend instrument** issue, open or closed, or
- listed in [`reviewed.json`](reviewed.json).

The workflow adds a comment when new deposits arrive, so people watching this repository get an email. It
closes the issue when nothing is left and reopens it when something new arrives. Nothing is added to the
catalogue automatically.

## Marking a deposit reviewed

For a deposit that doesn't belong in the catalogue (not an instrument, a duplicate, a test), or that you're
waiting on the depositor about, add an entry to `deposits` in `reviewed.json` through a pull request:

```json
{"link": "https://doi.org/10.17613/abcde-12345", "decision": "not_an_instrument",
 "note": "A conference poster about the instrument; its paper is linked from the record instead.",
 "reviewed_by": "github-username", "reviewed_on": "2027-01-15"}
```

`decision` is one of `not_an_instrument`, `duplicate`, `waiting_for_depositor`, or `other`. `link` can be the
DOI link or the record's address (`https://works.hcommons.org/records/...`). Remove a `waiting_for_depositor`
entry once the depositor has recommended the instrument, so the deposit is checked again.

Run the check yourself with `python scripts/check_instrument_deposits.py`: it prints the list the issue
would show.
