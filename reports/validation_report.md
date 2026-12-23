# Validation Report

Validation was offline and non-destructive. Missing values are not failures by themselves; constraints apply where values are present. No rows were deleted or edited to make checks pass.

| Name | Passed | Failing rows | Examples |
|---|---|---:|---|
| Unique [city, date, source] | PASS | 0 |  |
| Dates parse and lie inside configured period | PASS | 0 |  |
| Exactly 10 configured cities present | PASS | 0 |  |
| TMIN <= TMAX when both are present | PASS | 0 |  |
| TMAX within [-20, 60] °C | PASS | 0 |  |
| TMIN within [-20, 60] °C | PASS | 0 |  |
| Rain >= 0 mm | PASS | 0 |  |
| Daily row reconciliation per source | PASS | 0 |  |
| Exactly 12 distinct Wikipedia months per city | PASS | 0 |  |
| Low-coverage flags consistent with valid/expected day counts | PASS | 0 |  |
| Monthly comparison matched keys and difference arithmetic | PASS | 0 |  |

**Overall: 11/11 checks passed.**
