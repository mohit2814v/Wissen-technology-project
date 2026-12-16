# Server Disk Capacity Monitor

## Objective & Requirements
A deterministic CLI tool that processes historical daily server disk and inode snapshots (CSV) against configurable monitoring rules (JSON), outputting chronological alerts without repetitive noise.
- **Python**: 3.10+ (tested on Python 3.11.9)
- **Dependencies**: Python standard library only (`csv`, `json`, `datetime`, `decimal`, `argparse`, `dataclasses`, `collections`, `pathlib`, `unittest`, `tempfile`, `subprocess`). No external packages required.

## Run Commands
- **Run application**: `python alerts.py disk_usage.csv rules.json`
- **Run test suite**: `python -m unittest discover -s tests -v` (62 tests passing)

## Key Assumptions & Validation Policies
- **Exact arithmetic**: Uses `Decimal` and cross-multiplication for threshold comparisons so repeating decimals (e.g., `1/3`) and floating-point rounding never skew boundaries.
- **Missing calendar dates**: Because snapshots are daily, a gap of >1 calendar day resets `daily_growth_gb` streaks, restarts the `days_to_full` lookback window, and suppresses `inode_divergence` firing until a consecutive previous-day baseline exists.
- **Rearming & ordering**: `days_to_full` fires on false-to-true transitions; `inode_divergence` never fires on a host's very first observation; same-day alerts sort lexicographically by string `rule_id`.
- **Strict input validation**: Rejects missing/empty/header-only CSVs, ragged rows, non-`YYYY-MM-DD` dates, `NaN`/`Infinity`, negative or out-of-range metrics, duplicate `(date, host)` rows, duplicate rule IDs, booleans as numbers, and invalid rule bounds with non-zero exit code and `stderr` messages (empty `stdout`). Extra named CSV header columns are safely ignored.

## AI Usage Summary & Verification Notes
- **How AI was used**: Assisted in deriving a 62-case TDD test matrix (boundary, missing-date, permutation, and validation cases), structuring modular standard-library code (`models.py`, `data_loader.py`, `rule_engine.py`, `alerts.py`), and creating a sample dataset matching the specification output.
- **Initial mistakes & changes**: No automated test failures occurred during this build because edge cases (repeating-decimal division drift in `days_to_full`, scientific notation in `Decimal` formatting, and UTF-8 BOM handling) were caught during design before coding.
- **Candidate review required before submission**: Manually verify the hand calculations, confirm the missing-date and header-only CSV assumptions match your intent, and update this section if you personally modify or catch anything during your own review.
