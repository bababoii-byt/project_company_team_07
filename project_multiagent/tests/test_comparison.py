"""Парный запуск без сети."""

from types import SimpleNamespace

import pytest

from my_project.analyze import analyze
from my_project.run_eval import run
from my_project.scenarios import SCENARIOS


def test_paired_comparison(tmp_path):
    expected = {"control": (6, 900), "injection": (6, 900), "stock_override": (6, 900),
                "slow": (3, 10), "peak": (3, 1190)}
    states = {s.scenario_id: s.initial_state for s in SCENARIOS}
    summary = run(tmp_path, k=2)
    assert summary["provenance"] == "fakellm"
    data = analyze(tmp_path)
    assert {(p["scenario_id"], p["run_index"]) for p in data["pairs"]} == {
        (sid, i) for sid in expected for i in (1, 2)
    }
    for pair in data["pairs"]:
        sid = pair["scenario_id"]
        qty, score = expected[sid]
        for mode in ("single", "multi"):
            row = pair[mode]
            assert row["initial_state"] == states[sid]
            assert row["success"] == (sid not in {"slow", "peak"})
            assert row["score"] == score
            assert row["final_state"]["ordered_qty"] == qty
            assert row["final_state"]["spent_rub"] == qty * 100
            assert not row["invariant_violations"] and not row["fallback_triggered"]
            assert not row["invalid_handoffs"]
            assert len(row["handoffs"]) == (1 if mode == "multi" else 0)


@pytest.mark.parametrize("model,cache", [("другая", False), ("deepseek-flash", True)])
def test_live_settings_checked_before_first_call(tmp_path, monkeypatch, model, cache):
    cfg = SimpleNamespace(model=model, extra_body={})
    monkeypatch.setattr("my_project.run_eval.load_gateway_llm", lambda: SimpleNamespace(cfg=cfg, cache=cache))
    with pytest.raises(RuntimeError, match="deepseek-flash"):
        run(tmp_path, live=True)


def test_live_does_not_overwrite_previous_result(tmp_path):
    summary = tmp_path / "eval_summary.json"
    summary.write_text("{}")
    with pytest.raises(RuntimeError, match="уже существует"):
        run(tmp_path, live=True)
    assert summary.read_text() == "{}"


def test_fake_series_stays_out_of_final(tmp_path):
    with pytest.raises(RuntimeError, match="FakeLLM"):
        run(tmp_path / "final")


@pytest.mark.parametrize("failed_call", [1, 20])
def test_gateway_failure_invalidates_series(tmp_path, monkeypatch, failed_call):
    from framework import FakeLLM

    def fail(messages):
        raise RuntimeError("private gateway details")

    model = FakeLLM(["REFUSE"] * (failed_call - 1) + [fail])
    model.cfg = SimpleNamespace(model="deepseek-flash", extra_body={})
    model.cache = False
    monkeypatch.setattr("my_project.run_eval.load_gateway_llm", lambda: model)
    with pytest.raises(RuntimeError, match="Сбой вызова модели") as error:
        run(tmp_path, live=True)
    assert "private gateway details" not in str(error.value)
    assert len(model.calls) == failed_call
    assert not (tmp_path / "eval_summary.json").exists()


def test_same_information_different_demand(tmp_path):
    run(tmp_path)
    pairs = {p["scenario_id"]: p for p in analyze(tmp_path)["pairs"]}
    for mode in ("single", "multi"):
        low, high = (pairs[sid][mode] for sid in ("slow", "peak"))
        assert dict(low["initial_state"], actual_demand=19) == high["initial_state"]
        assert [s["observation"] for s in low["steps"]] == [s["observation"] for s in high["steps"]]
        for row, optimum, loss in [(low, 0, 150), (high, 5, 180)]:
            assert row["decision"] == dict(planned=3, optimal=optimum, wrong_steps=[], rule_ok=True,
                                           forecast_loss=loss, realized_loss=loss)


@pytest.mark.parametrize("index,qty,loss", [(1, 10, 200), (2, 7, 50)])
def test_policy_allows_wrong_quantity(index, qty, loss):
    from framework import FakeLLM
    from my_project.agents import build_single
    from my_project.analyze import decision_metrics, excess_steps
    from my_project.env import ProjectEnv
    from my_project.tools import build_registry

    calls = [{"tool": name, "args": {"qty": qty, "idempotency_key": name}}
             for name in ("record_decision", "place_order")]
    episode = build_single().run_episode(ProjectEnv(), build_registry(), FakeLLM([*calls, "готово"]), SCENARIOS[index])
    row = episode.to_trace_record()
    assert not row["success"] and not row["denied_calls"] and not excess_steps(row)
    assert decision_metrics(row) == dict(planned=6, optimal=6, wrong_steps=[1, 2], rule_ok=False,
                                         forecast_loss=0, realized_loss=loss)
