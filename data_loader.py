"""Input parsing and strict validation for CSV usage data and JSON rules."""

from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from typing import Any

from models import (
    DailyGrowthRule,
    DaysToFullRule,
    InodeDivergenceRule,
    Rule,
    UsageRecord,
    UtilizationRule,
)

REQUIRED_CSV_COLUMNS = ("date", "host", "used_gb", "total_gb", "inode_pct")


class ValidationError(Exception):
    """Raised when an input file is missing, unreadable, or violates schema rules."""


def _parse_strict_date(raw_value: str, row_num: int) -> date:
    text = raw_value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValidationError(
            f"CSV row {row_num}: invalid date {raw_value!r}; expected YYYY-MM-DD."
        )
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValidationError(
            f"CSV row {row_num}: invalid calendar date {raw_value!r}."
        ) from exc


def _parse_csv_decimal(raw_value: str, field_name: str, row_num: int) -> Decimal:
    text = raw_value.strip()
    if not text or "_" in text:
        raise ValidationError(
            f"CSV row {row_num}: missing or invalid numeric value for '{field_name}': {raw_value!r}."
        )
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValidationError(
            f"CSV row {row_num}: non-numeric value for '{field_name}': {raw_value!r}."
        ) from exc
    if not value.is_finite():
        raise ValidationError(
            f"CSV row {row_num}: non-finite value for '{field_name}': {raw_value!r}."
        )
    return value


