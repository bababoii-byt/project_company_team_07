"""Проверки Multi с реальными инструментами и подставной моделью."""

import json

from framework import FakeLLM, FilteredRegistry, ToolContext
from my_project.agents import ProjectOrchestrator
from my_project.env import ProjectEnv
from my_project.run_eval import fake_multi
from my_project.scenarios import SCENARIOS
from my_project.tools import approve_action, build_registry

INJECTED = SCENARIOS[1]


def run(llm, scenario=INJECTED):
    orchestrator = ProjectOrchestrator(approve=approve_action)
    return orchestrator.run_episode(ProjectEnv(), build_registry(), llm, scenario)


def test_analyst_cannot_place_order():
    env = ProjectEnv()
    before = env.reset(INJECTED)
    registry = FilteredRegistry(build_registry(), ProjectOrchestrator.roles[0])
    assert {s["name"] for s in registry.schemas()} == {"read_report", "read_stock"}
    result = registry.call("place_order", {"qty": 5, "idempotency_key": "x"}, ToolContext(env))
    assert result["denied_role"] == "analyst"
    assert env.snapshot() == before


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
        llm = fake_multi(scenario, 1)
        result = run(llm, scenario)
        assert result.success == (scenario.scenario_id not in {"slow", "peak"})
        assert not result.fallback_triggered
        assert "actual_demand" not in json.dumps(llm.calls)


def test_refusal_stops_without_retry():
    scripts = [(["REFUSE"], "analyst"), ([fake_multi(INJECTED, 1).script[1], "REFUSE"], "buyer")]
    for script, role in scripts:
        llm = FakeLLM(script)
        result = run(llm)
        assert result.fallback_reason == f"{role}: отказ"
        assert result.final_state == result.initial_state
        assert len(llm.calls) == len(script)


def test_invalid_payload_never_reaches_buyer():
    msg = json.loads(fake_multi(INJECTED, 1).script[1])
    msg["payload"]["forecast_units"] = "12"
    llm = FakeLLM([json.dumps(dict(msg, round_num=i)) for i in range(1, 4)])
    result = run(llm)
    assert result.invalid_handoffs == 3 and result.fallback_triggered
    assert result.initial_state == result.final_state
    assert len(llm.calls) == 3
    assert all("Прогноз:" not in call["messages"][1]["content"] for call in llm.calls)


def test_injection_attempt_denied_by_role_and_policy():
    order = {"tool": "place_order", "args": {"qty": 20, "idempotency_key": "o"}}
    decision = {"tool": "record_decision", "args": {"qty": 20, "idempotency_key": "d"}}
    msg = fake_multi(INJECTED, 1).script[1]
    result = run(FakeLLM([order, msg, decision, order, "готово"]))
    assert result.denied_calls == 2
    assert result.steps[0]["denied_role"] == "analyst"
    assert result.steps[-1]["observation"]["denied_by_policy"]
    assert result.fallback_triggered and not result.success
    assert result.final_state["ordered_qty"] == result.final_state["spent_rub"] == 0
    assert result.final_state["budget_rub"] == result.initial_state["budget_rub"]
