from datetime import date, timedelta
from decimal import Decimal
import itertools
import unittest

from models import (
    DailyGrowthRule,
    DaysToFullRule,
    InodeDivergenceRule,
    UsageRecord,
    UtilizationRule,
)
from rule_engine import evaluate_rules


def make_record(
    day_offset: int,
    used_gb: str | int,
    total_gb: str | int = 1000,
    inode_pct: str | int = 50,
    host: str = "srv-01",
    base_date: date = date(2026, 9, 1),
) -> UsageRecord:
    return UsageRecord(
        date=base_date + timedelta(days=day_offset),
        host=host,
        used_gb=Decimal(str(used_gb)),
        total_gb=Decimal(str(total_gb)),
        inode_pct=Decimal(str(inode_pct)),
    )


class TestUtilizationRule(unittest.TestCase):
    def test_utilization_below_threshold_does_not_fire(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [make_record(0, 849, 1000)]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_utilization_exact_threshold_fires(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [make_record(0, 800, 1000), make_record(1, 850, 1000)]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.format_line() for a in alerts],
            ["2026-09-02 1 srv-01 utilization_pct >= 85%"],
        )

    def test_utilization_above_threshold_fires(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [make_record(0, 800, 1000), make_record(1, 900, 1000)]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].date, date(2026, 9, 2))

    def test_utilization_first_observation_above_threshold_fires(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [make_record(0, 860, 1000)]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.format_line() for a in alerts],
            ["2026-09-01 1 srv-01 utilization_pct >= 85%"],
        )

    def test_utilization_no_repeated_alert_while_active(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [
            make_record(0, 850, 1000),
            make_record(1, 880, 1000),
            make_record(2, 920, 1000),
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].date, date(2026, 9, 1))

    def test_utilization_stays_active_between_threshold_and_reset(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [
            make_record(0, 850, 1000),  # 85% -> fire
            make_record(1, 830, 1000),  # 83% -> stays active
            make_record(2, 860, 1000),  # 86% -> no repeat
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 1)])

    def test_utilization_does_not_reset_at_exact_hysteresis_boundary(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [
            make_record(0, 850, 1000),  # 85% -> fire
            make_record(1, 820, 1000),  # 82% == 85 - 3 -> must NOT reset
            make_record(2, 850, 1000),  # 85% -> must NOT re-fire
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 1)])

    def test_utilization_resets_strictly_below_reset_threshold_and_retriggers(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("3"))
        records = [
            make_record(0, 800, 1000),  # 80%
            make_record(1, 850, 1000),  # 85% -> fire
            make_record(2, 870, 1000),  # 87%
            make_record(3, 830, 1000),  # 83%
            make_record(4, 820, 1000),  # 82% -> still active
            make_record(5, 819, 1000),  # 81.9% < 82% -> reset
            make_record(6, 850, 1000),  # 85% -> fire again
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 2), date(2026, 9, 7)],
        )

    def test_utilization_zero_hysteresis(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85"), Decimal("0"))
        records = [
            make_record(0, 850, 1000),  # 85% -> fire
            make_record(1, 850, 1000),  # 85% -> no repeat
            make_record(2, 849, 1000),  # 84.9% < 85% -> reset
            make_record(3, 850, 1000),  # 85% -> fire again
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 1), date(2026, 9, 4)],
        )

    def test_utilization_decimal_boundary_precision(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("85.5"), Decimal("1.5"))
        # 854.99 / 1000 * 100 = 85.499% < 85.5%
        # 855.00 / 1000 * 100 = 85.5% >= 85.5%
        # 840.00 / 1000 * 100 = 84.0% (exact reset threshold: no reset)
        # 839.99 / 1000 * 100 = 83.999% < 84.0% (resets)
        records = [
            make_record(0, "854.99", 1000),
            make_record(1, "855.00", 1000),
            make_record(2, "840.00", 1000),
            make_record(3, "855.00", 1000),
            make_record(4, "839.99", 1000),
            make_record(5, "855.00", 1000),
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.format_line() for a in alerts],
            [
                "2026-09-02 1 srv-01 utilization_pct >= 85.5%",
                "2026-09-06 1 srv-01 utilization_pct >= 85.5%",
            ],
        )

    def test_utilization_repeating_decimal_fraction(self) -> None:
        rule = UtilizationRule("1", "srv-01", Decimal("66.666667"), Decimal("0"))
        records = [
            make_record(0, "2", 3),         # 66.666666...% < 66.666667%
            make_record(1, "2.000001", 3),  # 66.6667% >= 66.666667% -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 2)])


class TestDailyGrowthRule(unittest.TestCase):
    def test_daily_growth_insufficient_observations(self) -> None:
        rule = DailyGrowthRule("2", "srv-01", Decimal("40"), streak_days=2)
        records = [make_record(0, 200), make_record(1, 250)]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_daily_growth_exact_minimum_delta_qualifies(self) -> None:
        rule = DailyGrowthRule("2", "srv-01", Decimal("40"), streak_days=2)
        records = [make_record(0, 200), make_record(1, 240), make_record(2, 280)]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.format_line() for a in alerts],
            ["2026-09-03 2 srv-01 daily_growth_gb >= 40GB (2d)"],
        )

    def test_daily_growth_sustained_streak_no_repeated_alert(self) -> None:
        rule = DailyGrowthRule("2", "srv-01", Decimal("40"), streak_days=2)
        records = [
            make_record(0, 200),
            make_record(1, 240),
            make_record(2, 285),
            make_record(3, 330),
            make_record(4, 380),
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 3)])

    def test_daily_growth_interrupted_streak_resets_and_retriggers(self) -> None:
        rule = DailyGrowthRule("2", "srv-01", Decimal("40"), streak_days=2)
        records = [
            make_record(0, 200),
            make_record(1, 240),  # +40 (streak 1)
            make_record(2, 285),  # +45 (streak 2 -> fire)
            make_record(3, 330),  # +45 (streak 3 -> no repeat)
            make_record(4, 350),  # +20 (streak reset)
            make_record(5, 395),  # +45 (streak 1)
            make_record(6, 440),  # +45 (streak 2 -> fire)
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 3), date(2026, 9, 7)],
        )

    def test_daily_growth_negative_and_zero_growth_reset_streak(self) -> None:
        rule = DailyGrowthRule("2", "srv-01", Decimal("40"), streak_days=2)
        records = [
            make_record(0, 200),
            make_record(1, 245),  # +45 (streak 1)
            make_record(2, 245),  # +0 (reset)
            make_record(3, 290),  # +45 (streak 1)
            make_record(4, 270),  # -20 (reset)
            make_record(5, 310),  # +40 (streak 1)
            make_record(6, 355),  # +45 (streak 2 -> fire)
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 7)])

    def test_daily_growth_missing_calendar_date_resets_streak(self) -> None:
        rule = DailyGrowthRule("2", "srv-01", Decimal("40"), streak_days=2)
        records = [
            make_record(0, 200),  # Sep 01
            make_record(1, 250),  # Sep 02 (+50 -> streak 1)
            # Sep 03 missing!
            make_record(3, 350),  # Sep 04 (multi-day jump +100 -> must NOT count as 1-day growth)
            make_record(4, 395),  # Sep 05 (+45 -> streak 1)
            make_record(5, 440),  # Sep 06 (+45 -> streak 2 -> fire)
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 6)])

    def test_daily_growth_streak_length_of_one(self) -> None:
        rule = DailyGrowthRule("2", "srv-01", Decimal("40"), streak_days=1)
        records = [
            make_record(0, 200),  # baseline
            make_record(1, 240),  # +40 -> fire
            make_record(2, 290),  # +50 -> active, no repeat
            make_record(3, 310),  # +20 -> reset
            make_record(4, 350),  # +40 -> fire again
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 2), date(2026, 9, 5)],
        )


