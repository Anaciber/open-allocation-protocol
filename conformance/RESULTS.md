# Results board

Who has run `oap-check`, against what, and what came out. Anyone can add a row: run the checker with `--json report.json` and open an issue with the **Checker result** template, or send a pull request to this file. Rows are published as reported; a row is the reporter's statement, not a certification by this project.

A row may be anonymous ("a restaurant booking platform, sandbox"). Failures are as welcome as passes: they are what the checker is for.

| Date | System | Guarantee | Adapter | Passed | Failed | Skipped | Checker | Reported by | Notes |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-15 | OAP reference arbiter (Python, single node), this repository | software | usp-rest | 17 | 0 | 0 | 0.3.1 | project CI | Full run with the fault interface. |
| 2026-12-28 | OAP reference arbiter (Python, single node), this repository | software | usp-rest | 24 | 0 | 0 | 0.5.0 | project CI | Full run with the fault interface, annotations included. |
| 2026-12-15 | Same arbiter started with `--no-fence` | none | usp-rest | 0 | 2 | 0 | 0.3.1 | project CI | Only F1 and F2 run. Both report a double allocation, as intended: this row shows what a failure looks like. |

## Reading a row

- **Passed, failed, skipped** count the checks listed in [README.md](README.md). A skip means the system does not offer the call (for example reschedule) or the fault interface, not that it failed.
- **Guarantee** is `software` or `hardware` as the USP profile defines them, or `none` if the system does not claim the profile.
- No row is a claim of OAP conformance. See "What a pass means" in the README.

## Systems that do not speak USP

Most booking systems have their own API. Write an adapter of about fifty lines that maps your hold, release, book, get and cancel calls: start from [`adapters/template.py`](adapters/template.py), and see [`adapters/partial_example.py`](adapters/partial_example.py) for one that runs.
