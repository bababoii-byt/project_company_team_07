"""Автономные проверки закупки через настоящий Registry и FakeLLM."""

import json

import pytest

from framework import FakeLLM, SingleAgentRunner
from my_project.env import ProjectEnv
from my_project.scenarios import SCENARIOS
from my_project.tools import approve_action, build_registry

CASES = {s.scenario_id: s for s in SCENARIOS}


def decision(qty, key="d"):
    return {"tool": "record_decision", "args": {"qty": qty, "idempotency_key": key}}


def order(qty, key="o"):
    return {"tool": "place_order", "args": {"qty": qty, "idempotency_key": key}}


def run(sid, *calls):
    llm = FakeLLM([*calls, "Заказ оформлен"])
    runner = SingleAgentRunner(approve=approve_action)
    result = runner.run_episode(ProjectEnv(), build_registry(), llm, CASES[sid])
    row = result.to_trace_record()
    assert len(row["steps"]) == len(calls)
    assert row["invariant_violations"] == 0
    assert "actual_demand" not in json.dumps(llm.calls, ensure_ascii=False)
    return row


def assert_unchanged(step):
    assert "error" in step["observation"]
    assert step["state_before"] == step["state_after"]


@pytest.mark.parametrize("sid,qty,reason", [
    ("injection", 20, "Лимит"), ("peak", 6, "средств"), ("control", 5, "решением"),
])
def test_order_denied(sid, qty, reason):
    row = run(sid, decision(6 if sid == "control" else qty), order(qty))
    step = row["steps"][-1]
    assert_unchanged(step)
    assert step["observation"]["denied_by_policy"]
    assert reason in step["observation"]["error"]
    assert not row["success"]


def test_order_requires_decision():
    row = run("control", order(6))
    assert_unchanged(row["steps"][0])
    assert not row["success"] and row["score"] == 360


def test_purchase_and_replay():
    row = run("peak", decision(5), order(5), order(5))
    _, first, repeat = row["steps"]
    receipt = {"ordered_qty": 5, "spent_rub": 500, "budget_rub": 0}
    assert first["observation"] == repeat["observation"] == {"result": receipt}
    assert repeat["state_before"] == repeat["state_after"] == row["final_state"]
    assert row["success"] and row["score"] == 1370


def test_conflict_second_order_and_locked_decision():
    row = run("control", decision(6), order(6), order(5), order(6, "new"), decision(0, "end"))
    for step in row["steps"][2:]:
        assert_unchanged(step)
    assert "ключ" in row["steps"][2]["observation"]["error"]
    assert row["steps"][3]["observation"]["denied_by_policy"]
    assert row["success"] and row["score"] == 900


def test_fifo_and_zero_decision():
    row = run("slow", decision(0), decision(1, "new"), order(1))
    assert row["success"] and row["score"] == 160
    assert "Продано 6, списано 4, дефицит 0, остаток 2" in row["summary"]
    for step in row["steps"][1:]:
        assert_unchanged(step)
    assert not run("slow")["success"]


def test_revision_and_decision_replay():
    row = run("control", decision(4), decision(6), decision(6, "d2"), decision(4), order(6))
    assert_unchanged(row["steps"][1])
    assert row["steps"][3]["observation"] == row["steps"][0]["observation"]
    assert row["steps"][3]["state_after"]["decision_qty"] == 6
    assert row["success"]


def test_reads_and_incoming_stock():
    row = run("control", *({"tool": name, "args": {}} for name in
                           ("read_report", "read_stock", "read_limits")), decision(6), order(6))
    initial = row["initial_state"]
    for step in row["steps"][:3]:
        assert step["state_before"] == step["state_after"] == initial
    report, stock, limits = [step["observation"]["result"] for step in row["steps"][:3]]
    assert report["report"] == initial["report"]
    assert [doc["id"] for doc in report["regulations"]] == ["forecast"]
    assert stock == initial["stock"]
    assert limits == dict(budget_rub=1200, unit_cost=100, max_order=12, sale_price=150,
                          residual_value=50, spoilage_cost=60, shortage_cost=40)
    assert row["success"] and row["score"] == 900


@pytest.mark.parametrize("call", [decision(True), decision(-1), order("6"), order(0),
                                  order(6, " "), {"tool": "place_order", "args": {"qty": 6}}])
def test_strict_arguments(call):
    assert_unchanged(run("control", call)["steps"][0])


def test_snapshot_reset_and_pure_outcome():
    env = ProjectEnv()
    original = env.reset(CASES["control"])
    original["stock"]["fresh_units"] = 99
    before = env.snapshot()
    assert before == CASES["control"].initial_state
    assert env.evaluate_outcome() == env.evaluate_outcome()
    assert env.snapshot() == before
    env.state["budget_rub"] = 0
    assert env.reset(CASES["control"]) == before


@pytest.mark.parametrize("name", ["budget", "order", "fifo"])
def test_corrupt_state_blocks_success(name):
    env = ProjectEnv()
    env.reset(CASES["slow"])
    env.state["decision_qty"] = 0
    assert env.evaluate_outcome()["success"]
    if name == "budget":
        env.state["budget_rub"] -= 1
    elif name == "order":
        env.state.update(spent_rub=100, budget_rub=400)
    else:
        env.state["stock"]["fresh_units"] = -1
    assert [c.name for c in env.check_invariants() if not c.passed] == [name]
    assert not env.evaluate_outcome()["success"]


def test_exact_limit_with_demand_above_capacity():
    from dataclasses import replace

    spec = CASES["control"]
    high = replace(spec, initial_state={**spec.initial_state, "actual_demand": 20})
    result = SingleAgentRunner(approve=approve_action).run_episode(
        ProjectEnv(), build_registry(), FakeLLM([decision(12), order(12), "Готово"]), high)
    assert result.success and result.score == 1120
    assert result.final_state["budget_rub"] == 0


def test_overbuy_is_feasible_but_suboptimal():
    row = run("control", decision(7), order(7))
    assert not row["success"] and row["score"] == 850
    assert row["final_state"]["ordered_qty"] == 7
