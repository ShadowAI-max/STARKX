import pytest

from intelligence.multi_timeframe.consensus import build_consensus


class TestBuildConsensus:
    def test_no_valid_timeframes_returns_status(self):
        assert build_consensus({}) == {"status": "NO VALID TIMEFRAMES"}
        assert build_consensus({"1h": {"status": "INSUFFICIENT DATA"}}) == {"status": "NO VALID TIMEFRAMES"}
        assert build_consensus({"1h": {"status": "ERROR: boom"}}) == {"status": "NO VALID TIMEFRAMES"}

    def test_bullish_consensus(self):
        reports = {
            "1h": {"status": "OK", "bias": "BULLISH"},
            "4h": {"status": "OK", "bias": "BULLISH"},
            "1d": {"status": "OK", "bias": "BEARISH"},
            "1w": {"status": "OK", "bias": "NEUTRAL"},
        }
        summary = build_consensus(reports)
        assert summary["status"] == "OK"
        assert summary["overall_bias"] == "BULLISH"
        assert summary["timeframes_checked"] == 4
        assert summary["bullish_timeframes"] == 2
        assert summary["bearish_timeframes"] == 1
        assert summary["neutral_timeframes"] == 1
        assert summary["agreement_percent"] == 50.0

    def test_bearish_consensus(self):
        reports = {
            "1h": {"status": "OK", "bias": "BEARISH"},
            "4h": {"status": "OK", "bias": "BEARISH"},
            "1d": {"status": "OK", "bias": "BULLISH"},
        }
        summary = build_consensus(reports)
        assert summary["overall_bias"] == "BEARISH"
        assert summary["agreement_percent"] == pytest.approx(66.7, abs=0.1)

    def test_mixed_when_tied(self):
        reports = {
            "1h": {"status": "OK", "bias": "BULLISH"},
            "4h": {"status": "OK", "bias": "BEARISH"},
        }
        summary = build_consensus(reports)
        assert summary["overall_bias"] == "MIXED"
        assert summary["agreement_percent"] == 50.0

    def test_ignores_invalid_timeframes(self):
        reports = {
            "1m": {"status": "INSUFFICIENT DATA"},
            "5m": {"status": "ERROR: something"},
            "1h": {"status": "OK", "bias": "BULLISH"},
        }
        summary = build_consensus(reports)
        assert summary["timeframes_checked"] == 1
        assert summary["overall_bias"] == "BULLISH"
        assert summary["agreement_percent"] == 100.0

    def test_all_neutral_results_in_mixed(self):
        reports = {
            "1h": {"status": "OK", "bias": "NEUTRAL"},
            "4h": {"status": "OK", "bias": "NEUTRAL"},
        }
        summary = build_consensus(reports)
        assert summary["overall_bias"] == "MIXED"
        assert summary["neutral_timeframes"] == 2
        assert summary["agreement_percent"] == 0.0

    def test_single_valid_timeframe(self):
        reports = {"1d": {"status": "OK", "bias": "BEARISH"}}
        summary = build_consensus(reports)
        assert summary["overall_bias"] == "BEARISH"
        assert summary["timeframes_checked"] == 1
        assert summary["agreement_percent"] == 100.0
