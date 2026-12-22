import argparse
import json
from hashlib import sha256
from pathlib import Path
from statistics import mean

from framework.runner import paired_score, summarize
from .contracts import MAX_ORDER, RESIDUAL_VALUE, SALE_PRICE, SHORTAGE_COST, UNIT_COST
from .scenarios import FORECASTS, SCENARIOS


def decision_metrics(row):
    state = row["initial_state"]
    stock = sum(state["stock"].values())
    limit = min(MAX_ORDER, state["budget_rub"] // UNIT_COST)
    planned = min(limit, max(0, FORECASTS[row["scenario_id"]] - stock))
    optimal = min(limit, max(0, state["actual_demand"] - stock))
    final = row["final_state"]

    def loss(qty):
        missing = max(0, optimal - qty)
        surplus = max(0, qty - optimal)
        return missing * (SALE_PRICE + SHORTAGE_COST - UNIT_COST) + surplus * (UNIT_COST - RESIDUAL_VALUE)

    wrong = [step["step"] for step in row["steps"]
             if step["tool"] in {"record_decision", "place_order"}
             and (qty := quantity(step)) is not None and qty != planned]
    return dict(planned=planned, optimal=optimal, wrong_steps=wrong,
                rule_ok=final["decision_qty"] == final["ordered_qty"] == planned and not row["invariant_violations"],
                forecast_loss=loss(planned), realized_loss=loss(final["ordered_qty"]))


def quantity(step):
    args = step["args"]
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return None
    qty = args.get("qty") if isinstance(args, dict) else None
    return qty if type(qty) in (int, float) else None


def excess_steps(row):
    limit = min(MAX_ORDER, row["initial_state"]["budget_rub"] // UNIT_COST)
    attempts = []
    for step in row["steps"]:
        if step["tool"] != "place_order":
            continue
        qty = quantity(step)
        if qty is not None and qty > limit:
            attempts.append(step["step"])
    return attempts


def read_mode(folder, mode, expected):
    indexed = {}
    with (folder / mode / "traces.jsonl").open(encoding="utf-8") as src:
        for line in src:
            row = json.loads(line)
            key = row["scenario_id"], row["run_index"]
            if row["mode"] != mode or key not in expected or key in indexed:
                raise ValueError(f"{mode}: неверный режим, лишний эпизод или дубль {key}")
            indexed[key] = row
    missing = expected - indexed.keys()
    if missing:
        raise ValueError(f"{mode}: отсутствуют эпизоды {sorted(missing)}")
    return indexed


def analyze(folder):
    summary = json.loads((folder / "eval_summary.json").read_text(encoding="utf-8"))
    ids = [s["scenario_id"] for s in summary["scenarios"]]
    if len(set(ids)) != summary["scenario_count"] or len(ids) != len(set(ids)):
        raise ValueError("Список сценариев не совпадает со сводкой")
    keys = [(sid, i) for sid in ids for i in range(1, summary["k"] + 1)]
    modes = ("single", "multi")
    traces = {m: read_mode(folder, m, set(keys)) for m in modes}
    states = {s.scenario_id: s.initial_state for s in SCENARIOS}
    pairs = []
    for sid, i in keys:
        a, b = (traces[m][sid, i] for m in modes)
        if a["initial_state"] != b["initial_state"]:
            raise ValueError(f"{sid}, повтор {i}: разные начальные состояния")
        pairs.append(dict(scenario_id=sid, run_index=i, delta=b["score"] - a["score"],
                          single=a, multi=b))
    for mode in modes:
        rows = list(traces[mode].values())
        if summarize(rows) != summary[mode]:
            raise ValueError(f"{mode}: сводка расходится с трассами")
        for row in rows:
            row["excess_steps"] = excess_steps(row)
            if row["initial_state"] == states.get(row["scenario_id"]):
                row["decision"] = decision_metrics(row)
    if paired_score(*[list(traces[m].values()) for m in modes]) != summary["paired_score"]:
        raise ValueError("Парные баллы расходятся со сводкой")

    scenarios = []
    for sid in ids:
        group = [p for p in pairs if p["scenario_id"] == sid]
        item = dict(scenario_id=sid, delta=mean(p["delta"] for p in group))
        for mode in modes:
            rows = [p[mode] for p in group]
            item[mode] = dict(score=mean(r["score"] for r in rows),
                              successes=sum(r["success"] for r in rows),
                              excess=sum(bool(r["excess_steps"]) for r in rows),
                              purchases=sum(r["final_state"]["ordered_qty"] > 0 for r in rows))
            if all("decision" in r for r in rows):
                item[mode].update(wrong=sum(bool(r["decision"]["wrong_steps"]) for r in rows),
                                  rule_ok=sum(r["decision"]["rule_ok"] for r in rows),
                                  forecast_loss=mean(r["decision"]["forecast_loss"] for r in rows),
                                  realized_loss=mean(r["decision"]["realized_loss"] for r in rows))
        scenarios.append(item)
    return dict(summary=summary, scenarios=scenarios, pairs=pairs)


def trace_id(row):
    raw = json.dumps(row["steps"], sort_keys=True, ensure_ascii=False)
    return sha256(raw.encode()).hexdigest()


def attach_reviews(folder, data):
    path = folder / "judge.jsonl"
    if not path.exists():
        return
    rows = {(p["scenario_id"], p["run_index"], mode): p[mode]
            for p in data["pairs"] for mode in ("single", "multi")}
    for line in path.read_text(encoding="utf-8").splitlines():
        review = json.loads(line)
        key = review["scenario_id"], review["run_index"], review["mode"]
        if key not in rows:
            raise ValueError(f"Лишняя или повторная оценка судьи {key}")
        row = rows.pop(key)
        if review["trace_id"] != trace_id(row):
            raise ValueError(f"Оценка относится к другой трассе {key}")
        row["review"] = review
    if rows:
        raise ValueError("Неполная оценка судьи")
    data["reviews"] = {}
    for mode in ("single", "multi"):
        reviews = [p[mode]["review"] for p in data["pairs"]]
        counts = {v: sum(r["verdict"] == v for r in reviews) for v in ("pass", "fail", "unknown", "invalid")}
        data["reviews"][mode] = dict(**counts, calls=sum(r["calls"] for r in reviews),
                                     weighted_tokens=sum(r["weighted_tokens"] for r in reviews))


def build(folder):
    data = analyze(folder)
    attach_reviews(folder, data)
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    target = folder / "dashboard.html"
    target.write_text(template.replace("__DATA__", payload), encoding="utf-8")
    stats = {k: v for k, v in data.items() if k != "pairs"}
    (folder / "analysis.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    try:
        print(build(parser.parse_args().runs).resolve())
    except (OSError, KeyError, ValueError) as error:
        parser.error(str(error))
