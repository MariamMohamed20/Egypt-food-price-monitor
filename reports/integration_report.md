# Integration report

Each merge uses `validate=` so pandas stops with an error if the key relationship is not what we claim.

| merge | key | cardinality | left rows | right rows | matched | left only | right only | rows before | rows after |
|---|---|---|---|---|---|---|---|---|---|
| markets <-> governorates (main merge) | governorate key (normalized) | many-to-one | 1 | 27 | 0 | 1 | 27 | 1 | 28 |
| monthly rows -> market lookup | market | many-to-one | 610 | 1 | 610 | 0 | 0 | 610 | 610 |
| monthly rows -> World Bank yearly indicators | year | many-to-one | 610 | 27 | 560 | 50 | 15 | 610 | 610 |

## Main merge detail (markets vs governorates)

| status | count |
|---|---|
| governorate with no market | 27 |
| national (no governorate) | 1 |

**Reading the main merge.** A `matched` row means a market name was resolved to a governorate. `national (no governorate)` is expected: the FAO export currently publishes only the National Average series, so there are no market-level observations to attach to individual governorates. `governorate with no market` means the governorate simply has no price series in this export; this is a source limitation, not a matching error.

The yearly World Bank indicators are attached by `year` (many monthly rows : one annual value). Missing recent years stay missing; `ffill_max_years` is 0, so nothing is carried forward.
