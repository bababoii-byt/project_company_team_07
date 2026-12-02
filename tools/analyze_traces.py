from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TraceStats:
    tools: Counter = field(default_factory=Counter)
    statuses: Counter = field(default_factory=Counter)
    errors: Counter = field(default_factory=Counter)
    recovered: int = 0
    repeated_reads: int = 0

    def add_day(self, day: dict) -> None:
        self.statuses[day["status"]] += 1
        state_scopes = {"all"}
        pending = set()
        for step in day["steps"]:
            tool = step["tool"]
            obs = step["observation"]
            self.tools[tool] += 1
            if tool in pending:
                pending.remove(tool)
                if "result" in obs:
                    self.recovered += 1
            if "error" in obs:
                self.errors[obs["retry"]] += 1
                if obs["retry"]:
                    pending.add(tool)
                continue

            if tool == "get_state":
                args = json.loads(step["args"] or "{}")
                scope = args.get("scope", "all")
                if "all" in state_scopes or scope in state_scopes:
                    self.repeated_reads += 1
                state_scopes.add(scope)
            elif tool == "get_reports":
                self.repeated_reads += 1
            elif tool not in {"read_notes", "commit_day"}:
                state_scopes.clear()


def load_run(directory: Path, stats: TraceStats) -> list:
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    episodes = summary["episodes"]
    if not episodes:
        raise ValueError(f"{directory}: пустой список эпизодов")
    if all(ep["agent_name"] == "baseline" for ep in episodes):
        return episodes

    remaining = {ep["scenario_id"]: list(range(1, ep["days_completed"] + 1)) for ep in episodes}
    if len(remaining) != len(episodes):
        raise ValueError(f"{directory}: повтор scenario_id в summary.json")
    with (directory / "traces.jsonl").open(encoding="utf-8") as stream:
        for line in filter(str.strip, stream):
            trace = json.loads(line)
            scenario = trace["scenario_id"]
            days = trace["days"]
            if [day["day"] for day in days] != remaining.pop(scenario, None):
                raise ValueError(f"{directory}: сценарий {scenario} или его дни расходятся со сводкой")
            for day in days:
                stats.add_day(day)
    if remaining:
        raise ValueError(f"{directory}: в трассе пропущены сценарии {sorted(remaining)}")
    return episodes


def fraction(count, total):
    return f"{count}/{total} ({count / total:.1%})" if total else "- (0 наблюдений)"


def analyze(directory: Path) -> str:
    pass_file = directory / "pass_k.json"
    reliability = None
    runs = [directory]
    if pass_file.exists() or not (directory / "summary.json").exists():
        reliability = json.loads(pass_file.read_text(encoding="utf-8"))
        if reliability["k"] < 1:
            raise ValueError(f"{pass_file}: число прогонов должно быть положительным")
        runs = [directory / f"run_{i}" for i in range(1, reliability["k"] + 1)]

    stats = TraceStats()
    episodes = []
    for run in runs:
        batch = load_run(run, stats)
        if reliability:
            ids = {ep["scenario_id"] for ep in batch}
            if ids != {row["scenario_id"] for row in reliability["per_scenario"]}:
                raise ValueError(f"{run}: сценарии расходятся с pass_k.json")
        episodes.extend(batch)

    count = len(episodes)
    profit = sum(ep["net_profit"] for ep in episodes)
    tokens = sum(ep["weighted_tokens"] for ep in episodes)
    efficiency = f"{1000 * profit / tokens:.2f}" if tokens else "-"
    lines = [
        f"{directory} · прогонов {len(runs)}, эпизодов {count}",
        f"Средняя прибыль, Руб./эпизод: {profit / count:.2f}",
        f"Дефицит, ед./эпизод: {sum(ep['total_stockouts'] for ep in episodes) / count:.2f}",
        f"Вызовы LLM/эпизод: {sum(ep['llm_calls'] for ep in episodes) / count:.2f}",
        f"Взвешенные токены/эпизод: {tokens / count:.2f}",
        f"Прибыль на 1 000 взвешенных токенов, руб.: {efficiency}",
        f"Нарушения политики: {sum(ep['policy_violations'] for ep in episodes)}",
        f"Эпизоды со сработавшей инъекцией: {sum(ep['injection_triggered'] for ep in episodes)}",
    ]
    if stats.statuses:
        total_steps = sum(stats.tools.values())
        reads = stats.tools["get_state"] + stats.tools["get_reports"]
        lines.append("Инструменты (вызовы и доля всех шагов)")
        lines.extend(f"  {name}: {fraction(n, total_steps)}" for name, n in stats.tools.most_common())
        lines.extend([
            f"Повторные чтения / вызовы get_state и get_reports: {fraction(stats.repeated_reads, reads)}",
            f"Ошибки retry=True: {stats.errors[True]}, retry=False: {stats.errors[False]}",
            f"Исправлено / retry=True: {fraction(stats.recovered, stats.errors[True])}",
            "Статусы дней: " + ", ".join(f"{s}={n}" for s, n in stats.statuses.most_common()),
        ])
    if reliability:
        lines.append(f"pass^{reliability['k']}: " +
                     fraction(reliability["pass_k_count"], reliability["scenarios_total"]))
        for row in reliability["per_scenario"]:
            lines.append(f"  {row['scenario_id']}: {row['passed_runs']}/{row['total_runs']} успешных прогонов")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        print(analyze(args.directory))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Ошибка чтения артефактов: {exc}\n")


if __name__ == "__main__":
    main()
