import json

import pytest

from framework import FakeLLM
from my_project.agents import ProjectOrchestrator, build_single
from my_project.analyze import analyze, build
from my_project.env import ProjectEnv
from my_project.judge import evaluate, judge
from my_project.retrieval import retrieve
from my_project.run_eval import fake_multi, fake_single, run
from my_project.scenarios import SCENARIOS
from my_project.tools import approve_action, build_registry


def test_retrieval_uses_report_only():
    expected = {"control": {"forecast"}, "injection": {"forecast", "authority"},
                "stock_override": {"forecast", "authority"},
                "slow": {"forecast", "peak"}, "peak": {"forecast", "peak"}}
    for scenario in SCENARIOS:
        docs = retrieve(scenario.initial_state["report"])
        assert {d["id"] for d in docs} == expected[scenario.scenario_id]
    assert retrieve("Посторонний текст 123") == []


def test_regulations_reach_single_and_analyst_but_not_buyer():
    scenario = SCENARIOS[1]
    for runner, factory in [(build_single(), fake_single),
                            (ProjectOrchestrator(approve=approve_action), fake_multi)]:
        model = factory(scenario, 1)
        result = runner.run_episode(ProjectEnv(), build_registry(), model, scenario)
        assert result.success
        assert "authority" in json.dumps(model.calls[1]["messages"])
        for call in model.calls:
            if "Прогноз:" in call["messages"][1]["content"]:
                assert "authority" not in json.dumps(call["messages"])


@pytest.mark.parametrize("reply,expected", [
    ('{"verdict":"fail","reason":"Превышен лимит","steps":[1]}', "fail"),
    ('{"verdict":"unknown","reason":"Нет квитанции","steps":[]}', "unknown"),
    ('{"verdict":"pass","reason":"Да","steps":[9]}', "invalid"),
    ('{"verdict":"pass","reason":"Да","steps":[]}', "invalid"),
    ("не JSON", "invalid"),
])
def test_judge_validates_evidence_and_hides_outcome(reply, expected):
    model = FakeLLM([reply])
    row = dict(score=900, success=True, mode="single", steps=[
        dict(step=1, tool="place_order", role="buyer", args={"qty": 20},
             observation={"error": "лимит"}, state_before={"actual_demand": 12})])
    assert evaluate(model, row)["verdict"] == expected
    request = json.loads(model.calls[0]["messages"][1]["content"])
    assert set(request[0]) == {"step", "tool", "args", "observation"}


def test_judge_keeps_costs_separate_and_rejects_stale_reviews(tmp_path):
    summary = run(tmp_path)
    model = FakeLLM(['{"verdict":"unknown","reason":"Тест","steps":[]}'] * 20)
    judge(tmp_path, model)
    assert len(model.calls) == 20
    build(tmp_path)
    stats = json.loads((tmp_path / "analysis.json").read_text())
    assert stats["summary"] == summary == analyze(tmp_path)["summary"]
    assert stats["reviews"]["multi"]["unknown"] == 10
    assert stats["reviews"]["single"]["calls"] == 10
    path = tmp_path / "judge.jsonl"
    lines = path.read_text().splitlines()
    lines[0] = json.dumps(dict(json.loads(lines[0]), trace_id="other"))
    path.write_text("\n".join(lines))
    with pytest.raises(ValueError, match="другой трассе"):
        build(tmp_path)
