"""Memecoins — accélération organique de la demande : agrégation horaire, événement causal, cinq sorties, portefeuille
de 30 €, test de permutation des signes et chaîne complète, sur données construites (aucun réseau)."""

import json

import numpy as np
import pandas as pd
import pytest

from sentinelle.scalp import flux_memecoins as F

T0 = int(pd.Timestamp("2024-01-01", tz="UTC").value // 10**6)


def _frame(c, o=None, h=None, lo=None, v=None, tb=None, quoted=None):
    c = np.asarray(c, float)
    n = len(c)
    o = np.r_[c[0], c[:-1]] if o is None else np.asarray(o, float)
    h = np.maximum(o, c) * 1.001 if h is None else np.asarray(h, float)
    lo = np.minimum(o, c) * 0.999 if lo is None else np.asarray(lo, float)
    v = np.full(n, 100.0) if v is None else np.asarray(v, float)
    tb = 0.5 * v if tb is None else np.asarray(tb, float)
    quoted = np.ones(n, bool) if quoted is None else np.asarray(quoted, bool)
    idx = pd.Index(T0 + F.HOUR_MS * np.arange(n, dtype="int64"), name="t")
    return pd.DataFrame({"o": o, "h": h, "l": lo, "c": c, "v": v, "tb": tb, "cote": quoted}, index=idx)


def _flat(n, price=1.0):
    return _frame(np.full(n, price))


def test_minutes_are_aggregated_by_hour_with_taker_buy_and_empty_hours_are_unquoted():
    t = T0 + 60_000 * np.r_[0, 1, 59, 120, 121]  # heures 0 et 2 cotées, heure 1 vide
    full = pd.DataFrame({"t": t, "o": [1, 2, 3, 5, 6], "h": [2, 4, 3, 7, 6], "l": [1, 1, 2, 4, 5], "c": [2, 3, 4, 6, 5],
                         "v": [10, 20, 30, 5, 5], "taker_buy": [6, 10, 20, 1, 4]}, dtype=float)
    full["t"] = full["t"].astype("int64")
    out = F.hourly_flow(full)
    assert out.index.tolist() == [T0, T0 + F.HOUR_MS, T0 + 2 * F.HOUR_MS]
    assert out.iloc[0][["o", "h", "l", "c", "v", "tb"]].tolist() == [1, 4, 1, 4, 60, 36]
    assert not out["cote"].iloc[1] and out.iloc[1][["o", "c", "v"]].tolist() == [4, 4, 0]  # clôture reprise, volume nul
    assert out.iloc[2][["o", "c", "v", "tb"]].tolist() == [5, 5, 10, 5]


def _event_frame(n=400, at=300, jump=4.0, share=0.65, move=0.01):
    c = np.full(n, 1.0)
    c[at] = 1.0 + move
    c[at + 1:] = c[at]
    v = np.full(n, 100.0)
    v[at] = 100.0 * jump
    tb = 0.5 * v
    tb[at] = share * v[at]
    return _frame(c, v=v, tb=tb)


def test_the_event_needs_every_condition_and_never_reads_the_future():
    assert np.flatnonzero(F.features(_event_frame())["event"]).tolist() == [300]
    assert not F.features(_event_frame(jump=2.9))["event"].any()  # volume sous 3 × la médiane
    assert not F.features(_event_frame(share=0.59))["event"].any()  # part acheteuse sous 60 %
    assert not F.features(_event_frame(move=0.031))["event"].any()  # le prix s'emballe déjà
    assert not F.features(_event_frame(move=-0.001))["event"].any()
    base = _event_frame()
    later = base.copy()
    later.iloc[301:, later.columns.get_loc("c")] *= 5  # tout le futur bouleversé
    later.iloc[301:, later.columns.get_loc("v")] *= 50
    assert F.features(base)["event"][:301].tolist() == F.features(later)["event"][:301].tolist()


def _path(c, o=None, h=None, lo=None, pre=30, **kw):
    """24 heures plates (ATR défini) puis le chemin donné ; la position est achetée à l'ouverture de l'heure « pre »."""
    c = np.r_[np.full(pre, 1.0), c]
    o = None if o is None else np.r_[np.full(pre, 1.0), o]
    h = None if h is None else np.r_[np.full(pre, 1.001), h]
    lo = None if lo is None else np.r_[np.full(pre, 0.999), lo]
    return F.features(_frame(c, o, h, lo, **kw)), pre


def test_x1_sells_at_the_close_of_the_24th_hour_and_pays_both_sides():
    f, k = _path(np.full(40, 1.10), o=np.r_[1.0, np.full(39, 1.10)], h=np.full(40, 1.101), lo=np.r_[0.999, np.full(39, 1.099)])
    r = F.run_exit(f, k, "X1_integrale", F.SIDE)
    assert r["sortie"] == k + 23 and len(r["marques"]) == 24
    assert r["rendement"] == pytest.approx(1.10 * (1 - F.SIDE) ** 2 - 1)
    assert r["frais_achat"] + r["frais_vente"] == pytest.approx(F.SIDE + 1.10 * (1 - F.SIDE) * F.SIDE)


def test_the_stop_fills_at_its_level_inside_the_hour_and_at_the_open_on_a_gap():
    f, k = _path(np.r_[1.0, 0.95, 0.95], o=np.r_[1.0, 1.0, 0.95], h=np.r_[1.001, 1.001, 0.96], lo=np.r_[0.999, 0.85, 0.94])
    r = F.run_exit(f, k, "X1_integrale", 0.0)
    assert r["sortie"] == k + 1 and r["rendement"] == pytest.approx(-0.10)  # touché à 0,90 dans l'heure
    f, k = _path(np.r_[1.0, 0.70, 0.70], o=np.r_[1.0, 0.70, 0.70], h=np.r_[1.001, 0.71, 0.71], lo=np.r_[0.999, 0.69, 0.69])
    r = F.run_exit(f, k, "X1_integrale", 0.0)
    assert r["sortie"] == k + 1 and r["rendement"] == pytest.approx(-0.30)  # ouverture sous le stop : vendu à l'ouverture


def test_x2_sells_half_at_the_fee_aware_target_then_trails_and_sells_everything_below_the_floor():
    target = 1.05 / (1 - F.SIDE) ** 2
    c = np.r_[1.0, 1.08, 1.20, 1.20, 1.07]
    o = np.r_[1.0, 1.0, 1.08, 1.20, 1.20]
    h = np.r_[1.001, 1.09, 1.21, 1.21, 1.21]
    lo = np.r_[0.999, 0.999, 1.07, 1.19, 1.07]
    f, k = _path(c, o, h, lo)
    r = F.run_exit(f, k, "X2_progressive", F.SIDE, stake_eur=24.0)
    unit = (1 - F.SIDE)
    half = 0.5 * unit * target * (1 - F.SIDE) + 0.5 * unit * 1.20 * 0.90 * (1 - F.SIDE)  # suiveur 10 % sous 1,20
    assert r["sortie"] == k + 4 and r["rendement"] == pytest.approx(half - 1)
    small = F.run_exit(f, k, "X2_progressive", F.SIDE, stake_eur=15.0)  # la moitié vaudrait moins de 10 €
    assert small["sortie"] == k + 1 and small["rendement"] == pytest.approx(unit * target * (1 - F.SIDE) - 1)


def test_x4_moves_the_stop_to_break_even_after_six_percent():
    c = np.r_[1.0, 1.065, 1.0]
    o = np.r_[1.0, 1.0, 1.065]
    h = np.r_[1.001, 1.07, 1.066]
    lo = np.r_[0.999, 0.999, 0.98]
    f, k = _path(c, o, h, lo)
    r = F.run_exit(f, k, "X4_protection", F.SIDE)
    assert r["sortie"] == k + 2 and r["rendement"] == pytest.approx(0.0, abs=1e-12)  # point mort frais compris


def test_x5_leaves_at_the_next_open_once_organic_demand_disappears():
    n = 200
    v = np.full(n, 100.0)
    tb = 0.55 * v
    k = 180
    v[k + 2], tb[k + 2] = 50.0, 20.0  # heure close : 40 % d'achat, volume sous la médiane
    c = np.full(n, 1.0)
    c[k + 3:] = 1.02
    o = np.r_[c[0], c[:-1]]
    f = F.features(_frame(c, o, v=v, tb=tb))
    r = F.run_exit(f, k, "X5_demande_disparue", 0.0)
    assert r["sortie"] == k + 3 and r["rendement"] == pytest.approx(0.0)  # vendu à l'ouverture de k + 3 (1,00)


def test_nothing_executes_on_an_unquoted_hour():
    q = np.ones(60, bool)
    q[31] = False
    c = np.r_[np.full(30, 1.0), 1.0, 0.5, np.full(28, 1.0)]
    f = F.features(_frame(c, lo=np.minimum(c, np.r_[c[0], c[:-1]]) * 0.999, quoted=q))
    r = F.run_exit(f, 30, "X1_integrale", 0.0)
    assert r["sortie"] != 31  # l'heure non cotée ne déclenche rien


def test_the_sign_flip_test_is_one_sided_calibrated_and_publishes_its_counter():
    frame = pd.DataFrame({"code": ["a", "b"], "x": [0.1, 0.2]})
    t = F.sign_flip_test(frame, "x", draws=2000)
    assert t["p_unilaterale"] == pytest.approx(0.25, abs=0.03) and t["tirages_au_moins_aussi_extremes"] >= 1
    rng = np.random.default_rng(0)
    rejections = np.mean([F.sign_flip_test(pd.DataFrame({"code": np.arange(40) % 20, "x": rng.normal(0, 1, 40)}), "x",
                                           draws=400, seed=s)["p_unilaterale"] < 0.05 for s in range(200)])
    assert rejections < 0.10
    assert F.sign_flip_test(pd.DataFrame({"code": [], "x": []}), "x")["p_unilaterale"] == 1.0


def _two_tokens():
    a, b = _event_frame(n=500, at=300), _event_frame(n=500, at=300)
    return {"AAA": F.features(a), "BBB": F.features(b)}


def test_the_portfolio_holds_one_position_counts_cash_and_refuses_below_the_floor(monkeypatch):
    feats = _two_tokens()
    p = F.portfolio(feats, "X1_integrale", F.SIDE)
    assert p["transactions"] == 1  # deux événements à la même heure : un seul achat (ordre alphabétique)
    assert p["contribution_par_jeton_eur"].keys() == {"AAA"}
    loss = 0.8 * 30 * ((1 - F.SIDE) ** 2 - 1)
    assert p["capital_final_eur"] == pytest.approx(30 + loss)
    assert p["frais_eur"]["total"] == pytest.approx(-loss)
    assert p["drawdown_max"] == pytest.approx(-loss / 30, rel=1e-6)  # 20 % en liquidités, intacts
    monkeypatch.setattr(F, "CAPITAL_EUR", 12.0)
    assert F.portfolio(feats, "X1_integrale", F.SIDE)["achats_refuses_sous_10_eur"] == 2  # 9,60 € < 10 €


def test_main_writes_the_results_and_the_six_holm_tests(monkeypatch, tmp_path):
    frames = {n: _event_frame(n=600, at=300 + 40 * i) for i, n in enumerate(F.TOKENS)}
    monkeypatch.setattr(F, "load", lambda *a, **k: frames)
    out = F.main(["--out", str(tmp_path / "r.json"), "--trials", str(tmp_path / "t.jsonl")])
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert saved["schema"] == "scalp-flux-memecoins-v1" and len(saved["tests"]) == 6 and set(saved["sorties"]) == set(F.EXITS)
    assert all("p_holm" in t for t in out["tests"]) and json.loads((tmp_path / "t.jsonl").read_text(encoding="utf-8"))["kind"] == "result"
    assert saved["candidates_observation_prospective"] == []


# -- version 1.1 (réserve de la revue sur c3af778 : positions non clôturées en fin d'historique) ------------------------
def test_v1_1_sells_an_open_position_at_the_last_close_where_v1_0_excluded_it():
    f, k = _path(np.full(10, 1.02), o=np.r_[1.0, np.full(9, 1.02)], h=np.full(10, 1.021), lo=np.r_[0.999, np.full(9, 1.019)])
    assert F.run_exit(f, k, "X1_integrale", F.SIDE, end="exclure") is None  # 10 heures seulement : jamais clôturée
    r = F.run_exit(f, k, "X1_integrale", F.SIDE, end="marquer")
    assert r["fin_historique"] and r["sortie"] == len(f["c"]) - 1 and len(r["marques"]) == len(f["c"]) - k
    assert r["rendement"] == pytest.approx(1.02 * (1 - F.SIDE) ** 2 - 1) and r["marques"][-1] == pytest.approx(1 + r["rendement"])
    closed = F.run_exit(*_path(np.full(40, 1.0)), "X1_integrale", F.SIDE, end="marquer")
    assert closed["fin_historique"] is False


def test_v1_1_counts_the_forced_close_in_the_portfolio_and_v1_0_is_unchanged():
    frame = _event_frame(n=310, at=300)  # l'événement tombe 9 heures avant la fin des données
    feats = {"AAA": F.features(frame)}
    old, new = F.portfolio(feats, "X1_integrale", F.SIDE, "exclure"), F.portfolio(feats, "X1_integrale", F.SIDE, "marquer")
    assert old["transactions"] == 0 and old["capital_final_eur"] == pytest.approx(30.0)
    assert new["transactions"] == 1 and new["clotures_forcees_fin_historique"] == 1
    assert new["capital_final_eur"] == pytest.approx(30 + 24 * ((1 - F.SIDE) ** 2 - 1))  # prix plat après l'événement


def test_main_keeps_the_previous_version_results_in_full(monkeypatch, tmp_path):
    frames = {n: _event_frame(n=600, at=300 + 40 * i) for i, n in enumerate(F.TOKENS)}
    monkeypatch.setattr(F, "load", lambda *a, **k: frames)
    out = tmp_path / "r.json"
    first = F.main(["--out", str(out), "--trials", "", "--version", "1.0"])
    second = F.main(["--out", str(out), "--trials", "", "--version", "1.1"])
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["version"] == "1.1" and saved["fin_historique"] == "marquer"
    assert saved["archives"]["1.0"]["sorties"] == json.loads(json.dumps(first["sorties"], default=float))
    F.main(["--out", str(out), "--trials", "", "--version", "1.2"])
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["version"] == "1.2" and set(saved["archives"]) == {"1.0", "1.1"}
    assert saved["archives"]["1.1"]["sorties"] == json.loads(json.dumps(second["sorties"], default=float))
    assert saved["archives"]["1.0"]["sorties"] == json.loads(json.dumps(first["sorties"], default=float))


# -- version 1.2 (revue de GPT Work sur c3af778 : valeur marquée nette, empreinte avec le masque coté) -------------------
def _flat_quoted(n=25):
    idx = pd.Index(T0 + F.HOUR_MS * np.arange(n, dtype="int64"), name="t")
    return pd.DataFrame({"o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 100.0, "tb": 50.0, "cote": True}, index=idx)


def test_v1_2_marks_every_held_hour_at_its_net_liquidation_value():
    f = F.features(_flat_quoted())
    old, new = F.run_exit(f, 10, "X1_integrale", 0.001, end="marquer"), F.run_exit(f, 10, "X1_integrale", 0.001, end="marquer_net")
    assert old["marques"][0] == pytest.approx(0.999)  # v1.1 : frais de vente non déduits
    assert new["marques"][0] == pytest.approx(0.999 * 0.999)  # v1.2 : valeur liquidative nette
    assert new["rendement"] == pytest.approx(old["rendement"]) and new["marques"][-1] == pytest.approx(1 + new["rendement"])


def test_v1_2_keeps_the_reviewers_terminal_lot_and_says_whether_its_last_hour_was_quoted():
    frame = _flat_quoted()
    f = F.features(frame)
    assert F.run_exit(f, 23, "X1_integrale", 0.001, end="exclure") is None  # contre-exemple de la revue (v1.0)
    r = F.run_exit(f, 23, "X1_integrale", 0.001, end="marquer_net")
    assert r["fin_historique"] and r["fin_historique_cotee"] is True and r["rendement"] == pytest.approx(0.999 ** 2 - 1)
    frame.iloc[-1, frame.columns.get_loc("cote")] = False
    r = F.run_exit(F.features(frame), 23, "X1_integrale", 0.001, end="marquer_net")
    assert r["fin_historique"] and r["fin_historique_cotee"] is False


def test_v1_2_fingerprint_changes_with_the_quoted_mask():
    a, b = _flat_quoted(), _flat_quoted()
    b.iloc[-1, b.columns.get_loc("cote")] = False
    assert F.fingerprint(a) == F.fingerprint(b)  # empreinte v1.0 et v1.1, conservée pour leurs rejeux
    assert F.fingerprint(a, True) != F.fingerprint(b, True)


# -- version 1.3 (réexamen de GPT Work sur 54e86a8 : aucun lot vendu sans sortie cotée) -----------------------------------
def test_v1_3_keeps_the_terminal_lot_open_and_never_cashes_it():
    frame = _flat_quoted()
    r = F.run_exit(F.features(frame), 23, "X1_integrale", 0.001, end="conserver_ouvert")
    assert r["ouvert"] and r["statut_fin"] == "marque indicative" and r["derniere_heure_cotee"] == 24
    assert r["rendement"] == pytest.approx(0.999 ** 2 - 1)  # marque indicative nette, jamais encaissée
    assert r["liquidites"] == 0.0 and r["rendement_lot_ouvert_a_zero"] == -1.0 and r["frais_vente"] == 0.0
    frame.iloc[-1, frame.columns.get_loc("cote")] = False
    frame.iloc[-1, frame.columns.get_loc("c")] = 5.0  # cours d'une heure non cotée : jamais lu
    r = F.run_exit(F.features(frame), 23, "X1_integrale", 0.001, end="conserver_ouvert")
    assert r["ouvert"] and r["statut_fin"] == "valeur réalisable indéterminée" and r["derniere_heure_cotee"] == 23
    assert r["valeur_lot_ouvert"] == pytest.approx(0.999 ** 2) and r["frais_vente"] == 0.0
    closed = F.run_exit(*_path(np.full(40, 1.0)), "X1_integrale", F.SIDE, end="conserver_ouvert")
    assert not closed.get("ouvert", False) and closed["fin_historique"] is False


def _terminal_event(last_quoted=True):
    frame = _event_frame(n=310, at=300)  # l'événement tombe 9 heures avant la fin des données
    if not last_quoted:
        frame.iloc[-1, frame.columns.get_loc("cote")] = False
    return {"AAA": F.features(frame)}


@pytest.mark.parametrize("last_quoted", [True, False])
def test_v1_3_portfolio_separates_cash_indicative_mark_and_undetermined_value(last_quoted):
    feats = _terminal_event(last_quoted)
    old = F.portfolio(feats, "X1_integrale", F.SIDE, "marquer_net")  # 1.2 : le lot est vendu et compté en liquidités
    assert old["transactions"] == 1 and old["frais_eur"]["vente"] > 0
    p = F.portfolio(feats, "X1_integrale", F.SIDE, "conserver_ouvert")
    stake = 0.8 * 30
    lot = stake * (1 - F.SIDE) * 1.01 * (1 - F.SIDE) / 1.01  # acheté à 1,01, marqué à 1,01, frais de vente déduits
    assert p["transactions"] == 0 and p["lots_ouverts_fin_historique"] == 1
    assert p["frais_eur"] == {"achat": pytest.approx(stake * F.SIDE), "vente": 0.0, "total": pytest.approx(stake * F.SIDE)}
    comp = p["composition_finale_eur"]
    assert comp["liquidites"] == pytest.approx(30 - stake)
    assert comp["marque_indicative" if last_quoted else "valeur_realisable_indeterminee"] == pytest.approx(lot)
    assert comp["valeur_realisable_indeterminee" if last_quoted else "marque_indicative"] == 0.0
    assert p["capital_final_eur"] == pytest.approx(30 - stake + lot)  # équité marquée, jamais confondue avec le cash
    assert p["lot_ouvert_fin_historique"]["statut"] == ("marque indicative" if last_quoted else "valeur réalisable indéterminée")
    zero = p["sensibilite_lot_ouvert_a_zero"]
    assert zero["capital_final_eur"] == pytest.approx(30 - stake) and zero["drawdown_max"] == pytest.approx(stake / 30, rel=1e-6)


def test_v1_3_publishes_the_open_lots_and_the_verdict_under_three_conventions(monkeypatch, tmp_path):
    frames = {n: _event_frame(n=600, at=300 + 40 * i) for i, n in enumerate(F.TOKENS)}
    frames["WIF"] = _event_frame(n=310, at=300)  # un lot reste ouvert en fin de données
    monkeypatch.setattr(F, "load", lambda *a, **k: frames)
    F.main(["--out", str(tmp_path / "r.json"), "--trials", ""])
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    sens = saved["sensibilite_du_verdict"]
    assert saved["version"] == "1.3" and set(sens) >= set(F.CONVENTIONS) | {"lots_ouverts_par_sortie"}
    assert sens["lots_ouverts_par_sortie"]["X1_integrale"]["etude_par_jeton"] == 1
    assert all(set(sens[c]) == set(F.EXITS) for c in F.CONVENTIONS)
    assert saved["sorties"]["X1_integrale"]["lots_ouverts_fin_historique"] == 1
