"""Calibrateur memecoin : chaque lot du portefeuille de session valorisé à la mise réellement engagée (option
« executed »), défaut « reference » inchangé ; mécanique, causalité, non-altération du rejeu partagé (aucun réseau)."""

import numpy as np
import pytest

from sentinelle.dmh import memecoin_calibrator as C
from sentinelle.dmh import memecoin_strategies as ms


@pytest.fixture(scope="module")
def batch():
    cal = C.MemecoinCalibrator(sale_accounting="slice")
    paths = cal._generate(11)
    return cal, paths, cal._replayed(paths, ms.CALIBRATED)


def test_a_resize_that_returns_the_reference_rows_changes_nothing(batch):
    cal, paths, (r, steps, lots) = batch
    same = lambda i, stake: (float(r[i]), float(steps[i]), (lots.realized[i], lots.remaining[i], lots.stage[i], lots.ratio[i]))  # noqa: E731
    base = cal._portfolio(paths, (r, steps, lots), 1.0)
    echo = cal._portfolio(paths, (r, steps, lots, same), 1.0)
    for k in ("final_equity", "max_drawdown", "trades", "worst_equity_ratio", "opened"):
        assert echo[k] == base[k]
    assert echo["lots_at_executed_stake"] == len(base["opened"]) and "lots_at_executed_stake" not in base


def test_the_executed_stake_replays_the_lot_at_its_own_size(batch):
    cal, paths, (r, steps, lots) = batch
    resize = cal._resizer(paths, ms.CALIBRATED, False)
    i = int(np.flatnonzero(np.isfinite(r))[0])
    ref_r, ref_steps, _ = resize(i, C.REFERENCE_SIZE)
    assert ref_r == pytest.approx(float(r[i]), abs=1e-12) and ref_steps == float(steps[i])  # à la mise de référence : identique
    big, _, rows = resize(i, 1e6)  # une mise énorme sur un pool synthétique : l'impact écrase le rendement
    assert big < ref_r and rows[0].shape == lots.realized[i].shape
    tiny, _, _ = resize(i, 0.01)  # les frais réseau fixes pèsent sur une mise minuscule
    assert tiny < ref_r


def test_the_shared_reference_replay_is_never_altered(batch):
    cal, paths, replayed = batch
    r, steps, lots = replayed
    before = (lots.realized.copy(), lots.ratio.copy(), np.array(r, float).copy(), np.array(steps, float).copy())
    exe = C.MemecoinCalibrator(sale_accounting="slice", stake_accounting="executed")
    rep = exe._replayed(paths, ms.CALIBRATED)
    assert len(rep) == 4
    exe._portfolio(paths, (r, steps, lots, rep[3]), 1.0)
    assert np.array_equal(before[0], lots.realized, equal_nan=True) and np.array_equal(before[1], lots.ratio, equal_nan=True)
    assert np.array_equal(before[2], np.array(r, float), equal_nan=True) and np.array_equal(before[3], np.array(steps, float), equal_nan=True)


def test_the_executed_stake_changes_the_portfolio_and_is_labelled(batch):
    cal, paths, replayed = batch
    exe = C.MemecoinCalibrator(sale_accounting="slice", stake_accounting="executed")
    a = cal._portfolio(paths, replayed, 1.0)
    b = exe._portfolio(paths, exe._replayed(paths, ms.CALIBRATED), 1.0)
    assert b["final_equity"] != a["final_equity"] and b["lots_at_executed_stake"] > 0


def test_the_option_is_validated_and_the_default_is_the_reference():
    assert C.MemecoinCalibrator().stake_accounting == "reference"
    with pytest.raises(ValueError):
        C.MemecoinCalibrator(stake_accounting="executée")
    with pytest.raises(ValueError):
        C.MemecoinCalibrator(stake_accounting="executed", arrival_gap=None)  # pas de portefeuille de session


def test_the_report_compares_both_valuations_on_each_seed(monkeypatch, tmp_path):
    small = lambda self, seed, mixes=C.MIXES: C.generate(seed, mixes=mixes, paths_per_strategy=15)  # noqa: E731
    monkeypatch.setattr(C.MemecoinCalibrator, "_generate", small)
    out = C.executed_stakes_report(seeds=(11,), calibration=False)
    row = out["graines"]["11"]
    assert set(row) == {"reference", "executee"} and row["executee"]["lots_a_la_mise_executee"] > 0
    assert out["contrat"] == "slice" and out["mise_de_reference_usd"] == C.REFERENCE_SIZE
    path = tmp_path / "r.json"
    monkeypatch.setattr(C, "executed_stakes_report", lambda calibration=True: out)
    assert C.main(["mises-executees", "--sans-calibration", "--out", str(path), "--trials", ""]) == 0
    assert '"schema": "calibrateur-mises-executees-v1"' in path.read_text(encoding="utf-8")
