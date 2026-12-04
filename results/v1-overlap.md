# Release 1 overlap audit

Release 1 repeated 31/42 (class, variant, severity) cells and 18/42 exact parameter maps from pilot and dev. Release 2 repeated 0/28 exact parameter maps across all archived pilot, dev, test and test_ext splits. It reused 6/7 (class, variant) pairs on 24/28 flights. Its 25 distinct maps include one RC switch setting used on four flights.

The reference set is the union of pilot and dev in manifest/v3.json. A cell is the tuple (class, variant, severity). The subsets exclude clean flights. Macro F1 uses the original scorer, which omits a class when TP + FP + FN is zero. The number of defined classes is shown for each row.

| Population | System | Flights | TP | FP | FN | Macro F1 | Defined classes | Clean FP |
|---|---|---:|---:|---:|---:|---:|---:|---|
| All flights | agent-baseline | 54 | 42 | 0 | 0 | 1.0000 | 7 | 0/12 |
| All flights | agent-plain | 54 | 40 | 0 | 2 | 0.9711 | 7 | 0/12 |
| All flights | baseline | 54 | 21 | 8 | 21 | 0.6064 | 7 | 0/12 |
| All flights | selfreport | 54 | 4 | 0 | 38 | 0.1688 | 7 | 0/12 |
| Unseen faults only | agent-baseline | 11 | 11 | 0 | 0 | 1.0000 | 6 | n/a |
| Unseen faults only | agent-plain | 11 | 10 | 0 | 1 | 0.9444 | 6 | n/a |
| Unseen faults only | baseline | 11 | 5 | 6 | 6 | 0.3611 | 6 | n/a |
| Unseen faults only | selfreport | 11 | 0 | 0 | 11 | 0.0000 | 6 | n/a |
| Repeated faults only | agent-baseline | 31 | 31 | 0 | 0 | 1.0000 | 7 | n/a |
| Repeated faults only | agent-plain | 31 | 30 | 0 | 1 | 0.9796 | 7 | n/a |
| Repeated faults only | baseline | 31 | 16 | 2 | 15 | 0.6658 | 7 | n/a |
| Repeated faults only | selfreport | 31 | 4 | 0 | 27 | 0.1746 | 7 | n/a |

## Unseen test faults

| Run | Blind ID | Class | Variant | Severity |
|---|---|---|---|---:|
| v3-test-000 | 24ecc8f7dffc | baro | drift_all | 1 |
| v3-test-002 | 88b440225617 | gps_glitch | alt_step | 1 |
| v3-test-009 | bd21f7b97d12 | compass | offset_one | 3 |
| v3-test-015 | a32ac2130763 | vibration | one_imu | 1 |
| v3-test-018 | 83c6bfff21bf | gps_loss | byteloss | 3 |
| v3-test-022 | 4ba777b23900 | vibration | all | 3 |
| v3-test-036 | 158f2da0018a | compass | motor | 3 |
| v3-test-037 | 83194aa5c481 | compass | offset_one | 1 |
| v3-test-041 | 5d4b8388243e | gps_glitch | alt_step | 3 |
| v3-test-052 | 092c1e4211d4 | battery_sag | weak_pack | 3 |
| v3-test-053 | bdbd4eac498e | baro | drift_all | 3 |
