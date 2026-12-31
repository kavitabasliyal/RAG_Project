# Fact coverage

Coverage is taken from the processed scheme records, not from raw HTML.
Absent facts stay Gaps. The assistant must not invent them later.

Current snapshots (`fetched_at` 2026-12-31):

- Present on all five schemes: expense_ratio, exit_load, minimum_sip, riskometer, benchmark
- Absent on all five schemes: lock_in, statement_process, capital_gains_process

| Scheme | expense_ratio | exit_load | minimum_sip | lock_in | riskometer | benchmark | statement_process | capital_gains_process |
|---| --- | --- | --- | --- | --- | --- | --- | --- |
| HDFC Mid Cap Fund Direct Growth | present | present | present | absent | present | present | absent | absent |
| HDFC Small Cap Fund Direct Growth | present | present | present | absent | present | present | absent | absent |
| HDFC Large Cap Fund Direct Growth | present | present | present | absent | present | present | absent | absent |
| HDFC Silver ETF FoF Direct Growth | present | present | present | absent | present | present | absent | absent |
| HDFC Multi Cap Fund Direct Growth | present | present | present | absent | present | present | absent | absent |

Notes:

- Expense ratio, exit load, minimum SIP, riskometer, and benchmark are recorded as present when those labels appear on the scheme page.
- Lock-in is recorded as absent when the page does not state a lock-in period.
- Statement-download and capital-gains report process text is recorded only if it appears on the scheme page.
- Tax implication text is stored as a scheme fact when present. It is not treated as a download process.
- Performance questions should use the matching scheme URL. Return figures are not stored for calculation.
