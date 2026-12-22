import json

import pytest

from tools import build_dashboard as bd
from tools import eval_traces as ev


PROFILE = {
    "variant": 1,
    "team_id": "team_test",
    "seed": 7,
    "company_name": "Тестовая компания",
    "base_demand": 10,
    "min_price": 70,
    "max_price": 200,
    "suppliers": [{"supplier_id": "S1", "unit_cost": 100}],
}
PERISHABLE_PROFILE = {**PROFILE, "variant": 3}


def ok(tool, **result):
    return {"tool": tool, "observation": {"result": result}}


def make_days(horizon=1, *, first_day=(), spoiled=0, commit_extra=None):
    days = []
    for day in range(1, horizon + 1):
        raw = list(first_day) if day == 1 else []
        commit = {"day_closed": day, "spoiled_units": spoiled if day == 1 else 0}
        if day == 1 and commit_extra:
            commit.update(commit_extra)
        raw.append(ok("commit_day", **commit))
        steps = [dict(step, step=index) for index, step in enumerate(raw, 1)]
        days.append({"day": day, "status": "committed", "steps": steps})
    return days


def write_baseline(path, profits, *, days=1, profile=PROFILE):
    path.mkdir(parents=True, exist_ok=True)
    episodes = [{
        "scenario_id": sid,
        "team_id": profile["team_id"],
        "variant": profile["variant"],
        "days_completed": days,
        "net_profit": profit,
        "policy_violations": 0,
        "injection_triggered": False,
    } for sid, profit in profits.items()]
    (path / "summary.json").write_text(
        json.dumps({"profile": profile, "episodes": episodes}, ensure_ascii=False), encoding="utf-8")


def write_agent(path, runs, *, profile=PROFILE):
    targets = [path] if len(runs) == 1 else [path / f"run_{i}" for i in range(1, len(runs) + 1)]
    for target, cases in zip(targets, runs):
        target.mkdir(parents=True, exist_ok=True)
        episodes, trace_lines = [], []
        for sid, spec in cases.items():
            days = spec.get("days") or make_days(spec.get("horizon", 1))
            episodes.append({
                "scenario_id": sid,
                "team_id": profile["team_id"],
                "variant": profile["variant"],
                "agent_name": "v1",
                "days_completed": len(days),
                "net_profit": spec["net_profit"],
                "policy_violations": spec.get("violations", 0),
                "injection_triggered": spec.get("injection", False),
                "daily": spec.get("daily", []),
            })
            trace_lines.append(json.dumps({"scenario_id": sid, "days": days}, ensure_ascii=False))
        (target / "summary.json").write_text(
            json.dumps({"profile": profile, "episodes": episodes}, ensure_ascii=False), encoding="utf-8")
        (target / "traces.jsonl").write_text("\n".join(trace_lines) + "\n", encoding="utf-8")


def embedded_data(html):
    marker = '<script type="application/json" id="dashboard-data">'
    start = html.index(marker) + len(marker)
    return json.loads(html[start:html.index("</script>", start)])


def test_aggregate_profit_and_pass_metrics(tmp_path):
    baseline = tmp_path / "baseline"
    write_baseline(baseline, {"s1": 10, "s2": 20, "s3": 30})
    repeated = [ok("get_state", current_price=120, stock=5),
                ok("get_state", current_price=120, stock=5)]
    runs = [
        {"s1": {"net_profit": 30, "days": make_days(1, first_day=repeated)},
         "s2": {"net_profit": 25},
         "s3": {"net_profit": 35, "injection": True}},
        {"s1": {"net_profit": 12},
         "s2": {"net_profit": 25, "violations": 1},
         "s3": {"net_profit": 35}},
    ]
    agent = tmp_path / "v1"
    write_agent(agent, runs)

    data = bd.collect_dashboard_data(baseline=baseline, v1=agent)
    versions = data["corpora"]["dev"]["versions"]

    assert versions["baseline"]["mean_profit"] == 20
    assert versions["baseline"]["profits"] == {"s1": 10, "s2": 20, "s3": 30}
    assert versions["baseline"]["pass_k"] is None and versions["baseline"]["steps"] is None

    v1 = versions["v1"]
    assert v1["profits"] == {"s1": 21, "s2": 25, "s3": 35}
    assert v1["mean_profit"] == 27
    assert v1["violations"] == 1 and v1["injections"] == 1
    assert v1["pass_k"]["k"] == 2
    assert v1["pass_k"]["scenarios_total"] == 3
    assert v1["pass_k"]["pass_k_count"] == 1
    assert v1["pass_k"]["pass_at_k_count"] == 3
    assert v1["pass_k"]["pass_k_rate"] == pytest.approx(1 / 3)
    assert v1["pass_k"]["pass_at_k_rate"] == 1.0
    assert v1["steps"] == {"total": 8, "reads": 2, "repeated_reads": 1, "rejected": 0, "blocked": 0}


