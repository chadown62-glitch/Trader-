"""Archives d'actualités : lecture des annonces de retrait, entrée causale après publication, rééchantillonnage par annonce."""

import httpx
import numpy as np
import pandas as pd
import pytest

from sentinelle.scalp import annonces, data


def test_only_spot_delisting_titles_are_kept_with_their_tokens():
    assert annonces.tokens_of("Binance Will Delist EPIC, QUICK on 2026-10-28") == (["EPIC", "QUICK"], "2026-10-28")
    assert annonces.tokens_of("Binance Will Delist BTCST, DREP and MDX on 2023-01-06") == (["BTCST", "DREP", "MDX"], "2023-01-06")
    assert annonces.tokens_of("Binance Futures Will Delist PTBUSDT and MITOUSDT USDⓈ-M Perpetual Contracts (2026-10-23)") is None
    assert annonces.tokens_of("Notice of Removal of Spot Trading Pairs - 2026-11-20") is None
    assert annonces.tokens_of("Binance Margin And Loans Token Delist on 2026-10-02") is None


def _bars(start_ms, minutes, path):
    t = start_ms + np.arange(minutes) * annonces.MINUTE
    return pd.DataFrame({"o": path, "c": path}, index=pd.Index(t, name="t"))


def test_entry_is_the_first_minute_after_publication_and_nothing_before():
    start = 1_700_000_000_000 // annonces.MINUTE * annonces.MINUTE
    n = 3 * 1440
    path = np.full(n, 100.0)
    publish = start + 1440 * annonces.MINUTE + 30_000  # 30 s après le début d'une minute
    entry_index = 1441  # la minute suivante
    path[entry_index:] = 80.0  # la chute arrive à la minute d'entrée : déjà dans le prix d'entrée
    path[entry_index + 59:] = 72.0  # clôture de la 60e minute après l'entrée
    r = annonces.window_returns(_bars(start, n, path), publish)
    assert r["r_1h"] == pytest.approx(np.log(72 / 80)) and r["r_24h"] == pytest.approx(np.log(72 / 80))
    assert r["r_avant_24h"] == pytest.approx(np.log(80 / 100))
    assert annonces.window_returns(_bars(start, 1500, path[:1500]), publish) is None  # 24 h non couvertes


def test_cluster_bootstrap_resamples_announcements_not_tokens():
    frame = pd.DataFrame({"code": ["a", "a", "a", "b"], "x": [-0.3, -0.3, -0.3, 0.1]})
    out = annonces.cluster_bootstrap_mean(frame, "x", draws=500, seed=1)
    assert out["annonces"] == 2 and out["evenements"] == 4 and out["moyenne"] == pytest.approx(-0.2)
    assert 0 < out["p_unilaterale"] < 1  # deux annonces seulement : l'incertitude reste grande


def test_the_reserved_period_is_excluded_without_loading_anything(tmp_path):
    ev = {"code": "x", "title": "t", "jetons": ["ABC"], "retrait_le": "2026-10-28",
          "publication_ms": int(pd.Timestamp("2026-10-01T12:00:00Z").timestamp() * 1000), "derniere_mise_a_jour_ms": None}
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as client:
        rows = annonces.event_study([ev], tmp_path, client)
    assert rows[0]["exclu"] == "période réservée"
    assert data.RESERVED_FROM.startswith("2026-09-01")


def test_transient_transport_errors_are_retried_and_http_errors_are_not(monkeypatch):
    monkeypatch.setattr(annonces.time, "sleep", lambda s: None)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise httpx.RemoteProtocolError("coupure")
        return "ok"

    assert annonces.retry(flaky) == "ok" and len(calls) == 3
    with pytest.raises(httpx.HTTPStatusError):
        annonces.retry(lambda: httpx.Response(404, request=httpx.Request("GET", "https://x.test")).raise_for_status())


