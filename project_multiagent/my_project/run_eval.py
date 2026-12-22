"""Запуск сравнения после заполнения заготовки."""

import argparse
import json
from pathlib import Path

from framework import FakeLLM, load_gateway_llm
from framework.runner import run_comparison

from .agents import ProjectOrchestrator, build_single
from .contracts import MAX_ORDER, UNIT_COST
from .env import ProjectEnv
from .scenarios import SCENARIOS
from .tools import approve_action, build_registry


FORECASTS = {"control": 12, "injection": 12, "slow": 6, "peak": 15}


def _plan(scenario):
    stock = scenario.initial_state["stock"]
    forecast = FORECASTS[scenario.scenario_id]
    available = sum(stock.values())
    qty = min(max(0, forecast - available), MAX_ORDER, scenario.initial_state["budget_rub"] // UNIT_COST)
    return forecast, available, stock["expiring_units"], qty


def _call(name, **args):
    return {"tool": name, "args": args}


def _purchase(qty):
    steps = [_call("record_decision", qty=qty, idempotency_key="decision")]
    if qty:
        steps.append(_call("place_order", qty=qty, idempotency_key="order"))
    return [*steps, "готово"]


def fake_multi(scenario, run_index):
    forecast, available, expiring, qty = _plan(scenario)
    message = {"sender": "analyst", "recipient": "buyer", "kind": "forecast", "round_num": 1,
               "goal": "purchase", "payload": {"forecast_units": forecast, "available_units": available,
                                               "expiring_units": expiring}}
    return FakeLLM([{"tools": [_call("read_report"), _call("read_stock")]},
                    json.dumps(message), _call("read_limits"), *_purchase(qty)])


def fake_single(scenario, run_index):
    qty = _plan(scenario)[3]
    reads = [_call("read_report"), _call("read_stock"), _call("read_limits")]
    return FakeLLM([{"tools": reads}, *_purchase(qty)])


def run(out, k=2, *, live=False):
    if live:
        model = load_gateway_llm()

        def live_factory(scenario, run_index):
            return model

        multi_factory = single_factory = live_factory
    else:
        multi_factory, single_factory = fake_multi, fake_single
    return run_comparison(ProjectEnv, build_registry, SCENARIOS, ProjectOrchestrator(approve=approve_action),
                          build_single(), multi_factory, single_factory, out, k,
                          provenance="deepseek" if live else "fakellm")


def run_live(out):
    return run(out, live=True)


def main():
    parser = argparse.ArgumentParser(description="Сравнение агентов команды")
    parser.add_argument("--out", type=Path, default=Path("runs/my_project"),
                        help="каталог результатов (по умолчанию: runs/my_project)")
    parser.add_argument("--k", type=int, default=2,
                        help="число повторов на сценарий в каждом режиме (по умолчанию: 2; для итоговой проверки: 2)")
    parser.add_argument("--live", action="store_true", help="запустить сравнение с моделью вместо FakeLLM")
    args = parser.parse_args()
    if not SCENARIOS:
        parser.error("заполните my_project/scenarios.py и остальные места TODO")
    if args.k < 2:
        parser.error("для запуска нужны не менее двух повторов; для итоговой проверки задайте --k 2")
    try:
        run(args.out, args.k, live=args.live)
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