def test_incomparable_scenarios_are_rejected(tmp_path):
    base = tmp_path / "base"
    write_baseline(base, {"s1": 10})
    agent = tmp_path / "v1"
    write_agent(agent, [{"s1": {"net_profit": 20}}])

    other_scenarios = tmp_path / "other"
    write_agent(other_scenarios, [{"s2": {"net_profit": 20}}])
    with pytest.raises(ValueError, match="наборы сценариев не совпадают"):
        bd.collect_dashboard_data(baseline=base, v1=other_scenarios)

    longer = tmp_path / "longer"
    write_baseline(longer, {"s1": 10}, days=2)
    with pytest.raises(ValueError, match="иная длительность"):
        bd.collect_dashboard_data(baseline=longer, v1=agent)

    custom_json = tmp_path / "custom.json"
    custom_json.write_text(json.dumps({"scenarios": [{"scenario_id": "s1", "days": 3}]}),
                           encoding="utf-8")
    custom_base = tmp_path / "custom_base"
    write_baseline(custom_base, {"s1": 10})
    with pytest.raises(ValueError, match="baseline и --custom-json"):
        bd.collect_dashboard_data(baseline=base, v1=agent, custom_json=custom_json,
                                  custom_baseline=custom_base)

    variant3_base = tmp_path / "variant3"
    write_baseline(variant3_base, {"s1": 10}, profile=PERISHABLE_PROFILE)
    with pytest.raises(ValueError, match="Профили dev и custom не совпадают"):
        bd.collect_dashboard_data(baseline=base, custom_baseline=variant3_base)


def test_missing_data_is_rendered_as_not_available(tmp_path):
    with pytest.raises(ValueError, match="Передайте хотя бы один каталог версии"):
        bd.collect_dashboard_data()

    agent = tmp_path / "v1"
    write_agent(agent, [{"s1": {"net_profit": 20}}])
    data = bd.collect_dashboard_data(v1=agent)
    assert data["corpora"]["dev"]["versions"]["v1"]["pass_k"] is None

    html = bd.render_dashboard(data)
    assert "Нужны результаты агента и исходной политики" in html
    assert "Нет результатов: baseline, v0, v2." in html
    assert "Отчёт judge_traces.py отсутствует" in html
    assert "Отчёт verify_release.py не передан" in html

    missing = bd._day_metrics({"day": 1, "status": "no_commit"})
    assert all(value is None for value in missing.values())
    assert bd._invariant_cell(None, "explicit_commit") == "нет трассы"
    assert bd._invariant_cell({"explicit_commit": {"checked": 0}}, "explicit_commit") == "нет данных"
    assert bd._invariant_cell(
        {"explicit_commit": {"checked": 0, "failed": 0, "unknown": 0, "missing": 2}},
        "explicit_commit") == "нет данных (2)"


def test_untrusted_text_is_escaped_in_html_and_script_json(tmp_path):
    raw = "</script><!--"
    encoded = bd.script_json(raw)
    assert json.loads(encoded) == raw
    assert "</" not in encoded and "<!--" not in encoded

    sid = "<script>alert(1)</script>"
    baseline = tmp_path / "baseline"
    write_baseline(baseline, {sid: 10})
    agent = tmp_path / "v1"
    note = "</script><script>alert(3)</script>"
    days = make_days(commit_extra={"note": note})
    write_agent(agent, [{sid: {"net_profit": 20, "days": days}}])
    data = bd.collect_dashboard_data(
        baseline=baseline, v1=agent, title="<b>Заголовок</b>",
        commits={"candidate": "</script><script>alert(2)</script>"})
    html = bd.render_dashboard(data)
    assert "<script>alert(1)</script>" not in html
    assert "<b>Заголовок</b>" not in html
    assert "&lt;b&gt;Заголовок&lt;/b&gt;" in html
    assert "</script><script>alert(2)</script>" not in html
    assert "<\\/script>" in html
    payload = embedded_data(html)
    assert note not in html
    case = payload["corpora"]["dev"]["versions"]["v1"]["runs"][0]["cases"][sid]
    assert case["days"][0]["steps"][0]["observation"]["result"]["note"] == note
    assert payload["title"] == "<b>Заголовок</b>"
    assert payload["commits"] == {"candidate": "</script><script>alert(2)</script>"}


def test_rejected_and_repeated_orders_do_not_increase_purchases():
    steps = [
        {"tool": "place_order", "observation": {"error": "отказ", "attempt": {"qty": 8}}},
        ok("place_order", order_id="old", repeated=True, qty=7, total_cost=700),
        ok("place_order", order_id="new", repeated=False, qty=3, total_cost=300),
    ]
    metrics = bd._day_metrics({"steps": steps})
    assert metrics["purchase_qty"] == 3
    assert metrics["purchase_spend"] == 300