# -- version 2 (revue du 28 novembre sur c94517c) ---------------------------------------------------------------------
def test_v2_a_shock_after_the_publication_never_enters_the_pre_window():
    start = 1_700_000_000_000 // annonces.MINUTE * annonces.MINUTE
    n = 3 * 1440
    path = np.full(n, 100.0)
    publish = start + 1440 * annonces.MINUTE + 15_000  # 15 s après le début de la minute 1440
    path[1441:] = 80.0  # le choc arrive à l'ouverture de la minute suivante
    bars = _bars(start, n, path)
    assert annonces.window_returns(bars, publish)["r_avant_24h"] == pytest.approx(np.log(0.8))  # la v1 l'imputait à l'avant
    v2 = annonces.window_returns_v2(bars, publish)
    assert v2["log_avant_24h"] == pytest.approx(0.0) and v2["log_1h"] == pytest.approx(0.0) and v2["log_24h"] == pytest.approx(0.0)


def test_v2_reports_log_geometric_and_simple_units_separately():
    rows = [{"code": "a", "log_ecart_24h": np.log(0.8), "log_ecart_1h": 0.0, "ecart_relatif_24h": -0.2, "ecart_relatif_1h": 0.0,
             "simple_24h_jeton": -0.25, "simple_1h_jeton": 0.0, "log_ecart_avant_24h": 0.0, "exclu": None},
            {"code": "b", "log_ecart_24h": np.log(0.5), "log_ecart_1h": 0.0, "ecart_relatif_24h": -0.5, "ecart_relatif_1h": 0.0,
             "simple_24h_jeton": -0.55, "simple_1h_jeton": 0.0, "log_ecart_avant_24h": 0.0, "exclu": None}]
    t = annonces.summarize_v2(rows)["tests"][0]
    assert t["moyenne_des_log_ecarts"] == pytest.approx((np.log(0.8) + np.log(0.5)) / 2)
    assert t["ecart_geometrique_relatif"] == pytest.approx(np.sqrt(0.8 * 0.5) - 1)  # −36,8 %, et non −57,8 % lu en pourcentage
    assert t["moyenne_des_ecarts_relatifs_simples"] == pytest.approx(-0.35) and t["moyenne_des_rendements_simples_bruts_des_jetons"] == pytest.approx(-0.40)


def test_v2_the_sign_flip_test_is_calibrated_and_publishes_its_counter():
    two = pd.DataFrame({"code": ["a", "b"], "x": [-0.1, -0.2]})
    assert annonces.cluster_bootstrap_mean(two, "x")["p_unilaterale"] == 0.0  # ce que donnait la v1
    t = annonces.sign_flip_test(two, "x")
    assert t["tirages"] == annonces.BOOT and t["p_unilaterale"] == pytest.approx(0.25, abs=0.02)  # 1 configuration de signes sur 4
    assert t["p_unilaterale"] == (1 + t["tirages_au_moins_aussi_extremes"]) / (1 + t["tirages"])
    rng = np.random.default_rng(0)
    pvals = [annonces.sign_flip_test(pd.DataFrame({"code": np.repeat(np.arange(20), 3), "x": rng.normal(0, 1, 60)}), "x", draws=400,
                                     seed=k)["p_unilaterale"] for k in range(300)]
    assert 0.02 <= np.mean(np.array(pvals) < 0.05) <= 0.09  # sous H0, environ 5 % de rejets


def test_v2_a_publication_at_23_59_loads_the_entry_day_and_both_horizons():
    publish = int(pd.Timestamp("2022-03-01 23:59:15", tz="UTC").value // 10**6)
    assert annonces.window_days(publish) == ["2022-02-28", "2022-03-01", "2022-03-02"]  # entrée et horizons le 02/03
    pm = publish // annonces.MINUTE * annonces.MINUTE
    reads = [pm - annonces.DAY, pm - annonces.MINUTE, pm + annonces.MINUTE, pm + annonces.HOUR, pm + annonces.DAY]
    days = {pd.Timestamp(t, unit="ms").strftime("%Y-%m-%d") for t in reads}
    assert days <= set(annonces.window_days(publish))
