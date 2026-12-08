"""Entraînement de l'IA et simulations accélérées (tâches de fond)."""

from __future__ import annotations

import copy
import time
from typing import Any

from ..ai.evaluation import compare_portfolios, portfolio_metrics
from ..ai.trainer import build_dataset, train_walk_forward
from ..backtest.engine import run_backtest
from ..config import timeframe_ms
from ..execution.base import OrderError
from ..market.sources import SyntheticSource
from ..market.history import last_continuous
from ..storage.db import dumps, loads
from .common import UserError
from .learning import KNOWLEDGE_DAYS


class TrainingMixin:
    """Méthodes de l'application (entraînement de l'IA et simulations accélérées (tâches de fond))."""

    # ======================================================================
    # Entraînement et backtests
    # ======================================================================
    def start_training(self, days: int | None = None, auto: bool = False) -> dict:
        tf = self.settings["ai"]["timeframe"]
        days = int(days or self.settings["market"]["history_days"])
        days = max(180, min(days, 3000))
        settings = copy.deepcopy(self.settings)

        def job(progress):
            return self._train(progress, settings, tf, days, auto)

        try:
            return self.jobs.submit("train", f"Entraînement de l'IA ({tf}, {days} jours)", job)
        except RuntimeError as exc:
            raise UserError(str(exc)) from None

    def _histories(self, settings: dict, tf: str, days: int, progress, extended_ok: bool = True, *, coverage: dict | None = None) -> tuple[dict, Any]:
        quote = settings["general"]["quote"]
        wl = [s for s in settings["general"]["watchlist"] if not self.hub.markets or s in self.hub.markets]
        if not wl:
            raise UserError("Aucune des cryptos suivies n'est disponible sur la source de données")
        btc_sym = f"BTC/{quote}"
        need = wl + ([btc_sym] if btc_sym not in wl else [])
        hist = {}
        if coverage is not None:
            coverage.update({s: {"excluded": "Paire absente de la source"} for s in settings["general"]["watchlist"] if s not in wl})
        for k, sym in enumerate(need):
            progress(0.25 * k / len(need), f"Téléchargement de l'historique {sym}")
            try:
                hist[sym] = self.history.update(sym, tf, days)
            except Exception as exc:
                if sym in wl:
                    raise UserError(f"Historique indisponible pour {sym} : {exc}") from None
                continue
            # Different quote currencies require their own dated conversion data.
            raw = hist[sym]
            hist[sym] = last_continuous(raw)
            if coverage is not None:
                step = timeframe_ms(tf)
                ts = raw["ts"].to_numpy()
                usable = hist[sym]
                gap_starts = (ts[1:] - ts[:-1] > step).nonzero()[0]
                coverage[sym] = {
                    "available": len(ts), "first_ms": int(ts[0]) if len(ts) else None,
                    "last_ms": int(ts[-1]) if len(ts) else None, "retained": len(usable),
                    "retained_from_ms": int(usable["ts"].iloc[0]) if len(usable) else None,
                    "gaps_ms": [[int(ts[i] + step), int(ts[i + 1])] for i in gap_starts],
                }
        btc = hist.get(btc_sym) if btc_sym not in wl else None
        return {s: hist[s] for s in wl if s in hist}, btc

    def _train(self, progress, settings: dict, tf: str, days: int, auto: bool) -> dict:
        experiment = self.log_experiment("train", {"settings": settings, "timeframe": tf, "days": days, "auto": auto})
        try:
            result = self._train_impl(progress, settings, tf, days, auto)
        except BaseException as exc:
            self.db.execute("UPDATE experiments SET result=? WHERE id=?", (dumps({"status": "failed", "error": type(exc).__name__}), experiment))
            raise
        self.db.execute("UPDATE experiments SET result=? WHERE id=?", (dumps({"status": "complete", "version": result["version"],
                        "verdict": result["verdict"], "paper_comparison": result["report"].get("paper_comparison")}), experiment))
        return result

    def _train_impl(self, progress, settings: dict, tf: str, days: int, auto: bool) -> dict:
        coverage = {}
        hist, btc = self._histories(settings, tf, days, progress, coverage=coverage)
        enabled = [n for n, on in settings["ai"]["strategies"].items() if on]
        fee, slip = self.training_fee(settings), settings["paper"]["slippage_bps"] / 10_000
        progress(0.28, "Calcul des caractéristiques et des situations d'apprentissage")
        sample_counts = {}
        cand, _ = build_dataset(hist, tf, enabled, fee, slip, btc=btc, counts=sample_counts)

        def sub(x, msg):
            progress(0.3 + 0.45 * x, msg)

        timeline = sorted({int(t) for frame in hist.values() for t in frame.ts})
        external_start = timeline[int(.85 * len(timeline))] if timeline else 0
        external_end = timeline[-1] + timeframe_ms(tf) if timeline else 0
        development = cand[(cand.decision_ts < external_start) & (cand.exit_ts < external_start)]
        res = train_walk_forward(development, tf, min_edge=settings["ai"]["min_edge_r"], progress=sub,
                                 rules_fallback=settings["ai"].get("rules_fallback", True),
                                 recipe=settings["ai"]["recipe"], half_life_days=settings["ai"]["half_life_days"])
        try:
            if days >= KNOWLEDGE_DAYS:  # les fiches par crypto profitent de l'historique complet déjà chargé
                self.start_knowledge(settings=settings, histories=(hist, btc))
            else:  # entraînement sur une période courte : les fiches gardent leur historique complet
                self.refresh_knowledge_if_stale()
        except Exception as exc:
            self.db.log("warning", "ia", f"Fiches par crypto non mises à jour : {str(exc)[:150]}")
        report = dict(res.report)
        period = report.get("period", {})
        overlaps, unknown_periods = self._prior_windows(tf, period)
        report["training_costs"] = {"fee_rate": fee, "slippage": slip,
                                    "fx_included": fee != float(settings["paper"]["fee_rate"])}
        report["data_coverage"] = {
            "requested_days": days, "source": self.source.name, "timeframe": tf,
            "assets": coverage, "samples_by_asset": sample_counts, "candidates": len(cand),
            "development_candidates": len(development), "external_start_ms": external_start or None,
            "internal_holdout_overlaps": overlaps, "prior_periods_unknown": unknown_periods,
        }
        report.update(verdict=res.verdict, reasons=res.reasons, days=days, auto=auto, trained_at=time.time())
        if res.eval_model is not None and external_start:
            progress(0.8, "Simulation appariée sur la période finale réservée")
            markets = {s: self.hub.markets[s] for s in hist if s in self.hub.markets}
            cond = self.backtest_conditions()
            existing = self.db.scalar("SELECT version FROM models WHERE timeframe=? AND status='champion'", (tf,))
            incumbent = self.models.champion(tf)
            reference = existing or "all_signals"
            version = res.final_model.version
            start = self.models.reserve_evaluation(version, tf, external_start, external_end, reference)
            evidence = {"verdict": "TESTS INCOMPLETS", "reason": "Fenêtre finale déjà évaluée"}
            if start is not None:
                evidence = {"verdict": "TESTS INCOMPLETS", "reason": "Version de référence indisponible ou postérieure"}
                if (not existing or (incumbent and incumbent.version == existing and incumbent.trained_until is not None
                                     and incumbent.trained_until < start)):
                    options = dict(start_ts=start, btc=btc, markets=markets, research_trace=True,
                                   initial=cond["initial"], account_currency=cond["currency"],
                                   extra_cost=cond["extra_cost"], historical_fx=self._historical_fx)
                    # Exploration uses the same risk budget as the filtered policies.
                    compare_cfg = copy.deepcopy(settings)
                    compare_cfg["ai"]["exploration_risk_factor"] = 1.0
                    try:
                        bt = run_backtest(hist, tf, compare_cfg, res.eval_model, **options)
                        base = run_backtest(hist, tf, compare_cfg, incumbent, exploration=not existing, **options)
                        measured, baseline = portfolio_metrics(bt), portfolio_metrics(base)
                        evidence = compare_portfolios(measured, baseline)
                        evidence.update(candidate=version, reference=reference, start_ms=start, end_ms=external_end,
                                        candidate_metrics=measured, reference_metrics=baseline)
                        fields = ("metrics","equity_metrics","equity","buy_hold_pct","final_equity","initial","fees_paid","start","end","halted")
                        report["backtest_model"] = {k: bt[k] for k in fields}
                        report["backtest_baseline"] = {k: base[k] for k in fields}
                    except OrderError as exc:
                        evidence = {"verdict": "TESTS INCOMPLETS", "reason": exc.message}
                self.models.record_evaluation(version, evidence)
            report["paper_comparison"] = evidence
            res.final_model.metrics["paper_verdict"] = evidence["verdict"]
        version = None
        if res.final_model is not None:
            row = self.models.register(res, report)
            version = row["version"]
        self.db.set_meta("last_train_ts", str(time.time()))
        last = {k: report.get(k) for k in ("verdict", "reasons", "summary", "n_resolved", "trained_at",
                                            "data_coverage", "split_counts", "period", "signal_filter")}
        self.db.set_meta("last_train_report", dumps({**last, "version": version}))
        level = "info" if res.ok else "warning"
        self.db.log(level, "ia", f"Entraînement terminé : modèle {res.verdict}" + (f" ({version})" if version else ""), {"reasons": res.reasons})
        self.bus.publish("training_done", {"verdict": res.verdict, "version": version, "reasons": res.reasons})
        return {"verdict": res.verdict, "ok": res.ok, "reasons": res.reasons, "version": version, "summary": report.get("summary"),
                "report": report}

    def _prior_windows(self, timeframe, period):
        """Comparer le holdout aux fenêtres archivées, y compris les évaluations terminales."""
        if "holdout_start" not in period:
            return [], []
        start, end = period["holdout_start"], period["end"]
        overlaps, unknown = set(), []
        for row in self.db.query("SELECT version,params FROM models WHERE timeframe=?", (timeframe,)):
            old = (loads(row["params"], {}) or {}).get("period") or {}
            if old.get("start") is None or old.get("end") is None:
                unknown.append(row["version"])
            elif old["start"] < end and start < old["end"]:
                overlaps.add(row["version"])
        external = self.db.query("SELECT version FROM evaluation_windows WHERE timeframe=? "
                                 "AND start_ms < ? AND end_ms > ?", (timeframe, end, start))
        overlaps.update(row["version"] for row in external)
        return sorted(overlaps), sorted(unknown)

    def _maybe_retrain(self) -> None:
        ai = self.settings["ai"]
        if not ai["learning"] or "ia_entrainement" not in self.agents or self.jobs.running("train"):
            return
        last = float(self.db.get_meta("last_train_ts", "0") or 0)
        if time.time() - last < ai["retrain_hours"] * 3600:
            return
        new_samples = self.db.scalar("SELECT COUNT(*) FROM candidates WHERE source = 'live' AND resolved_at > ?", (last,), 0)
        if last and new_samples < ai["min_new_samples"]:
            return
        self.db.log("info", "ia", "Ré-entraînement automatique avec les données les plus récentes")
        try:
            self.start_training(auto=True)
        except UserError:
            pass

    def training_fee(self, settings: dict) -> float:
        """Frais par ordre utilisés pour apprendre (``cost_r`` et résultats appris).

        Par défaut, les seuls frais de la plateforme. Avec ``ai.full_cost_training``, le change du portefeuille
        principal s'y ajoute quand il est tenu dans une autre monnaie que celle des paires : c'est le coût que l'agent
        applique à ses décisions (``TradingAgent.cost_rate``)."""
        fee = float(settings["paper"]["fee_rate"])
        main = self.main_account() if self.portfolio_mode() == "main" else None
        if settings["ai"].get("full_cost_training") and main and main["quote"] != settings["general"]["quote"]:
            fee += settings["portfolio"]["fx_cost_bps"] / 10_000
        return fee

    def backtest_conditions(self, capital: float | None = None) -> dict:
        """Capital en monnaie du compte, avec change historique au moment de chaque ordre."""
        quote = self.settings["general"]["quote"]
        if self.portfolio_mode() != "main":
            return {"initial": float(capital or self.settings["paper"]["initial_balance"]), "extra_cost": 0.0, "currency": quote,
                    "capital": float(capital or self.settings["paper"]["initial_balance"]), "fx": None}
        cfg = self.settings["portfolio"]
        synthetic = self.settings["market"]["source"] == "synthetic" and isinstance(self.source, SyntheticSource)
        main = self.main_account()
        amount = float(capital or (main["initial_balance"] if main else cfg["initial"]))
        if not (10 <= amount <= 10_000_000):
            raise UserError("Capital simulé entre 10 et 10 000 000")
        return {"initial": amount, "extra_cost": cfg["fx_cost_bps"] / 10_000, "currency": cfg["currency"],
                "capital": amount, "fx": ({"source": "carnet synthétique daté" if synthetic else "carnets archivés",
                                     "mode": "historical"} if quote != cfg["currency"] else None)}

    def start_backtest(self, days: int, use_model: bool, capital: float | None = None) -> dict:
        tf = self.settings["ai"]["timeframe"]
        settings = copy.deepcopy(self.settings)
        days = max(30, min(int(days), 3000))
        try:
            cond = self.backtest_conditions(capital)
        except OrderError as exc:
            raise UserError(exc.message) from None

        quote = settings["general"]["quote"]
        synthetic = settings["market"]["source"] == "synthetic" and isinstance(self.source, SyntheticSource)
        if cond["currency"] != quote and not synthetic and self.fx.historical_inventory(quote)["count"] == 0:
            raise UserError(f"Simulation de {days} jours indisponible : aucun carnet historique "
                            f"{cond['currency']}/{quote} archivé. Il faut des carnets datés sur la période demandée.")

        def job(progress):
            warm = 210 if tf != "4h" else 230
            hist, btc = self._histories(settings, tf, days + warm, progress)
            model = self.models.champion(tf) if use_model else None
            if use_model and model is None:
                raise UserError("Aucun modèle validé : lancez la simulation « tous les signaux »")
            start = int((time.time() - days * 86400) * 1000)
            markets = {s: self.hub.markets[s] for s in hist if s in self.hub.markets}
            res = run_backtest(hist, tf, settings, model, start_ts=start, btc=btc, markets=markets, exploration=not use_model,
                               progress=lambda x, m: progress(0.3 + 0.7 * x, m),
                               initial=cond["initial"], extra_cost=cond["extra_cost"], account_currency=cond["currency"],
                               historical_fx=self._historical_fx)
            res["conditions"] = {**cond, "quote": settings["general"]["quote"]}
            res["use_model"] = use_model
            res["model"] = model.version if model else None
            res["days"] = days
            return res

        try:
            return self.jobs.submit("backtest", f"Simulation sur {days} jours", job)
        except RuntimeError as exc:
            raise UserError(str(exc)) from None
