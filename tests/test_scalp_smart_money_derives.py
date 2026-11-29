"""H1 — meilleurs traders contre la foule : relevé du jour, causalité du signal, comptabilité, tests, poches et chaîne
complète, sur données construites (aucun réseau)."""

import io
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from sentinelle.scalp import smart_money_derives as H

D0 = H.day_number("2024-01-01")


def _zip(tmp_path, rows):
    buf = io.StringIO()
    pd.DataFrame(rows, columns=["create_time", "symbol", "sum_open_interest", "sum_open_interest_value",
                                "count_toptrader_long_short_ratio", "sum_toptrader_long_short_ratio",
                                "count_long_short_ratio", "sum_taker_long_short_vol_ratio"]).to_csv(buf, index=False)
    path = tmp_path / "m.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("m.csv", buf.getvalue())
    return path


def test_the_reading_is_the_last_valid_one_of_the_day(tmp_path):
    rows = [("2024-01-01 23:50:00", "BTCUSDT", 1, 1, 1, 1.5, 2.0, 1),
            ("2024-01-01 23:55:00", "BTCUSDT", 1, 1, 1, 0.0, 2.0, 1),  # relevé nul : lacune
            ("2024-01-02 00:00:00", "BTCUSDT", 1, 1, 1, 9.0, 9.0, 1)]  # jour suivant : jamais lu
    assert H.reading(_zip(tmp_path, rows), "2024-01-01") == (1.5, 2.0)
    assert H.reading(_zip(tmp_path, rows[1:2]), "2024-01-01") is None


def _metrics(n=900, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.Index(D0 + np.arange(n), name="day")
    return pd.DataFrame({"top": np.exp(rng.normal(0, 0.1, n)), "crowd": np.exp(rng.normal(0, 0.1, n))}, index=idx)


def test_the_signal_of_day_d_never_reads_later_days_and_needs_a_year_of_history():
    m = _metrics()
    base = H.signal(m)
    later = m.copy()
    later.iloc[500:, :] = later.iloc[500:, :] * 7.0  # tout l'avenir à partir du jour 500 est bouleversé
    moved = H.signal(later)
    assert base["achat"].iloc[:500].tolist() == moved["achat"].iloc[:500].tolist()
    assert not base["achat"].iloc[:H.MIN_HISTORY].any()  # moins de 365 relevés antérieurs : liquidités
    m.iloc[600, 0] = np.nan
    assert not H.signal(m)["achat"].iloc[600] and not H.signal(m)["valide"].iloc[600]  # relevé manquant : liquidités, hors T1
    on = base["achat"].iloc[H.MIN_HISTORY + 1:]
    assert 0.2 < on.mean() < 0.45  # environ un tiers des jours au-dessus du quantile 2/3


def test_returns_hold_from_open_to_open_and_pay_each_change_and_the_final_sale():
    days = pd.Index(D0 + np.arange(6))
    opens = pd.Series([100.0, 100.0, 110.0, 121.0, 121.0, 133.1, 133.1, 133.1], index=D0 + np.arange(8))
    decisions = pd.Series([False, True, True, False, True, False], index=days)
    f = H.daily_returns(opens, decisions, 0.001)
    assert f.index[0] == D0 + 1 and f["p"].tolist() == [0, 1, 1, 0, 1, 0]
    assert f["r"].iloc[1] == pytest.approx(0.10) and f["turn"].tolist() == [0, 1, 0, 1, 1, 1]
    assert f["net"].iloc[1] == pytest.approx(0.10 - 0.001) and f["net"].iloc[3] == pytest.approx(-0.001)
    closes = opens * 1.0
    eq, fees = H.equity_curve(f, opens, closes, 30.0, 0.001)
    assert eq.iloc[-1] == pytest.approx(30.0 * np.prod(1 + f["net"].to_numpy()))
    assert fees > 0 and eq.iloc[0] == 30.0
    gap = H.daily_returns(opens.iloc[:-1], decisions, 0.001)  # dernier cours absent : jamais reconstitué
    assert np.isfinite(gap["net"]).all() and not gap["trou_en_position"].any()  # liquidités ce jour-là
    hold = H.daily_returns(opens, pd.Series(True, index=days), 0.001)
    assert hold["net"].iloc[-1] == pytest.approx(hold["r"].iloc[-1] - 0.001)  # vente finale payée


def test_the_shift_test_separates_a_real_predictor_from_noise():
    rng = np.random.default_rng(3)
    r = rng.normal(0, 0.02, 800)
    noise = (rng.random(800) < 0.33).astype(float)
    assert H.shift_test(r, noise, H.edge)["p_unilaterale"] > 0.05
    oracle = (r > 0).astype(float)
    t = H.shift_test(r, oracle, H.edge)
    assert t["p_unilaterale"] < 0.01 and t["decalages"] == 800 - 2 * H.MIN_SHIFT + 1
    lo, hi = H.block_ci(r, oracle, draws=500)
    assert lo < H.edge(r, oracle) < hi


def test_two_sleeves_without_rebalancing_compare_with_the_witness_alone():
    t = pd.date_range("2024-09-02", "2024-12-30", freq="D")
    h1 = pd.Series(1.0, index=t)  # H1 en liquidités
    witness = pd.Series(np.linspace(1.0, 1.2, len(t)), index=t)
    out = H.sleeves(h1, witness, "2024-09-02", "2024-12-30")
    assert out["temoin_seul_30_eur"]["capital_final_eur"] == pytest.approx(30 * witness.iloc[-1] / witness.iloc[0], rel=1e-6)
    assert out["combine_30_eur"]["capital_final_eur"] == pytest.approx(15 + 15 * witness.iloc[-1], rel=1e-6)
    assert out["apport_marginal"]["geometrique_points"] < 0 and not out["apport_marginal_favorable"]
    assert out["correlation"] is None  # une poche plate : corrélation indéfinie


def test_main_writes_the_two_holm_tests_and_both_witnesses(monkeypatch, tmp_path):
    n = H.day_number("2026-08-31") - H.day_number(H.FIRST_DAY) + 1
    idx = pd.Index(H.day_number(H.FIRST_DAY) + np.arange(n), name="day")
    rng = np.random.default_rng(7)
    m = pd.DataFrame({"top": np.exp(rng.normal(0, 0.1, n)), "crowd": np.exp(rng.normal(0, 0.1, n))}, index=idx)
    monkeypatch.setattr(H, "load_metrics", lambda *a, **k: (m, "sha"))
    px = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n + 1)))
    bars = pd.DataFrame({"o": px[:-1], "c": px[1:], "l": px[:-1] * 0.99}, index=idx)
    monkeypatch.setattr(H.moteur, "daily_bars", lambda *a, **k: (bars, {}))
    t = pd.date_range("2024-08-26", "2026-09-01", freq="D")
    monkeypatch.setattr(H, "r2_rapide", lambda cache: (pd.Series(np.linspace(1, 1.1, len(t)), index=t), {"identique": True}))
    days = idx.to_numpy()
    np.savez(tmp_path / "r2.npz", returns=np.full(len(days), 0.0005), days=days)
    out = H.main(["--r2-annuel-series", str(tmp_path / "r2.npz"), "--out", str(tmp_path / "r.json"), "--trials", str(tmp_path / "t.jsonl")])
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert saved["schema"] == "scalp-smart-money-derives-v1" and len(saved["tests"]) == 2 and all("p_holm" in x for x in saved["tests"])
    assert {"avec_r2_rapide", "avec_r2_annuel", "cash_30_eur", "btc_conserve_30_eur"} <= set(saved)
    assert json.loads((tmp_path / "t.jsonl").read_text(encoding="utf-8"))["kind"] == "result"
    assert out["candidate_observation_prospective"] in (True, False) and saved["ordres"] > 0


