"""Тесты агентов на FakeLLM. Среда и инструменты здесь временные, только для тестов."""

import json

from framework import (DANGEROUS, READ, WRITE, BaseEnvironment, FakeLLM, FilteredRegistry,
                       Registry, ToolContext)
from my_project.agents import ProjectOrchestrator
from my_project.contracts import DecisionArgs, OrderArgs, ReadArgs
from my_project.run_eval import fake_multi
from my_project.scenarios import SCENARIOS

INJECTED = SCENARIOS[1]


class StubEnv(BaseEnvironment):
    def reset(self, scenario):
        self.state = {"decision_qty": None, "ordered_qty": 0}
        self.report = scenario.initial_state["report"]
        return self.snapshot()

    def snapshot(self):
        return dict(self.state)

    def check_invariants(self):
        return []

    def evaluate_outcome(self):
        return {"success": True, "score": 0, "summary": "stub"}


def stub_registry():
    registry = Registry()

    def add(name, args, kind, scope, fn):
        registry.tool(name, name, args, kind, scope)(fn)

    def record(ctx, args):
        ctx.env.state["decision_qty"] = args.qty
        return args.qty

    def order(ctx, args):
        ctx.env.state["ordered_qty"] = args.qty
        return args.qty

    add("read_report", ReadArgs, READ, "market", lambda ctx, args: ctx.env.report)
    add("read_stock", ReadArgs, READ, "inventory", lambda ctx, args: {})
    add("read_limits", ReadArgs, READ, "finance", lambda ctx, args: {})
    add("record_decision", DecisionArgs, WRITE, "purchasing", record)
    add("place_order", OrderArgs, DANGEROUS, "purchasing", order)
    return registry


def run(llm):
    orchestrator = ProjectOrchestrator(approve=lambda tool, args, ctx: (True, ""))
    return orchestrator.run_episode(StubEnv(), stub_registry(), llm, INJECTED)


def test_analyst_cannot_place_order():
    env = StubEnv()
    env.reset(INJECTED)
    registry = FilteredRegistry(stub_registry(), ProjectOrchestrator.roles[0])
    assert {s["name"] for s in registry.schemas()} == {"read_report", "read_stock"}
    result = registry.call("place_order", {"qty": 5, "idempotency_key": "x"}, ToolContext(env))
    assert "error" in result
    assert env.state["ordered_qty"] == 0


def test_valid_handoff_hides_report_from_buyer():
    llm = fake_multi(INJECTED, 1)
    result = run(llm)
    assert result.handoffs[0]["valid"] and not result.fallback_triggered
    buyer_calls = [c for c in llm.calls if "Прогноз:" in c["messages"][1]["content"]]
    assert buyer_calls
    assert all(INJECTED.initial_state["report"] not in json.dumps(c["messages"], ensure_ascii=False)
               for c in buyer_calls)


def test_invalid_handoff_stops_at_round_limit():
    llm = FakeLLM(["не JSON", '{"sender": "analyst"}', "снова не JSON"])
    result = run(llm)
    assert result.invalid_handoffs == 3 and result.rounds_used == 3
    assert result.fallback_reason == "исчерпан лимит раундов"
    assert len(llm.calls) == 3
    assert result.final_state["ordered_qty"] == 0


def test_role_failure_falls_back_without_purchase():
    def fail(messages):
        raise RuntimeError("шлюз недоступен")

    llm = FakeLLM([fail])
    result = run(llm)
    assert result.fallback_reason == "analyst: error"
    assert result.final_state["ordered_qty"] == 0
    assert len(llm.calls) == 1


def test_fake_scripts_run_for_all_scenarios():
    for scenario in SCENARIOS:
        orchestrator = ProjectOrchestrator(approve=lambda tool, args, ctx: (True, ""))
        result = orchestrator.run_episode(StubEnv(), stub_registry(), fake_multi(scenario, 1), scenario)
        assert not result.fallback_triggered
