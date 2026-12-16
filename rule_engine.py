"""Stateful capacity rule evaluation engine."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import date
from decimal import Decimal

from models import (
    Alert,
    DailyGrowthRule,
    DaysToFullRule,
    InodeDivergenceRule,
    Rule,
    UsageRecord,
    UtilizationRule,
    format_decimal,
)


def group_records_by_host(records: list[UsageRecord]) -> dict[str, list[UsageRecord]]:
    """Group usage snapshots by hostname and sort each host's timeline chronologically."""
    grouped: dict[str, list[UsageRecord]] = defaultdict(list)
    for record in records:
        grouped[record.host].append(record)
    for host_records in grouped.values():
        host_records.sort(key=lambda item: item.date)
    return dict(grouped)


def evaluate_utilization_rule(
    rule: UtilizationRule,
    host_records: list[UsageRecord],
) -> list[Alert]:
    """Evaluate disk utilization threshold with strict-below hysteresis reset."""
    alerts: list[Alert] = []
    is_active = False
    reset_threshold_pct = rule.threshold_pct - rule.hysteresis_pct
    threshold_text = format_decimal(rule.threshold_pct)

    for record in host_records:
        # Cross-multiply by total_gb so repeating fractions (e.g. 1/3) never cause rounding drift.
        scaled_used = record.used_gb * Decimal(100)
        at_or_above_threshold = scaled_used >= rule.threshold_pct * record.total_gb
        strictly_below_reset = scaled_used < reset_threshold_pct * record.total_gb

        if not is_active and at_or_above_threshold:
            alerts.append(
                Alert(
                    date=record.date,
                    rule_id=rule.id,
                    host=rule.host,
                    description=f"utilization_pct >= {threshold_text}%",
                )
            )
            is_active = True
        elif is_active and strictly_below_reset:
            is_active = False

    return alerts


def evaluate_daily_growth_rule(
    rule: DailyGrowthRule,
    host_records: list[UsageRecord],
) -> list[Alert]:
    """Evaluate consecutive-day disk growth streaks; resets on calendar gaps."""
    alerts: list[Alert] = []
    prev_record: UsageRecord | None = None
    streak = 0
    is_active = False
    delta_text = format_decimal(rule.min_delta_gb)

    for record in host_records:
        if prev_record is None or (record.date - prev_record.date).days != 1:
            # Missing calendar days cannot represent a single 1-day growth transition.
            streak = 0
            is_active = False
            prev_record = record
            continue

        daily_delta = record.used_gb - prev_record.used_gb
        if daily_delta >= rule.min_delta_gb:
            streak += 1
            if streak >= rule.streak_days and not is_active:
                alerts.append(
                    Alert(
                        date=record.date,
                        rule_id=rule.id,
                        host=rule.host,
                        description=f"daily_growth_gb >= {delta_text}GB ({rule.streak_days}d)",
                    )
                )
                is_active = True
        else:
            streak = 0
            is_active = False

        prev_record = record

    return alerts


def evaluate_days_to_full_rule(
    rule: DaysToFullRule,
    host_records: list[UsageRecord],
) -> list[Alert]:
    """Evaluate rolling-window exhaustion forecast; restarts window after calendar gaps."""
    alerts: list[Alert] = []
    prev_record: UsageRecord | None = None
    deltas: deque[Decimal] = deque(maxlen=rule.lookback_days)
    rolling_sum = Decimal(0)
    was_active = False
    max_days_text = format_decimal(rule.max_days_left)

    for record in host_records:
        if prev_record is None or (record.date - prev_record.date).days != 1:
            deltas.clear()
            rolling_sum = Decimal(0)
            was_active = False
            prev_record = record
            continue

        daily_delta = record.used_gb - prev_record.used_gb
        if len(deltas) == rule.lookback_days:
            rolling_sum -= deltas[0]
        deltas.append(daily_delta)
        rolling_sum += daily_delta
        prev_record = record

        if len(deltas) < rule.lookback_days:
            was_active = False
            continue

        remaining_gb = record.total_gb - record.used_gb
        # Equivalent to: avg_daily_growth > 0 and (remaining_gb / avg_daily_growth) <= max_days_left
        # where avg_daily_growth = rolling_sum / lookback_days.
        condition_met = rolling_sum > 0 and (
            remaining_gb * Decimal(rule.lookback_days) <= rule.max_days_left * rolling_sum
        )

        if condition_met and not was_active:
            alerts.append(
                Alert(
                    date=record.date,
                    rule_id=rule.id,
                    host=rule.host,
                    description=f"days_to_full <= {max_days_text}d ({rule.lookback_days}d)",
                )
            )
        was_active = condition_met

    return alerts


def evaluate_inode_divergence_rule(
    rule: InodeDivergenceRule,
    host_records: list[UsageRecord],
) -> list[Alert]:
    """Evaluate signed (inode_pct - disk_util_pct) crossing from below to >= min_gap_pct."""
    alerts: list[Alert] = []
    prev_date: date | None = None
    prev_was_below = False
    gap_text = format_decimal(rule.min_gap_pct)

    for record in host_records:
        # Equivalent to: inode_pct - (used_gb * 100 / total_gb) >= min_gap_pct
        is_divergent = (record.inode_pct - rule.min_gap_pct) * record.total_gb >= (
            record.used_gb * Decimal(100)
        )
        is_consecutive = prev_date is not None and (record.date - prev_date).days == 1

        if is_consecutive and prev_was_below and is_divergent:
            alerts.append(
                Alert(
                    date=record.date,
                    rule_id=rule.id,
                    host=rule.host,
                    description=f"inode_divergence >= {gap_text}%",
                )
            )

        prev_was_below = not is_divergent
        prev_date = record.date

    return alerts


def rule_id_sort_key(rule_id: str) -> tuple[int, int, str]:
    """Sort pure-digit rule IDs numerically before non-numeric string IDs."""
    if rule_id.isascii() and rule_id.isdigit():
        return (0, int(rule_id), rule_id)
    return (1, 0, rule_id)


def evaluate_rules(records: list[UsageRecord], rules: list[Rule]) -> list[Alert]:
    """Evaluate all configured rules independently and return alerts sorted by (date, rule_id)."""
    records_by_host = group_records_by_host(records)
    all_alerts: list[Alert] = []

    for rule in rules:
        host_records = records_by_host.get(rule.host, [])
        if not host_records:
            continue

        if isinstance(rule, UtilizationRule):
            all_alerts.extend(evaluate_utilization_rule(rule, host_records))
        elif isinstance(rule, DailyGrowthRule):
            all_alerts.extend(evaluate_daily_growth_rule(rule, host_records))
        elif isinstance(rule, DaysToFullRule):
            all_alerts.extend(evaluate_days_to_full_rule(rule, host_records))
        elif isinstance(rule, InodeDivergenceRule):
            all_alerts.extend(evaluate_inode_divergence_rule(rule, host_records))
        else:
            raise TypeError(f"Unsupported rule type: {type(rule).__name__}")

    all_alerts.sort(key=lambda alert: (alert.date, rule_id_sort_key(alert.rule_id)))
    return all_alerts
