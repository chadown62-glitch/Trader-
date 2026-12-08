"""Coût vu par le modèle à l'apprentissage : option « coût complet » (ia-cout-v1), désactivée par défaut."""
import pytest

import sentinelle.services.training as training
from sentinelle.config import DEFAULT_SETTINGS, SettingsError
from sentinelle.market.sources import SyntheticSource
from sentinelle.services.core import App


def open_app(tmp_path, quote="USDC", **ai):
    symbols = [f"BTC/{quote}", f"ETH/{quote}"]
    return App(tmp_path, source=SyntheticSource(symbols, days=5), start=False,
               settings_override={"general": {"quote": quote, "watchlist": symbols}, "market": {"source": "synthetic"}, "ai": ai})


def decision_fee(app, symbol):
    app.hub.load_markets()
    broker = app.runtime(app.main_account()["id"]).broker
    return broker.fee_rate + broker.conversion_cost(symbol)


def test_default_is_unchanged_and_option_matches_the_decision_cost(tmp_path):
    assert "full_cost_training" not in DEFAULT_SETTINGS["ai"]  # absente = désactivée ; défauts gelés intacts
    app = open_app(tmp_path / "a")
    try:
        assert app.portfolio_mode() == "main" and app.main_account()["quote"] == "EUR"
        assert app.training_fee(app.settings) == 0.001  # défaut : frais seuls, comme avant
        assert decision_fee(app, "BTC/USDC") == pytest.approx(0.0015)  # l'agent décide frais + change
        app.update_settings({"ai": {"full_cost_training": True}})
        assert app.training_fee(app.settings) == pytest.approx(decision_fee(app, "BTC/USDC"))  # cohérent
    finally:
        app.db.close()


def test_no_conversion_no_extra_cost(tmp_path):
    app = open_app(tmp_path / "b", quote="EUR", full_cost_training=True)
    try:
        assert app.training_fee(app.settings) == 0.001 == pytest.approx(decision_fee(app, "BTC/EUR"))
    finally:
        app.db.close()


def test_training_builds_its_samples_with_the_chosen_cost(tmp_path, monkeypatch):
    seen = []

    class Stop(Exception):
        pass

    def spy(hist, tf, enabled, fee, slip, **kw):
        seen.append((fee, slip))
        raise Stop

    monkeypatch.setattr(training, "build_dataset", spy)
    for on in (False, True):
        app = open_app(tmp_path / str(on), full_cost_training=on)
        try:
            with pytest.raises(Stop):
                app._train_impl(lambda *a: None, app.settings, "4h", 30, False)
        finally:
            app.db.close()
    assert seen == [(0.001, pytest.approx(0.0005)), (pytest.approx(0.0015), pytest.approx(0.0005))]


def test_setting_is_validated(tmp_path):
    app = open_app(tmp_path / "c")
    try:
        with pytest.raises(SettingsError):
            app.update_settings({"ai": {"full_cost_training": "oui"}})
        assert "full_cost_training" not in app.settings["ai"]
        app.update_settings({"ai": {"full_cost_training": False}})
        assert app.settings["ai"]["full_cost_training"] is False and app.training_fee(app.settings) == 0.001
    finally:
        app.db.close()
