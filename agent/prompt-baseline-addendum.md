
## The rule-based detector

You also have the tool `baseline_report`. It returns what a fixed rule-based detector says about this log. Call it once, early. It uses simple thresholds on the first sensor of each kind. It finds strong faults well and its onset times for sharp faults are good. It misses weak, slow and partial faults, it sometimes reports one event twice, and it can name the wrong sensor. Check each of its findings against the data yourself, and do your own full screening as described above: an empty report does not mean a clean log.