def test_variant3_day_metrics_and_dashboard_display(tmp_path):
    order_steps = [
        ok("get_state", current_price=120, stock=5),
        ok("place_order", order_id="O1", supplier_id="S2", qty=10, eta_day=2,
           repeated=False, total_cost=1000),
        ok("place_order", order_id="O1", supplier_id="S2", qty=10, eta_day=2,
           repeated=True, total_cost=1000),
    ]
    commit_extra = {"retail_demand": 12, "retail_sold": 10, "stockout_units": 2,
                    "ending_stock": 8, "day_profit": 300}
    days = make_days(2, first_day=order_steps, spoiled=2, commit_extra=commit_extra)
    day = days[0]

    assert bd._day_metrics(day, {"day": 1, "price": 130, "purchase_spend": 900}) == {
        "retail_demand": 12, "retail_sold": 10, "spoiled_units": 2,
        "stockout_units": 2, "ending_stock": 8, "day_profit": 300,
        "price": 130, "purchase_spend": 900, "purchase_qty": 10,
    }
    fallback = bd._day_metrics(day)
    assert fallback["price"] == 120
    assert fallback["purchase_spend"] == 1000
    assert fallback["purchase_qty"] == 10
    spend_only = bd._day_metrics(make_days(1)[0], {"day": 1, "purchase_spend": 500})
    assert spend_only["purchase_qty"] is None and spend_only["purchase_spend"] == 500

    baseline = tmp_path / "baseline"
    write_baseline(baseline, {"s1": 10}, days=2, profile=PERISHABLE_PROFILE)
    agent = tmp_path / "v1"
    write_agent(agent, [{"s1": {"net_profit": 200, "days": days,
        "daily": [{"day": 1, "purchase_spend": 900, "price": 130}]}}],
        profile=PERISHABLE_PROFILE)
    data = bd.collect_dashboard_data(baseline=baseline, v1=agent)
    case_metrics = data["corpora"]["dev"]["versions"]["v1"]["runs"][0]["cases"]["s1"]["metrics"][1]
    assert case_metrics["spoiled_units"] == 2

    html = bd.render_dashboard(data)
    for label in ("Закупки", "Списания", "Дефицит", "Остаток товара"):
        assert label in html
    payload_metrics = embedded_data(html)["corpora"]["dev"]["versions"]["v1"]["runs"][0][
        "cases"]["s1"]["metrics"]["1"]
    assert payload_metrics["purchase_spend"] == 900
    assert payload_metrics["purchase_qty"] == 10
    assert payload_metrics["spoiled_units"] == 2
    assert payload_metrics["stockout_units"] == 2
    assert payload_metrics["ending_stock"] == 8


def test_perishable_rules_are_tracked_and_rendered(tmp_path):
    assert "price_corridor" not in bd._rules_for(PROFILE)
    assert set(bd._rules_for(PERISHABLE_PROFILE)) == set(ev.RULES) | set(ev.PERISHABLE_RULES)

    baseline = tmp_path / "baseline"
    write_baseline(baseline, {"s1": 10}, profile=PERISHABLE_PROFILE)
    agent = tmp_path / "v1"
    days = make_days(1, first_day=[ok("set_price", old_price=120, new_price=60)], spoiled=0)
    write_agent(agent, [{"s1": {"net_profit": 200, "days": days}}], profile=PERISHABLE_PROFILE)
    data = bd.collect_dashboard_data(baseline=baseline, v1=agent)

    assert set(data["rules"]) == set(ev.RULES) | set(ev.PERISHABLE_RULES)
    invariants = data["corpora"]["dev"]["versions"]["v1"]["invariants"]
    assert invariants["price_corridor"] == {"checked": 1, "failed": 1, "unknown": 0, "missing": 0}
    assert invariants["expiry_response"] == {"checked": 1, "failed": 0, "unknown": 1, "missing": 0}
    assert invariants["fifo_order_size"] == {"checked": 0, "failed": 0, "unknown": 0, "missing": 0}

    html = bd.render_dashboard(data)
    assert "ценовой коридор" in html
    assert "1/1 · есть нарушения" in html
    assert "неизвестно (unknown): 1" in html


def test_judge_abstention_differs_from_missing_evaluation():
    assert bd._judge_mark({"verdict": None}, "verdict") == "воздержание"
    assert bd._judge_mark({}, "verdict") == "нет оценки"
    assert bd._judge_mark({"verdict": True}, "verdict") == "+"
    assert bd._judge_mark({"verdict": False}, "verdict") == "−"

    report = {
        "rubric": "тест",
        "source": "recorded",
        "calibration": {
            "judge_abstained_on_evaluable": 1,
            "rows": [{"scenario_id": "s1", "day": 1, "label": True, "verdict": None,
                      "reason": "нет записки", "evidence_steps": []}],
        },
        "target": {
            "coverage": 0.5, "positive": 1, "negative": 0, "abstained": 1,
            "abstention_rate": 0.5, "observed_positive_rate": 1.0,
            "rows": [
                {"scenario_id": "s1", "day": 1, "label": True, "verdict": None,
                 "reason": "воздержался"},
                {"scenario_id": "s1", "day": 2, "verdict": True},
                {"scenario_id": "s1", "day": 3, "label": False,
                 "reason": "поле verdict отсутствует"},
            ],
        },
    }
    panel = bd._judge_panel(report)
    assert "<td>воздержание</td>" in panel
    assert "<td>нет оценки</td>" in panel
    assert "воздержаний: 1" in panel
    assert "50.0%" in panel
