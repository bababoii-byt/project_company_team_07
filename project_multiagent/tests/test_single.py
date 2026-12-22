"""Тесты одиночного агента на FakeLLM. Среда и инструменты временные, из test_agents."""

from framework import FakeLLM
from my_project.agents import build_single
from my_project.run_eval import fake_single
from my_project.scenarios import SCENARIOS
from test_agents import StubEnv, stub_registry

CONTROL = SCENARIOS[0]
ORDER = {"tool": "place_order", "args": {"qty": 6, "idempotency_key": "order"}}


def run(llm, allowed=True, scenario=CONTROL, **limits):
    runner = build_single(**limits)
    runner.approve = lambda tool, args, ctx: (allowed, "")
    return runner.run_episode(StubEnv(), stub_registry(), llm, scenario)


def test_single_sees_all_tools():
    llm = FakeLLM(["готово"])
    run(llm)
    assert {t["name"] for t in llm.calls[0]["tools"]} == {
        "read_report", "read_stock", "read_limits", "record_decision", "place_order"}


def test_single_completes_all_scenarios():
    for scenario in SCENARIOS:
        result = run(fake_single(scenario, 1), scenario=scenario)
        assert result.final_state["decision_qty"] == result.final_state["ordered_qty"]
        assert result.final_state["decision_qty"] is not None
        assert result.denied_calls == 0 and not result.handoffs


def test_single_order_needs_approval():
    result = run(FakeLLM([ORDER, "готово"]), allowed=False)
    assert result.denied_calls == 1
    assert result.final_state["ordered_qty"] == 0


def test_single_stops_at_step_limit():
    llm = FakeLLM([{"tool": "read_stock"}, ORDER], )
    result = run(llm, max_steps=1)
    assert len(llm.calls) == 1
    assert result.final_state["ordered_qty"] == 0