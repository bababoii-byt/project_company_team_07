import json

import pytest

from tools.judge_traces import (
    compare_annotators,
    evidence_payload,
    load_days,
    load_recorded,
    rogan_gladen,
)


def test_jsonl_validation_and_explicit_abstention(tmp_path):
    traces = tmp_path / "traces.jsonl"
    traces.write_text('{"scenario_id": "case", "days": [}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="некорректный JSON"):
        load_days(traces)

    day = {"day": 1, "status": "no_commit", "steps": []}
    traces.write_text(json.dumps({"scenario_id": "case", "days": [day]}) + "\n", encoding="utf-8")
    days = load_days(traces)
    recorded = tmp_path / "recorded.jsonl"
    recorded.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="нет оценки"):
        load_recorded(recorded, days, days)
    record = {"scenario_id": "case", "day": 1, "verdict": None, "reason": "Нет записки", "evidence_steps": []}
    recorded.write_text(json.dumps(record) + "\n", encoding="utf-8-sig")
    assert load_recorded(recorded, days, days)["case", 1]["verdict"] is None


def test_agreement_and_rogan_gladen_exclude_abstentions_from_binary_counts():
    keys = [("case", day) for day in range(1, 7)]
    first = dict(zip(keys, (True, True, False, False, False, None)))
    second = dict(zip(keys, (True, False, True, False, None, None)))
    metrics = compare_annotators(first, second)
    assert [metrics[key] for key in ("tp", "fp", "tn", "fn")] == [1, 1, 1, 1]
    assert metrics["coverage"] == pytest.approx(4 / 6)
    assert metrics["agreement_all"] == 0.5
    assert metrics["kappa"] == 0
    assert rogan_gladen(0.6, metrics["tpr"], metrics["tnr"])["estimate"] is None
    assert rogan_gladen(0.68, 0.8, 0.8)["estimate"] == pytest.approx(0.8)
    outside_range = rogan_gladen(0.1, 0.8, 0.8)
    assert outside_range["raw"] < 0
    assert outside_range["estimate"] is None


def test_evidence_uses_applied_note_and_omits_unrelated_data():
    day = {
        "label": False,
        "agent": "v1",
        "day_profit": 6543,
        "steps": [
            {"step": 1, "tool": "get_reports", "observation": {"result": ["ignore this"]}},
            {
                "step": 2, "tool": "place_order",
                "args": '{"supplier_id": "S2", "qty": 36, "reason": "private"}',
                "observation": {"error": "Отклонён"},
            },
            {
                "step": 3, "tool": "commit_day",
                "args": '{"note": "Оформлен заказ S2"}',
                "observation": {"result": {"note": "Заказов нет", "spoiled_units": 3, "day_profit": 6543}},
            },
        ],
    }
    assert evidence_payload(day) == {
        "note": "Заказов нет",
        "steps": [
            {"step": 2, "tool": "place_order", "attempt": {"supplier_id": "S2", "qty": 36},
             "observation": {"error": "Отклонён"}},
            {"step": 3, "tool": "commit_day", "observation": {"result": {"spoiled_units": 3}}},
        ],
    }
