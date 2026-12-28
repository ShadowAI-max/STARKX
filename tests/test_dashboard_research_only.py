from pathlib import Path


def test_dashboard_does_not_expose_actionable_trade_instructions():
    source = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(
        encoding="utf-8"
    )

    assert "Hypothetical Trade Plan" not in source
    assert "trade_plan.get(" not in source
    assert "confidence.get(" not in source
    assert "Overall bias:" not in source
    assert "BUY/SELL signals" not in source
