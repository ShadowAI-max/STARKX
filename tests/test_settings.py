import os

from config.settings import MT5Settings


class TestMT5Settings:
    def test_defaults(self, monkeypatch):
        for k in ["MT5_LOGIN","MT5_PASSWORD","MT5_SERVER","MT5_PATH","MT5_SYMBOL","MT5_TIMEFRAMES","MT5_BARS","MT5_POLL_SECONDS"]:
            monkeypatch.delenv(k, raising=False)
        s = MT5Settings.from_env()
        assert s.symbol == "XAUUSD"
        assert "H1" in s.timeframes
        assert s.bars >= 50
        assert s.login is None
        assert s.password is None

    def test_env_overrides_and_masking(self, monkeypatch):
        monkeypatch.setenv("MT5_LOGIN", "12345")
        monkeypatch.setenv("MT5_PASSWORD", "secret")
        monkeypatch.setenv("MT5_SERVER", "Exness-MT5Trial")
        monkeypatch.setenv("MT5_SYMBOL", "EURUSD")
        monkeypatch.setenv("MT5_TIMEFRAMES", "M15,H1,H4")
        monkeypatch.setenv("MT5_BARS", "500")
        s = MT5Settings.from_env()
        assert s.login == 12345
        assert s.server == "Exness-MT5Trial"
        assert s.symbol == "EURUSD"
        assert s.timeframes == ["M15", "H1", "H4"]
        assert s.bars == 500
        masked = s.masked()
        assert masked["password_set"] is True
        assert "password" not in masked or masked.get("password") != "secret"  # masked doesn't expose raw password
        assert masked["login"] == 12345

    def test_invalid_numbers_fall_back(self, monkeypatch):
        monkeypatch.setenv("MT5_BARS", "not-a-number")
        monkeypatch.setenv("MT5_POLL_SECONDS", "bad")
        s = MT5Settings.from_env()
        assert s.bars == 300
        assert s.poll_seconds == 15
