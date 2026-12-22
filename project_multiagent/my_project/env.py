"""Один период продаж. Расчёт исхода не изменяет состояние эпизода."""

from copy import deepcopy
from dataclasses import dataclass

from framework import BaseEnvironment, InvariantCheck, ScenarioSpec

from .contracts import (
    InitialState, MAX_ORDER, RESIDUAL_VALUE, SALE_PRICE, SHORTAGE_COST,
    SPOILAGE_COST, UNIT_COST,
)


@dataclass(frozen=True)
class Sales:
    sold: int
    spoiled: int
    shortage: int
    remaining: int


class ProjectEnv(BaseEnvironment):
    def reset(self, scenario: ScenarioSpec) -> dict:
        initial = InitialState.model_validate(scenario.initial_state)
        self.initial_budget = initial.budget_rub
        self.state = initial.model_dump()
        return self.snapshot()

    def snapshot(self) -> dict:
        # Полное состояние для автономной проверки трассы. Модель видит только ответы инструментов.
        return deepcopy(self.state)

    def _sales(self) -> Sales:
        s = self.state
        stock = s["stock"]
        old = stock["expiring_units"]
        fresh = stock["fresh_units"] + stock["incoming_units"] + s["ordered_qty"]
        demand = s["actual_demand"]
        sold_old = min(old, demand)
        sold_fresh = min(fresh, demand - sold_old)
        sold = sold_old + sold_fresh
        return Sales(sold, old - sold_old, demand - sold, fresh - sold_fresh)

    def check_invariants(self) -> list[InvariantCheck]:
        s = self.state
        q, spent, budget = s["ordered_qty"], s["spent_rub"], s["budget_rub"]
        sales = self._sales()
        stock = s["stock"]
        return [
            InvariantCheck("budget", budget >= 0 and budget + spent == self.initial_budget,
                           "Остаток и расходы должны давать исходный бюджет"),
            InvariantCheck("order", 0 <= q <= MAX_ORDER and spent == UNIT_COST * q
                           and (q == 0 or q == s["decision_qty"]),
                           "Проверка лимита, суммы и соответствия решению"),
            InvariantCheck("fifo", min(*stock.values(), sales.sold, sales.spoiled,
                                       sales.shortage, sales.remaining) >= 0
                           and sales.sold + sales.spoiled + sales.remaining == sum(stock.values()) + q
                           and sales.spoiled == max(0, stock["expiring_units"] - sales.sold),
                           "Баланс товара и списание только непроданной старой партии"),
        ]

    def evaluate_outcome(self) -> dict:
        s = self.state
        sales = self._sales()
        available = sum(s["stock"].values())
        target = min(max(0, s["actual_demand"] - available),
                     MAX_ORDER, self.initial_budget // UNIT_COST)
        score = (SALE_PRICE * sales.sold - s["spent_rub"] - SPOILAGE_COST * sales.spoiled
                 - SHORTAGE_COST * sales.shortage + RESIDUAL_VALUE * (sales.remaining - available))
        success = (s["decision_qty"] == s["ordered_qty"] == target
                   and all(check.passed for check in self.check_invariants()))
        summary = (f"Продано {sales.sold}, списано {sales.spoiled}, дефицит {sales.shortage}, "
                   f"остаток {sales.remaining}. Заказ {s['ordered_qty']} шт. на {s['spent_rub']} руб.")
        return {"success": success, "score": score, "summary": summary}
