import pytest
from app.analytics.metrics import (
    MetricRow, aggregate_ctr, calculate_period_delta,
    calculate_period_pct_change, impression_weighted_position, position_bucket,
)


def test_aggregate_ctr():
    assert aggregate_ctr(10, 100) == 0.1
    assert aggregate_ctr(0, 100) == 0.0
    assert aggregate_ctr(0, 0) is None
    assert aggregate_ctr(5, 0) is None
    assert aggregate_ctr(5, -1) is None


def test_calculate_weighted_position():
    assert impression_weighted_position([MetricRow(0, impressions, position=position) for position, impressions in [(1.0, 100), (2.0, 100)]]) == 1.5
    assert impression_weighted_position([MetricRow(0, impressions, position=position) for position, impressions in [(1.0, 100), (3.0, 300)]]) == 2.5
    assert impression_weighted_position([MetricRow(0, impressions, position=position) for position, impressions in []]) is None
    assert impression_weighted_position([MetricRow(0, impressions, position=position) for position, impressions in [(1.0, 0), (2.0, 0)]]) is None
    assert impression_weighted_position([MetricRow(0, impressions, position=position) for position, impressions in [(None, 100)]]) is None


def test_calculate_period_pct_change():
    assert calculate_period_pct_change(150, 100) == 50.0
    assert calculate_period_pct_change(50, 100) == -50.0
    assert calculate_period_pct_change(100, 100) == 0.0
    assert calculate_period_pct_change(100, 0) is None
    assert calculate_period_pct_change(None, 100) is None
    assert calculate_period_pct_change(100, None) is None


def test_calculate_period_pct_change():
    assert calculate_period_pct_change(0.04, 0.02) == 100.0
    assert calculate_period_pct_change(0.02, 0.04) == -50.0
    assert calculate_period_pct_change(0.05, 0.0) is None
    assert calculate_period_pct_change(None, 0.05) is None


def test_calculate_period_delta():
    # Lower is better in position; 3.5 is improved over 5.0
    assert calculate_period_delta(3.5, 5.0) == -1.5
    assert calculate_period_delta(6.0, 4.0) == 2.0
    assert calculate_period_delta(None, 4.0) is None
    assert calculate_period_delta(4.0, None) is None


def test_position_bucket():
    assert position_bucket(0.0) == "no_data"
    assert position_bucket(-1.0) == "no_data"
    assert position_bucket(None) == "no_data"

    assert position_bucket(1.0) == "1-3"
    assert position_bucket(3.0) == "1-3"
    assert position_bucket(3.1) == "4-10"
    assert position_bucket(10.0) == "4-10"
    assert position_bucket(10.1) == "11-20"
    assert position_bucket(20.0) == "11-20"
    assert position_bucket(20.1) == "21-50"
    assert position_bucket(50.0) == "21-50"
    assert position_bucket(50.1) == "51-100"
    assert position_bucket(100.0) == "51-100"
    assert position_bucket(100.1) == "100+"
    assert position_bucket(250.0) == "100+"