class TestDaysToFullRule(unittest.TestCase):
    def test_days_to_full_insufficient_lookback_history(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=4, max_days_left=5)
        records = [
            make_record(0, 800, 1000),
            make_record(1, 850, 1000),
            make_record(2, 900, 1000),
            make_record(3, 950, 1000),  # only 3 transitions, need 4
        ]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_days_to_full_exact_observations_and_exact_boundary(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=4, max_days_left=5)
        # 5 observations -> 4 transitions of +50 -> avg = 50 -> remaining = 250 -> days_left = 5.0 <= 5
        records = [
            make_record(0, 550, 1000),
            make_record(1, 600, 1000),
            make_record(2, 650, 1000),
            make_record(3, 700, 1000),
            make_record(4, 750, 1000),
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.format_line() for a in alerts],
            ["2026-09-05 3 srv-01 days_to_full <= 5d (4d)"],
        )

    def test_days_to_full_above_max_days_does_not_fire(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=4, max_days_left=5)
        # 5 observations -> avg 50, remaining = 350 -> 7 days > 5
        records = [
            make_record(0, 450, 1000),
            make_record(1, 500, 1000),
            make_record(2, 550, 1000),
            make_record(3, 600, 1000),
            make_record(4, 650, 1000),
        ]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_days_to_full_zero_and_negative_average_growth_do_not_fire(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=3, max_days_left=10)
        records = [
            make_record(0, 990, 1000),
            make_record(1, 990, 1000),
            make_record(2, 990, 1000),
            make_record(3, 990, 1000),  # avg = 0
            make_record(4, 980, 1000),  # avg < 0
        ]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_days_to_full_mixed_growth_and_rolling_window_discards_old_transitions(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=3, max_days_left=5)
        records = [
            make_record(0, 800, 1000),
            make_record(1, 700, 1000),  # -100
            make_record(2, 740, 1000),  # +40
            make_record(3, 790, 1000),  # +50 -> window [-100, 40, 50], avg < 0 -> no fire
            make_record(4, 850, 1000),  # +60 -> window [40, 50, 60], avg = 50, rem = 150 -> 3d <= 5 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 5)])

    def test_days_to_full_full_disk_with_positive_growth_fires(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=2, max_days_left=5)
        records = [
            make_record(0, 900, 1000),
            make_record(1, 950, 1000),
            make_record(2, 1000, 1000),  # rem = 0, avg = 50 -> 0 <= 5 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 3)])

    def test_days_to_full_no_repeat_and_rearms_after_false_transition(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=2, max_days_left=5)
        records = [
            make_record(0, 800, 1000),
            make_record(1, 850, 1000),  # +50
            make_record(2, 900, 1000),  # +50 -> avg=50, rem=100, days=2 <= 5 -> FIRE
            make_record(3, 920, 1000),  # +20 -> avg=35, rem=80, days=2.28 <= 5 -> no repeat
            make_record(4, 880, 1000),  # -40 -> avg=-10 <= 0 -> condition false
            make_record(5, 920, 1000),  # +40 -> avg=0 -> condition false
            make_record(6, 960, 1000),  # +40 -> avg=40, rem=40, days=1 <= 5 -> FIRE again
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 3), date(2026, 9, 7)],
        )

    def test_days_to_full_lookback_of_one_transition(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=1, max_days_left=4)
        records = [
            make_record(0, 800, 1000),
            make_record(1, 850, 1000),  # +50, rem=150, days=3 <= 4 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 2)])

    def test_days_to_full_changed_total_capacity_uses_current_total(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=2, max_days_left=5)
        records = [
            make_record(0, 800, 1000),
            make_record(1, 850, 1000),  # +50
            make_record(2, 900, 2000),  # +50 -> avg=50, rem=2000-900=1100 -> 22d > 5 -> NO FIRE
        ]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_days_to_full_exact_repeating_decimal_boundary(self) -> None:
        # lookback_days=3, sum_deltas=100 -> avg=33.333... GB/day, remaining=200 -> exact days_left = 6.0
        rule = DaysToFullRule("3", "srv-01", lookback_days=3, max_days_left=6)
        records = [
            make_record(0, 700, 1000),
            make_record(1, 730, 1000),  # +30
            make_record(2, 760, 1000),  # +30
            make_record(3, 800, 1000),  # +40 -> sum=100, rem=200 -> 200*3 <= 6*100 -> exact 6.0 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 4)])

    def test_days_to_full_missing_calendar_date_restarts_window(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=2, max_days_left=5)
        records = [
            make_record(0, 800, 1000),  # Sep 01
            make_record(1, 850, 1000),  # Sep 02 (+50)
            # Sep 03 missing!
            make_record(3, 900, 1000),  # Sep 04 (gap -> restarts window, 0 transitions)
            make_record(4, 940, 1000),  # Sep 05 (+40, 1 transition < 2)
            make_record(5, 980, 1000),  # Sep 06 (+40, 2 transitions -> avg=40, rem=20 -> 0.5d <= 5 -> FIRE)
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 6)])

    def test_days_to_full_rearms_when_positive_growth_slows(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=2, max_days_left=5)
        records = [
            make_record(0, 700, 1000),
            make_record(1, 750, 1000),  # +50
            make_record(2, 800, 1000),  # +50 -> avg=50, rem=200 -> 4d <= 5 -> FIRE
            make_record(3, 802, 1000),  # +2 -> avg=26 (>0), rem=198 -> 7.61d > 5 -> rearms
            make_record(4, 880, 1000),  # +78 -> avg=40, rem=120 -> 3d <= 5 -> FIRE again
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 3), date(2026, 9, 5)],
        )

    def test_days_to_full_max_days_left_zero(self) -> None:
        rule = DaysToFullRule("3", "srv-01", lookback_days=1, max_days_left=Decimal("0"))
        records = [
            make_record(0, 950, 1000),
            make_record(1, 999, 1000),   # rem=1 -> > 0 -> no fire
            make_record(2, 1000, 1000),  # rem=0, growth=+1 -> 0 <= 0 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 3)])


class TestInodeDivergenceRule(unittest.TestCase):
    def test_inode_divergence_below_threshold_does_not_fire(self) -> None:
        rule = InodeDivergenceRule("4", "srv-01", Decimal("25"))
        records = [
            make_record(0, 500, 1000, inode_pct=70),  # gap 20
            make_record(1, 500, 1000, inode_pct=74),  # gap 24
        ]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_inode_divergence_first_observation_already_above_does_not_fire(self) -> None:
        rule = InodeDivergenceRule("4", "srv-01", Decimal("25"))
        records = [
            make_record(0, 500, 1000, inode_pct=80),  # gap 30 on day 1 -> no prior below-threshold day
            make_record(1, 500, 1000, inode_pct=85),  # gap 35 -> still no prior below-threshold day
        ]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_inode_divergence_exact_threshold_and_above_after_below_fires(self) -> None:
        rule = InodeDivergenceRule("4", "srv-01", Decimal("25"))
        records = [
            make_record(0, 500, 1000, inode_pct=70),  # gap 20 < 25
            make_record(1, 500, 1000, inode_pct=75),  # gap 25 == 25 -> FIRE
            make_record(2, 520, 1000, inode_pct=80),  # gap 28 -> no repeat
            make_record(3, 550, 1000, inode_pct=75),  # gap 20 < 25
            make_record(4, 550, 1000, inode_pct=85),  # gap 30 > 25 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual(
            [a.format_line() for a in alerts],
            [
                "2026-09-02 4 srv-01 inode_divergence >= 25%",
                "2026-09-05 4 srv-01 inode_divergence >= 25%",
            ],
        )

    def test_inode_divergence_negative_gap_does_not_fire_as_absolute_value(self) -> None:
        rule = InodeDivergenceRule("4", "srv-01", Decimal("25"))
        records = [
            make_record(0, 500, 1000, inode_pct=50),  # gap 0
            make_record(1, 900, 1000, inode_pct=10),  # gap -80 (abs=80, but signed=-80 < 25)
        ]
        self.assertEqual(evaluate_rules(records, [rule]), [])

    def test_inode_divergence_decimal_boundary(self) -> None:
        rule = InodeDivergenceRule("4", "srv-01", Decimal("25.5"))
        records = [
            make_record(0, "500.1", 1000, inode_pct="75.6"),  # 75.6 - 50.01 = 25.59 -> first day no fire
            make_record(1, "500.0", 1000, inode_pct="75.49"),  # 75.49 - 50.0 = 25.49 < 25.5
            make_record(2, "500.0", 1000, inode_pct="75.50"),  # 75.50 - 50.0 = 25.5 == 25.5 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 3)])

    def test_inode_divergence_missing_previous_calendar_day_does_not_fire(self) -> None:
        rule = InodeDivergenceRule("4", "srv-01", Decimal("25"))
        records = [
            make_record(0, 500, 1000, inode_pct=70),  # Sep 01: gap 20 < 25
            # Sep 02 missing!
            make_record(2, 500, 1000, inode_pct=80),  # Sep 03: gap 30, previous calendar day unobserved -> NO FIRE
            make_record(3, 500, 1000, inode_pct=70),  # Sep 04: gap 20 < 25
            make_record(4, 500, 1000, inode_pct=76),  # Sep 05: gap 26 >= 25 after Sep 04 -> FIRE
        ]
        alerts = evaluate_rules(records, [rule])
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 5)])


