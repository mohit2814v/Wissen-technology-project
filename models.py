"""Core domain data structures for Server Disk Capacity Monitor."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Union


def format_decimal(value: Decimal) -> str:
    """Format a Decimal without scientific notation or unnecessary trailing zeros."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


@dataclass(frozen=True)
class UsageRecord:
    """Daily disk and inode usage snapshot for a single server."""

    date: date
    host: str
    used_gb: Decimal
    total_gb: Decimal
    inode_pct: Decimal


@dataclass(frozen=True)
class UtilizationRule:
    """Alert when disk utilization percentage meets threshold with hysteresis reset."""

    id: str
    host: str
    threshold_pct: Decimal
    hysteresis_pct: Decimal


@dataclass(frozen=True)
class DailyGrowthRule:
    """Alert when consecutive daily disk growth meets minimum GB for streak_days."""

    id: str
    host: str
    min_delta_gb: Decimal
    streak_days: int


@dataclass(frozen=True)
class DaysToFullRule:
    """Alert when rolling-average forecast reaches or drops below max_days_left."""

    id: str
    host: str
    lookback_days: int
    max_days_left: Decimal


@dataclass(frozen=True)
class InodeDivergenceRule:
    """Alert when (inode_pct - disk_util_pct) crosses from below to >= min_gap_pct."""

    id: str
    host: str
    min_gap_pct: Decimal


Rule = Union[UtilizationRule, DailyGrowthRule, DaysToFullRule, InodeDivergenceRule]


@dataclass(frozen=True)
class Alert:
    """Single alert event generated when a rule fires on a given date."""

    date: date
    rule_id: str
    host: str
    description: str

    def format_line(self) -> str:
        """Render the alert line in the required CLI output format."""
        return f"{self.date.isoformat()} {self.rule_id} {self.host} {self.description}"
