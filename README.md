# Server Disk Capacity Monitor

A deterministic Python 3.10+ CLI tool (tested on 3.11.9, standard library only) that evaluates historical server disk and inode snapshots (`CSV`) against stateful alert rules (`JSON`).

## Run Commands
- **Run tool:** `python alerts.py disk_usage.csv rules.json`
- **Run tests:** `python -m unittest discover -s tests -v` (66 tests passing)

## Key Assumptions & Validation
- **Exact arithmetic:** Uses `Decimal` and cross-multiplication in `rule_engine.py` so repeating fractions (`100/3`) never skew boundary checks.
- **Missing calendar dates:** Gaps > 1 day reset `daily_growth_gb` streaks, clear the `days_to_full` rolling window (instead of averaging multi-day jumps as 1 day), and require a consecutive prior-day baseline for `inode_divergence`.
- **Rearming & ordering:** `days_to_full` fires on false-to-true transitions; `inode_divergence` never fires on a host's first observation; same-day alerts sort numeric rule IDs numerically (`"2"` before `"10"`), then non-numeric IDs lexicographically.
- **Strict validation:** Rejects missing/empty/header-only CSVs, ragged rows, non-`YYYY-MM-DD` dates, `NaN`/`Infinity`, out-of-range bounds, duplicate `(date, host)` or rule IDs, and booleans as numbers via `stderr` (exit code `1`, empty `stdout`). Extra named CSV headers are ignored.

## How AI Was Used (Prompts in Brief)
1. **Build & TDD prompt:** Design modular standard-library code (`models.py`, `data_loader.py`, `rule_engine.py`, `alerts.py`) and a unit/CLI test suite for the 4 rules.
2. **Code & test audit prompt:** Review the implementation against the brief to uncover weak tests, logic edge cases, and policy ambiguities.
3. **Presentation & polish prompt:** Create the 7-slide deck and fix pre-submission review findings.

## What the AI Got Wrong & What Was Changed
- **Weak sorting test & text-only rule ID order:** The AI wrote `test_same_day_alerts_sorted_lexicographically_by_rule_id` with pre-sorted input (`["10", "2", "rule-a"]`) and sorted `"10"` before `"2"` as text. **Changed:** Added `rule_id_sort_key` in `rule_engine.py` so numeric IDs sort numerically (`"2"` before `"10"`), and updated the test with unsorted input `["rule-a", "10", "2"]`.
- **Untested repeating-decimal comment:** `test_utilization_decimal_boundary_precision` had a comment claiming a `total=3` test but only used `total=1000`. **Changed:** Added `test_utilization_repeating_decimal_fraction` with `total_gb=3`.
- **Sample dataset scope:** The brief's 4-row CSV snippet cannot trigger all 4 sample alerts; expanded `disk_usage.csv` to 16 rows (Sep 01–08) so all 4 rules fire and can be verified by hand.