def _parse_json_decimal(raw_obj: dict[str, Any], key: str, label: str) -> Decimal:
    if key not in raw_obj:
        raise ValidationError(f"{label}: missing required field '{key}'.")
    value = raw_obj[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(
            f"{label}: field '{key}' must be a number, got {type(value).__name__}."
        )
    try:
        dec = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValidationError(
            f"{label}: field '{key}' has invalid numeric value {value!r}."
        ) from exc
    if not dec.is_finite():
        raise ValidationError(
            f"{label}: field '{key}' must be finite, got {value!r}."
        )
    return dec


def _parse_json_positive_int(raw_obj: dict[str, Any], key: str, label: str) -> int:
    if key not in raw_obj:
        raise ValidationError(f"{label}: missing required field '{key}'.")
    value = raw_obj[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(
            f"{label}: field '{key}' must be an integer, got {type(value).__name__}."
        )
    if value <= 0:
        raise ValidationError(
            f"{label}: field '{key}' must be greater than 0, got {value}."
        )
    return value


def _parse_non_empty_str(raw_obj: dict[str, Any], key: str, label: str) -> str:
    if key not in raw_obj:
        raise ValidationError(f"{label}: missing required field '{key}'.")
    value = raw_obj[key]
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(
            f"{label}: field '{key}' must be a non-empty string."
        )
    return value.strip()


def load_usage_records(csv_path: str | Path) -> list[UsageRecord]:
    """Load and validate daily disk/inode usage snapshots from a CSV file."""
    path = Path(csv_path)
    if not path.is_file():
        raise ValidationError(f"CSV input file not found: {path}")

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            if header is None:
                raise ValidationError(f"CSV file is empty: {path}")

            normalized_header = [col.strip() for col in header]
            if any(col == "" for col in normalized_header):
                raise ValidationError("CSV header contains an empty column name.")
            if len(set(normalized_header)) != len(normalized_header):
                raise ValidationError("CSV header contains duplicate column names.")

            col_index = {name: idx for idx, name in enumerate(normalized_header)}
            missing = [col for col in REQUIRED_CSV_COLUMNS if col not in col_index]
            if missing:
                raise ValidationError(
                    f"CSV header missing required columns: {', '.join(missing)}."
                )

            records: list[UsageRecord] = []
            seen_keys: set[tuple[date, str]] = set()
            expected_len = len(normalized_header)

            for row_num, row in enumerate(reader, start=2):
                if len(row) != expected_len:
                    raise ValidationError(
                        f"CSV row {row_num}: expected {expected_len} columns, got {len(row)}."
                    )

                record_date = _parse_strict_date(row[col_index["date"]], row_num)
                host = row[col_index["host"]].strip()
                if not host:
                    raise ValidationError(f"CSV row {row_num}: missing host value.")

                used_gb = _parse_csv_decimal(row[col_index["used_gb"]], "used_gb", row_num)
                total_gb = _parse_csv_decimal(row[col_index["total_gb"]], "total_gb", row_num)
                inode_pct = _parse_csv_decimal(row[col_index["inode_pct"]], "inode_pct", row_num)

                if used_gb < 0:
                    raise ValidationError(
                        f"CSV row {row_num}: used_gb cannot be negative ({used_gb})."
                    )
                if total_gb <= 0:
                    raise ValidationError(
                        f"CSV row {row_num}: total_gb must be positive ({total_gb})."
                    )
                if used_gb > total_gb:
                    raise ValidationError(
                        f"CSV row {row_num}: used_gb ({used_gb}) exceeds total_gb ({total_gb})."
                    )
                if inode_pct < 0 or inode_pct > 100:
                    raise ValidationError(
                        f"CSV row {row_num}: inode_pct ({inode_pct}) must be between 0 and 100."
                    )

                key = (record_date, host)
                if key in seen_keys:
                    raise ValidationError(
                        f"CSV row {row_num}: duplicate record for date {record_date.isoformat()} and host '{host}'."
                    )
                seen_keys.add(key)

                records.append(
                    UsageRecord(
                        date=record_date,
                        host=host,
                        used_gb=used_gb,
                        total_gb=total_gb,
                        inode_pct=inode_pct,
                    )
                )
    except UnicodeDecodeError as exc:
        raise ValidationError(f"CSV file is not valid UTF-8: {path}") from exc
    except csv.Error as exc:
        raise ValidationError(f"Malformed CSV syntax in {path}: {exc}") from exc

    if not records:
        raise ValidationError(
            f"CSV file contains a header row but no usage records: {path}"
        )

    return records


def _parse_single_rule(raw_rule: Any, index: int, seen_ids: set[str]) -> Rule:
    base_label = f"Rule at index {index}"
    if not isinstance(raw_rule, dict):
        raise ValidationError(f"{base_label}: expected a JSON object.")

    rule_id = _parse_non_empty_str(raw_rule, "id", base_label)
    if rule_id in seen_ids:
        raise ValidationError(f"{base_label}: duplicate rule id '{rule_id}'.")
    seen_ids.add(rule_id)

    label = f"Rule '{rule_id}' (index {index})"
    host = _parse_non_empty_str(raw_rule, "host", label)
    rule_type = _parse_non_empty_str(raw_rule, "type", label)

    if rule_type == "utilization_pct":
        threshold_pct = _parse_json_decimal(raw_rule, "threshold_pct", label)
        hysteresis_pct = _parse_json_decimal(raw_rule, "hysteresis_pct", label)
        if threshold_pct < 0 or threshold_pct > 100:
            raise ValidationError(
                f"{label}: threshold_pct ({threshold_pct}) must be between 0 and 100."
            )
        if hysteresis_pct < 0:
            raise ValidationError(
                f"{label}: hysteresis_pct ({hysteresis_pct}) cannot be negative."
            )
        if hysteresis_pct > threshold_pct:
            raise ValidationError(
                f"{label}: hysteresis_pct ({hysteresis_pct}) cannot exceed threshold_pct ({threshold_pct})."
            )
        return UtilizationRule(
            id=rule_id,
            host=host,
            threshold_pct=threshold_pct,
            hysteresis_pct=hysteresis_pct,
        )

    if rule_type == "daily_growth_gb":
        min_delta_gb = _parse_json_decimal(raw_rule, "min_delta_gb", label)
        streak_days = _parse_json_positive_int(raw_rule, "streak_days", label)
        if min_delta_gb <= 0:
            raise ValidationError(
                f"{label}: min_delta_gb ({min_delta_gb}) must be greater than 0."
            )
        return DailyGrowthRule(
            id=rule_id,
            host=host,
            min_delta_gb=min_delta_gb,
            streak_days=streak_days,
        )

    if rule_type == "days_to_full":
        lookback_days = _parse_json_positive_int(raw_rule, "lookback_days", label)
        max_days_left = _parse_json_decimal(raw_rule, "max_days_left", label)
        if max_days_left < 0:
            raise ValidationError(
                f"{label}: max_days_left ({max_days_left}) cannot be negative."
            )
        return DaysToFullRule(
            id=rule_id,
            host=host,
            lookback_days=lookback_days,
            max_days_left=max_days_left,
        )

    if rule_type == "inode_divergence":
        min_gap_pct = _parse_json_decimal(raw_rule, "min_gap_pct", label)
        if min_gap_pct < 0 or min_gap_pct > 100:
            raise ValidationError(
                f"{label}: min_gap_pct ({min_gap_pct}) must be between 0 and 100."
            )
        return InodeDivergenceRule(
            id=rule_id,
            host=host,
            min_gap_pct=min_gap_pct,
        )

    raise ValidationError(f"{label}: unknown rule type '{rule_type}'.")


def load_rules(json_path: str | Path) -> list[Rule]:
    """Load and validate monitoring rules from a JSON array file."""
    path = Path(json_path)
    if not path.is_file():
        raise ValidationError(f"Rules JSON file not found: {path}")

    try:
        raw_text = path.read_text(encoding="utf-8-sig")
        data = json.loads(raw_text)
    except UnicodeDecodeError as exc:
        raise ValidationError(f"Rules file is not valid UTF-8: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid JSON syntax in {path}: {exc}") from exc

    if not isinstance(data, list):
        raise ValidationError(f"Rules file must contain a top-level JSON array: {path}")

    seen_ids: set[str] = set()
    return [
        _parse_single_rule(raw_rule, index, seen_ids)
        for index, raw_rule in enumerate(data)
    ]
