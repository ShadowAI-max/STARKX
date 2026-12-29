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


def test_dashboard_has_narrow_screen_layout_rules():
    source = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(
        encoding="utf-8"
    )

    assert "@media (max-width: 768px)" in source
    assert '[data-testid="stHorizontalBlock"]' in source
    assert "min-width:100%" in source
    assert "No trade execution" in source


def test_dashboard_raw_report_hides_action_fields():
    source = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(
        encoding="utf-8"
    )

    assert 'hidden_fields = {"chart", "signal", "trade_plan", "confidence"}' in source
    assert "if k not in hidden_fields" in source


def test_dynamic_report_text_is_html_escaped_before_rendering():
    source = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(
        encoding="utf-8"
    )

    assert "from html import escape as html_escape" in source
    assert "return html_escape(str(value if value is not None else \"N/A\"), quote=True)" in source
    assert "{_html_text(report.get('primary_timeframe'))}" in source
