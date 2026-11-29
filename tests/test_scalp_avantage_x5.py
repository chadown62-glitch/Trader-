"""X5 hors échantillon et apport marginal à R2 : portefeuille identique à #215, fenêtre, incertitude, combinaison,
contrôle de R2 et chaîne complète, sur données construites (aucun réseau)."""

import json

import numpy as np
import pandas as pd
import pytest

from sentinelle.scalp import avantage_x5 as A
from sentinelle.scalp import flux_memecoins as F

T0 = int(pd.Timestamp("2024-01-01", tz="UTC").value // 10**6)


def _event_frame(n=600, at=300, jump=4.0, share=0.65, move=0.01, after=1.0):
    c = np.full(n, 1.0)
    c[at] = 1.0 + move
    c[at + 1:] = (1.0 + move) * after
    v = np.full(n, 100.0)
    v[at] = 100.0 * jump
    tb = 0.5 * v
    tb[at] = share * v[at]
    o = np.r_[c[0], c[:-1]]
    idx = pd.Index(T0 + F.HOUR_MS * np.arange(n, dtype="int64"), name="t")
    return pd.DataFrame({"o": o, "h": np.maximum(o, c) * 1.001, "l": np.minimum(o, c) * 0.999, "c": c, "v": v, "tb": tb,
                         "cote": True}, index=idx)


def _feats(**kw):
    frames = {"AAA": _event_frame(at=300, **kw), "BBB": _event_frame(at=420, **kw), "CCC": _event_frame(at=300, **kw)}
    return {n: F.features(fr) for n, fr in frames.items()}


@pytest.mark.parametrize("after", [1.0, 1.05, 0.95])
def test_the_curve_portfolio_reproduces_the_frozen_portfolio_of_215(after):
    feats = _feats(after=after)
    eq, p = A.portfolio_curve(feats)
    ref = F.portfolio(feats, A.POLICY, F.SIDE, A.END)
    assert p["capital_final_eur"] == pytest.approx(ref["capital_final_eur"])
    assert p["drawdown_max"] == pytest.approx(ref["drawdown_max"])
    assert p["transactions"] == ref["transactions"] and p["geometrique_hebdomadaire"] == pytest.approx(ref["geometrique_hebdomadaire"])
    assert eq.iloc[-1] == pytest.approx(ref["capital_final_eur"]) and not eq.isna().any()


def test_the_window_removes_events_but_keeps_the_causal_features():
    feats = _feats()
    cut = int(feats["BBB"]["t"][400])
    out = A.restrict(feats, cut, cut + 10**9)
    assert not out["AAA"]["event"].any() and out["BBB"]["event"].sum() == 1  # l'événement de l'heure 420 reste
    assert np.array_equal(out["AAA"]["atr"], feats["AAA"]["atr"], equal_nan=True)


def test_a_small_sleeve_refuses_every_buy_under_the_ten_euro_floor():
    feats = _feats()
    _, p = A.portfolio_curve(feats, capital=12.0)  # 80 % de 12 € = 9,60 € < 10 €
    assert p["transactions"] == 0 and p["achats_refuses_sous_10_eur"] >= 2 and p["capital_final_eur"] == 12.0
    _, p15 = A.portfolio_curve(feats, capital=15.0)  # 12 € engagés : au-dessus du plancher
    assert p15["transactions"] >= 1


def test_the_cluster_interval_contains_the_mean_and_is_reproducible():
    rng = np.random.default_rng(1)
    frame = pd.DataFrame({"code": np.arange(200) % 50, "x": rng.normal(0.01, 0.02, 200)})
    lo, hi = A.cluster_ci(frame, "x", draws=2000)
    assert lo < frame["x"].mean() < hi and hi - lo < 0.02
    assert A.cluster_ci(frame, "x", draws=2000) == [lo, hi]
    assert A.cluster_ci(pd.DataFrame({"code": [], "x": []}), "x") is None


def test_the_combination_adds_two_sleeves_without_rebalancing():
    start, end = T0, T0 + 27 * A.DAY_MS + 23 * F.HOUR_MS  # 28 jours
    hours = pd.to_datetime(np.arange(start, end + F.HOUR_MS, F.HOUR_MS), unit="ms")
    flat = pd.Series(15.0, index=hours)
    days = np.arange(start // A.DAY_MS, end // A.DAY_MS + 1)
    r2 = pd.Series(0.01, index=days)  # +1 % par jour
    out = A.combine(flat, r2, start, end)
    final_r2 = 30 * 1.01 ** 28
    assert out["r2_seul_30_eur"]["capital_final_eur"] == pytest.approx(final_r2)
    assert out["combine_30_eur"]["capital_final_eur"] == pytest.approx(15 + 15 * 1.01 ** 28)
    assert out["combine_30_eur"]["drawdown_max"] == 0.0 and out["apport_marginal"]["geometrique_points"] < 0
    assert not out["apport_marginal_favorable"] and out["jours"] == 28


def test_the_r2_check_compares_with_the_published_statistics():
    assert A.r2_check(dict(A.R2_PUBLISHED))["identique"]
    off = dict(A.R2_PUBLISHED, max_drawdown_pct=A.R2_PUBLISHED["max_drawdown_pct"] + 0.1)
    assert not A.r2_check(off)["identique"] and not A.r2_check(off)["concordant_a_0_001_point"]
    near = dict(A.R2_PUBLISHED, return_pct=A.R2_PUBLISHED["return_pct"] + 1e-5)
    assert not A.r2_check(near)["identique"] and A.r2_check(near)["concordant_a_0_001_point"]


def test_main_writes_the_two_holm_tests_and_the_combination(monkeypatch, tmp_path):
    frames = {n: _event_frame(n=900, at=300 + 30 * i) for i, n in enumerate(A.UNIVERSE)}
    monkeypatch.setattr(A, "load", lambda *a, **k: frames)
    monkeypatch.setattr(A, "WINDOW", ("2024-01-01 00:00", "2024-02-07 11:00"))
    days = np.arange(T0 // A.DAY_MS - 5, T0 // A.DAY_MS + 60)
    np.savez(tmp_path / "r2.npz", returns=np.full(len(days), 0.001), days=days)
    out = A.main(["--r2-series", str(tmp_path / "r2.npz"), "--out", str(tmp_path / "r.json"), "--trials", str(tmp_path / "t.jsonl")])
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert saved["schema"] == "scalp-avantage-x5-v1" and len(saved["tests"]) == 2 and all("p_holm" in t for t in saved["tests"])
    assert saved["x5"]["transactions"] >= 1 and saved["r2"]["sha256"]
    assert {"r2_seul_30_eur", "combine_30_eur", "apport_marginal"} <= set(saved["combinaison_avec_r2"])
    assert json.loads((tmp_path / "t.jsonl").read_text(encoding="utf-8"))["kind"] == "result"
    assert out["candidate_observation_prospective"] is False


# -- version 1.1 (audit de GPT Work sur d6a7d29) -------------------------------------------------------------------------
def test_v1_1_the_initial_capital_is_the_first_peak_of_the_drawdown():
    eq = pd.Series([24.0, 24.0], index=pd.to_datetime(["2024-01-01", "2024-01-02"]))
    assert A.curve_stats(eq, 30.0, "1.0")["drawdown_max"] == 0.0  # contre-exemple de la revue (v1.0)
    assert A.curve_stats(eq, 30.0, "1.1")["drawdown_max"] == pytest.approx(0.20)


def test_v1_1_a_missing_r2_day_is_reported_as_missing_coverage_not_as_cash():
    start, end = T0, T0 + 9 * A.DAY_MS + 23 * F.HOUR_MS
    hours = pd.to_datetime(np.arange(start, end + F.HOUR_MS, F.HOUR_MS), unit="ms")
    days = np.arange(start // A.DAY_MS, end // A.DAY_MS + 1)
    r2 = pd.Series(0.01, index=np.delete(days, [3, 4]))  # deux jours sans rendement R2
    out = A.combine(pd.Series(15.0, index=hours), r2, start, end)
    cover = out["couverture_r2_manquante"]
    assert cover["jours"] == 2 and cover["dates"] == [str(pd.Timestamp(int(d) * A.DAY_MS, unit="ms").date()) for d in days[[3, 4]]]


def test_v1_1_two_sleeves_with_r2_rapide_are_marked_each_monday():
    t = pd.date_range("2024-09-02", "2024-12-30", freq="D")
    x5 = pd.Series(15.0, index=t)  # poche X5 restée en liquidités
    rapide = pd.Series(np.linspace(1.0, 1.1, len(t)), index=t)
    out = A.combine_curves(x5, rapide, "2024-09-02", "2024-12-30")
    assert out["temoin_seul_30_eur"]["capital_final_eur"] == pytest.approx(30 * 1.1, rel=1e-6)
    assert out["combine_30_eur"]["capital_final_eur"] == pytest.approx(15 + 15 * 1.1, rel=1e-6)
    assert not out["apport_marginal_favorable"] and out["correlation_hebdomadaire"] is None


# -- version 1.2 (réexamen de GPT Work sur 075f578) ----------------------------------------------------------------------
def test_v1_2_a_present_nan_makes_the_comparison_undetermined():
    start, end = T0, T0 + 9 * A.DAY_MS + 23 * F.HOUR_MS
    hours = pd.to_datetime(np.arange(start, end + F.HOUR_MS, F.HOUR_MS), unit="ms")
    days = np.arange(start // A.DAY_MS, end // A.DAY_MS + 1)
    r = np.full(len(days), 0.01)
    r[[2, 6]] = np.nan  # présents dans l'index, mais non finis
    out = A.combine(pd.Series(15.0, index=hours), pd.Series(r, index=days), start, end)
    assert out["couverture_r2_manquante"]["jours"] == 0 and out["couverture_r2_manquante"]["nan_presents"] == 2
    assert out["comparaison"].startswith("indéterminée") and out["apport_marginal_favorable"] is None
    full = A.combine(pd.Series(15.0, index=hours), pd.Series(0.01, index=days), start, end)
    assert full["comparaison"] == "déterminée" and full["apport_marginal_favorable"] is False


def test_v1_2_the_fine_grid_sees_the_intraweek_drawdown_of_the_review():
    t = pd.to_datetime(["2024-09-02 00:00", "2024-09-04 00:00", "2024-09-08 12:00", "2024-09-09 00:00", "2024-09-16 00:00"])
    witness = pd.Series([1.0, 0.6, 1.0, 1.0, 1.0], index=t)  # 30 → 18 le mercredi → 30 avant le lundi
    x5 = pd.Series(15.0, index=pd.date_range("2024-09-02", "2024-09-16 23:00", freq="h"))
    out = A.combine_curves(x5, witness, "2024-09-02", "2024-09-16")
    assert out["marquage_du_lundi"]["temoin_seul_30_eur"]["drawdown_max"] == 0.0  # la grille des lundis ne voit rien
    assert out["risque"]["drawdown_toute_la_courbe"]["temoin_seul_30_eur"] == pytest.approx(0.40)
    assert out["temoin_seul_30_eur"]["drawdown_max"] == pytest.approx(0.40)
    assert out["risque"]["drawdown_toute_la_courbe"]["combine_30_eur"] == pytest.approx(0.20)  # 15 € plats + 15 € → 9 €
    assert out["risque"]["fin"] == "2024-09-16 23:59:59.999000" and out["comparaison"] == "déterminée"


def test_v1_2_an_intraday_drop_of_the_x5_sleeve_is_on_the_fine_grid_only():
    start, end = T0, T0 + 2 * A.DAY_MS + 23 * F.HOUR_MS
    hours = pd.to_datetime(np.arange(start, end + F.HOUR_MS, F.HOUR_MS), unit="ms")
    x5 = pd.Series(15.0, index=hours)
    x5.iloc[30] = 9.0  # 15 → 9 € à midi le deuxième jour, revenu à 15 € à la clôture
    days = np.arange(start // A.DAY_MS, end // A.DAY_MS + 1)
    out = A.combine(x5, pd.Series(0.0, index=days), start, end)
    assert out["combine_30_eur"]["drawdown_max"] == 0.0  # clôtures journalières
    assert out["risque"]["drawdown_toute_la_courbe"]["combine_30_eur"] == pytest.approx(0.20)
    assert out["apport_marginal_favorable"] is False and out["risque"]["points"] == len(hours)


def test_v1_2_a_nan_in_the_witness_curve_is_undetermined_and_the_1_1_replay_is_unchanged(monkeypatch):
    t = pd.date_range("2024-09-02", "2024-09-30", freq="D")
    rapide = pd.Series(np.linspace(1.0, 1.1, len(t)), index=t)
    x5 = pd.Series(15.0, index=t)
    bad = rapide.copy()
    bad.iloc[5] = np.nan
    out = A.combine_curves(x5, bad, "2024-09-02", "2024-09-30")
    assert out["valeurs_manquantes"] == 1 and out["apport_marginal_favorable"] is None
    monkeypatch.setattr(A, "VERSION", "1.1")
    old = A.combine_curves(x5, rapide, "2024-09-02", "2024-09-30")
    assert "risque" not in old and old["semaines_marquees"] == 5
    assert "risque" not in A.combine(pd.Series(15.0, index=pd.to_datetime(np.arange(T0, T0 + A.DAY_MS, F.HOUR_MS), unit="ms")),
                                     pd.Series(0.0, index=[T0 // A.DAY_MS]), T0, T0 + 23 * F.HOUR_MS)


# -- traces réutilisables (#219) -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("after", [1.05, 0.95])
def test_the_trace_journal_changes_nothing_and_the_curve_is_lossless(after):
    feats = _feats(after=after)
    eq, p = A.portfolio_curve(feats)
    journal = []
    eq2, p2 = A.portfolio_curve(feats, journal=journal)
    assert eq.equals(eq2) and p == p2
    assert sum(j["statut"] == "clôturé" for j in journal) == p["transactions"]
    assert sum(j["gain_eur"] for j in journal if j["gain_eur"] is not None) == pytest.approx(p["capital_final_eur"] - 30.0)
    pts = A._changes(eq)
    t = pd.to_datetime([a for a, _ in pts], unit="ms")
    back = pd.Series([b for _, b in pts], index=t).reindex(eq.index, method="ffill")
    assert np.array_equal(back.to_numpy(), eq.to_numpy()) and pts[0][0] < pts[-1][0] and len(pts) < len(eq)
