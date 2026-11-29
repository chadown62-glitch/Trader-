"""Facteurs de performance de la V5 : régime causal, contribution par crypto, concentration, marché équipondéré,
sur données construites (aucun réseau)."""

import numpy as np
import pandas as pd
import pytest

from sentinelle.scalp import facteurs_v5 as F

START = F.day_number("2024-01-01")


def _tables(n=160, seed=0):
    rng = np.random.default_rng(seed)
    idx = np.arange(START - 60, START - 60 + n)
    closes = {}
    for k, s in enumerate(F.SYMBOLS):
        drift = 0.004 if k < 3 else -0.001
        closes[s] = 100 * np.exp(np.cumsum(rng.normal(drift, 0.02, n)))
    c = pd.DataFrame(closes, index=idx)
    o = c.shift(1).fillna(c.iloc[0])
    return o, c


def test_the_regime_of_day_d_only_reads_closes_up_to_d_minus_1():
    _, c = _tables(400)
    base = F.regime(c, days=50)
    d = c.index[300]
    moved = c.copy()
    moved.loc[d:, "BTCUSDT"] *= 10  # tout le futur du BTC, à partir du jour d, est bouleversé
    after = F.regime(moved, days=50)
    assert base.loc[:d].tolist() == after.loc[:d].tolist()  # le jour d n'en sait rien
    assert set(base.unique()) <= {"haussier", "baissier", "indéterminé"} and base.iloc[:50].eq("indéterminé").all()


def test_contributions_add_up_to_the_gain_of_the_window():
    o, c = _tables(200)
    res = F.run_v5(o, c, F.day_label(START), F.day_label(START + 120))
    pnl = F.attribution(res, o, c)
    assert sum(pnl.values()) == pytest.approx(res["final_equity"] - F.CAPITAL, abs=1e-9)
    assert res["trades"], "la V5 doit avoir échangé sur ces données"


def test_concentration_reports_the_return_without_the_best_months():
    monthly = pd.Series([0.10, -0.05, 1.00, 0.02], index=["a", "b", "c", "d"])
    out = F.concentration(monthly)
    total = 1.10 * 0.95 * 2.00 * 1.02
    assert out["meilleur_mois"] == "c" and out["rendement_total"] == pytest.approx(total - 1)
    assert out["rendement_sans_le_meilleur_mois"] == pytest.approx(total / 2.0 - 1)
    assert out["rendement_sans_les_3_meilleurs_mois"] == pytest.approx(0.95 - 1)
    assert out["part_du_gain_log_meilleur_mois"] == pytest.approx(np.log(2.0) / np.log(total))


def test_the_equal_weight_market_rebalances_monthly_on_listed_coins():
    idx = np.arange(F.day_number("2024-01-30"), F.day_number("2024-03-01"))
    c = pd.DataFrame({s: 100.0 for s in F.SYMBOLS}, index=idx)
    c.loc[:, "BTCUSDT"] = np.linspace(100, 130, len(idx))
    c.loc[c.index < F.day_number("2024-02-01"), "SOLUSDT"] = np.nan  # pas encore cotée en janvier
    m = F.market_equal_weight(c, "2024-01-31", "2024-02-29")
    assert m.index[0] == F.day_number("2024-01-31")
    jan = m.loc[F.day_number("2024-01-31")]
    assert jan == pytest.approx(F.CAPITAL * (1 + (c.loc[F.day_number("2024-01-31"), "BTCUSDT"] / c.loc[F.day_number("2024-01-30"), "BTCUSDT"] - 1) / 7))
    assert np.isfinite(m).all()


def test_the_regime_split_compounds_back_to_the_whole_window():
    o, c = _tables(300, seed=3)
    labels = F.regime(c, days=50)
    rep = F.window_report(o, c, F.day_label(START), F.day_label(START + 200), labels)
    parts = rep["par_regime"]
    total = np.prod([1 + p["rendement_v5"] for p in parts.values()]) - 1
    assert total == pytest.approx(rep["rendement"], rel=1e-9, abs=1e-12)
    assert rep["controle_contribution"]["somme_eur"] == pytest.approx(rep["controle_contribution"]["gain_eur"], abs=1e-9)


def test_v1_1_market_weights_only_read_the_close_before_the_month():
    """Réserve de GPT Work sur 56f116e : seule la dernière clôture du mois change ; les poids initiaux ne bougent pas."""
    idx = np.arange(F.day_number("2024-01-31"), F.day_number("2024-03-01"))
    c = pd.DataFrame({s: np.nan for s in F.SYMBOLS}, index=idx)
    c["BTCUSDT"], c["ETHUSDT"] = 100.0, np.linspace(100, 160, len(idx))
    cut = c.copy()
    cut.loc[F.day_number("2024-02-29"), "ETHUSDT"] = np.nan  # seule la dernière clôture de février manque
    new, new_cut = (F.market_equal_weight(x, "2024-02-01", "2024-02-29") for x in (c, cut))
    assert new.iloc[:-1].tolist() == pytest.approx(new_cut.iloc[:-1].tolist())  # poids et marques inchangés avant le trou
    stats = {}
    last = F.market_equal_weight(cut, "2024-02-01", "2024-02-29", stats=stats).iloc[-1]
    assert stats["marques_reportees"] == 1 and last == pytest.approx(new_cut.iloc[-2])  # marque reportée, jamais retirée
    old, old_cut = (F.market_equal_weight(x, "2024-02-01", "2024-02-29", version="1.0") for x in (c, cut))
    assert old.iloc[0] != pytest.approx(old_cut.iloc[0])  # 1.0 : ETH disparaissait du panier dès le 1er février
    assert old.tolist() == pytest.approx(new.tolist())  # sans trou, les deux versions coïncident
    with pytest.raises(ValueError):
        F.market_equal_weight(c, "2024-02-01", "2024-02-29", version="9.9")


def test_a_month_without_an_eve_waits_for_the_first_observable_close_and_is_counted():
    """Réserve de GPT Work sur df6e286 : A = [1, 1], B = [1, 2] les 1er et 2 février, aucune veille dans les données."""
    idx = np.arange(F.day_number("2024-02-01"), F.day_number("2024-02-03"))
    c = pd.DataFrame({s: np.nan for s in F.SYMBOLS}, index=idx)
    c["BTCUSDT"], c["ETHUSDT"] = [1.0, 1.0], [1.0, 2.0]
    stats = {}
    m = F.market_equal_weight(c, "2024-02-01", "2024-02-02", stats=stats)
    assert m.tolist() == pytest.approx([30.0, 45.0]) and stats["debuts_sans_veille"] == 1  # premier jour plat
    c.iloc[0, c.columns.get_loc("ETHUSDT")] = np.nan  # première clôture de B absente : B n'est pas un constituant
    assert F.market_equal_weight(c, "2024-02-01", "2024-02-02").tolist() == pytest.approx([30.0, 30.0])