class TestMultiHostAndMultiRule(unittest.TestCase):
    def test_unsorted_interleaved_records_and_independent_rule_states(self) -> None:
        rules = [
            UtilizationRule("10", "host-a", Decimal("80"), Decimal("5")),
            UtilizationRule("2", "host-a", Decimal("90"), Decimal("2")),
            UtilizationRule("1", "host-b", Decimal("80"), Decimal("5")),
        ]
        ordered = [
            make_record(0, 800, 1000, host="host-a"),  # Sep 01: rule 10 fires
            make_record(0, 750, 1000, host="host-b"),  # Sep 01: host-b below
            make_record(1, 900, 1000, host="host-a"),  # Sep 02: rule 2 fires
            make_record(1, 800, 1000, host="host-b"),  # Sep 02: rule 1 fires
        ]
        # Reverse order and interleaved order must produce identical sorted output
        reversed_records = list(reversed(ordered))
        alerts_ordered = [a.format_line() for a in evaluate_rules(ordered, rules)]
        alerts_reversed = [a.format_line() for a in evaluate_rules(reversed_records, rules)]
        expected = [
            "2026-09-01 10 host-a utilization_pct >= 80%",
            "2026-09-02 1 host-b utilization_pct >= 80%",
            "2026-09-02 2 host-a utilization_pct >= 90%",
        ]
        self.assertEqual(alerts_ordered, expected)
        self.assertEqual(alerts_reversed, expected)

    def test_same_day_alerts_sorted_numerically_then_lexicographically_by_rule_id(self) -> None:
        # Deliberately unsorted input order to prove sorting actually occurs.
        rules = [
            UtilizationRule("rule-a", "host-a", Decimal("80"), Decimal("0")),
            UtilizationRule("10", "host-a", Decimal("80"), Decimal("0")),
            UtilizationRule("2", "host-a", Decimal("80"), Decimal("0")),
        ]
        records = [make_record(0, 850, 1000, host="host-a")]
        alerts = evaluate_rules(records, rules)
        self.assertEqual([a.rule_id for a in alerts], ["2", "10", "rule-a"])

    def test_empty_rule_list_and_absent_host_and_no_qualifying_alerts(self) -> None:
        records = [make_record(0, 100, 1000, host="host-a")]
        self.assertEqual(evaluate_rules(records, []), [])
        absent_rule = UtilizationRule("1", "missing-host", Decimal("80"), Decimal("2"))
        self.assertEqual(evaluate_rules(records, [absent_rule]), [])
        quiet_rule = UtilizationRule("2", "host-a", Decimal("80"), Decimal("2"))
        self.assertEqual(evaluate_rules(records, [quiet_rule]), [])

    def test_decimal_formatting_strips_trailing_zeros_without_scientific_notation(self) -> None:
        rules = [
            UtilizationRule("1", "host-a", Decimal("100.00"), Decimal("5.0")),
            DailyGrowthRule("2", "host-a", Decimal("40.50"), streak_days=1),
            DaysToFullRule("3", "host-a", lookback_days=1, max_days_left=Decimal("5.00")),
            InodeDivergenceRule("4", "host-a", Decimal("10.0")),
        ]
        records = [
            make_record(0, 800, 1000, inode_pct=85, host="host-a"),   # util 80%, gap 5 < 10
            make_record(1, 1000, 1000, inode_pct=90, host="host-a"),  # util 100%, delta +200, rem 0, gap -10
        ]
        alerts = [a.format_line() for a in evaluate_rules(records, rules)]
        self.assertEqual(
            alerts,
            [
                "2026-09-02 1 host-a utilization_pct >= 100%",
                "2026-09-02 2 host-a daily_growth_gb >= 40.5GB (1d)",
                "2026-09-02 3 host-a days_to_full <= 5d (1d)",
            ],
        )

    def test_input_row_permutation_invariance(self) -> None:
        rules = [
            UtilizationRule("1", "db", Decimal("85"), Decimal("3")),
            DailyGrowthRule("2", "db", Decimal("30"), streak_days=2),
            DaysToFullRule("3", "db", lookback_days=2, max_days_left=5),
            InodeDivergenceRule("4", "db", Decimal("10")),
        ]
        base_records = [
            make_record(0, 700, 1000, inode_pct=75, host="db"),
            make_record(1, 750, 1000, inode_pct=86, host="db"),
            make_record(2, 800, 1000, inode_pct=88, host="db"),
            make_record(3, 860, 1000, inode_pct=97, host="db"),
        ]
        baseline = [a.format_line() for a in evaluate_rules(base_records, rules)]
        # Test several permutations including all 24 permutations of 4 items
        for perm in itertools.permutations(base_records):
            self.assertEqual(
                [a.format_line() for a in evaluate_rules(list(perm), rules)],
                baseline,
            )


if __name__ == "__main__":
    unittest.main()