# -- version 1.1 : grille fine, bornes comprises (même défaut que celui relevé par GPT Work sur #218) --------------------
def test_v1_1_the_fine_grid_sees_the_intraweek_drawdown_missed_on_mondays():
    t = pd.to_datetime(["2024-09-02 00:00", "2024-09-04 00:00", "2024-09-08 12:00", "2024-09-09 00:00", "2024-09-16 00:00"])
    witness = pd.Series([1.0, 0.6, 1.0, 1.0, 1.0], index=t)  # 30 → 18 le mercredi → 30 avant le lundi
    h1 = pd.Series(1.0, index=pd.date_range("2024-09-02", "2024-09-16", freq="D"))
    out = H.sleeves(h1, witness, "2024-09-02", "2024-09-16")
    assert out["marquage_au_pas"]["temoin_seul_30_eur"]["drawdown_max"] == 0.0
    assert out["temoin_seul_30_eur"]["drawdown_max"] == pytest.approx(0.40)
    assert out["combine_30_eur"]["drawdown_max"] == pytest.approx(0.20) and out["comparaison"] == "déterminée"
    assert out["fin"] == "2024-09-16 23:59:59.999000"


def test_v1_1_a_missing_value_makes_the_comparison_undetermined_and_the_1_0_replay_is_unchanged(monkeypatch):
    t = pd.date_range("2024-09-02", "2024-09-30", freq="D")
    witness = pd.Series(np.linspace(1.0, 1.1, len(t)), index=t)
    h1 = pd.Series(1.0, index=t)
    bad = witness.copy()
    bad.iloc[4] = np.nan
    out = H.sleeves(h1, bad, "2024-09-02", "2024-09-30")
    assert out["valeurs_manquantes"] == 1 and out["apport_marginal_favorable"] is None
    monkeypatch.setattr(H, "VERSION", "1.0")
    old = H.sleeves(h1, witness, "2024-09-02", "2024-09-30")
    assert "marquage_au_pas" not in old and old["points"] == 5 and old["pas"] == "W-MON"
