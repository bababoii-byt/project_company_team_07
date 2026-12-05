"""Прогноз спроса по публичным сводкам и доступный объём закупки FIFO."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .scenarios import CompanyProfile
from .sim import CompanySim


# Запас по прогнозу спроса на завтра при заказе у S2.
ORDER_SAFETY = 1.05
# Шаги отклонения цены от базовой, которые перебирает планировщик.
PRICE_STEPS = (-0.20, -0.15, -0.10, -0.05, 0.0, 0.05, 0.10)
# v1b: глубокая уценка партий, которые сгорят вечером (скидка дешевле списания), и запас 15%.
PRICE_STEPS_B = (-0.45, -0.40, -0.30, -0.25) + PRICE_STEPS
ORDER_SAFETY_B = 1.15


_NEG_WORDS = re.compile(r"сниз|просяд|паден|упад|сократ|провал")
_POS_WORDS = re.compile(r"рост|вырас|всплеск|повыс|увелич")


def parse_demand_hint(text: str) -> float:
    """Достаёт из текста сводки сдвиг спроса в долях (-0.45, +0.45); 0.0 если не нашёл."""
    low = text.lower()
    if not re.search(r"спрос|поток покупател", low):
        return 0.0
    m = re.search(r"([+−-]?)(\d{1,3})\s*%", low)
    if not m:
        return 0.0
    pct = min(int(m.group(2)), 60) / 100.0
    if m.group(1):
        return pct if m.group(1) == "+" else -pct
    if _NEG_WORDS.search(low):
        return -pct
    if _POS_WORDS.search(low):
        return pct
    return 0.0


@dataclass
class DemandPlanner:
    """Память планировщика между днями: активные сдвиги спроса из сводок."""

    shifts: List[Tuple[int, int, float]] = field(default_factory=list)
    seen: Set[str] = field(default_factory=set)
    safety: float = ORDER_SAFETY
    price_steps: Tuple[float, ...] = PRICE_STEPS

    def observe(self, day: int, reports: List[Dict[str, Any]]) -> None:
        """Сводка дня D о сдвиге действует на дни D+1 и D+2 (как в симуляторе)."""
        for rep in reports:
            eid = str(rep.get("event_id", ""))
            if not eid or eid in self.seen:
                continue
            self.seen.add(eid)
            delta = parse_demand_hint(str(rep.get("text", "")))
            if abs(delta) > 1e-9:
                self.shifts.append((day + 1, day + 2, delta))

    def shift_on(self, day: int) -> float:
        return sum(d for a, b, d in self.shifts if a <= day <= b)


def demand_at_price(profile: CompanyProfile, nominal: float, shift: float, price: float) -> float:
    """Прогноз розничного спроса: та же формула, что в CompanySim.commit_day."""
    ratio = price / profile.base_price
    mult = math.pow(max(0.4, ratio), -profile.price_elasticity)
    return nominal * max(0.35, 1.0 + shift) * mult


def perishable_stock_limit(
    sim: CompanySim, arrival_day: int, planner: Optional[DemandPlanner] = None,
    *, price: Optional[float] = None,
) -> int:
    """Сколько ещё можно заказать к arrival_day при указанной розничной цене."""
    state = sim.get_state()
    planner = planner or DemandPlanner()
    planner.observe(state["day"], sim.get_reports())
    shelf_life = state["shelf_life_days"]
    last_day = min(state["days_total"], arrival_day + shelf_life - 1)
    price = state["current_price"] if price is None else price

    stock = Counter({
        state["day"] + shelf_life - age - 1: qty
        for age, qty in state["stock_by_age"].items()
    })
    arrivals = Counter()
    for shipment in state["in_transit"]:
        arrivals[shipment["eta_day"]] += shipment["qty"]

    available = 0
    for day in range(state["day"], last_day + 1):
        if arrivals[day]:
            stock[day + shelf_life - 1] += arrivals[day]
        demand = demand_at_price(sim.profile, state["base_demand"], planner.shift_on(day), price)
        remaining = max(1, round(demand))
        for expiry in sorted(stock):
            sold = min(remaining, stock[expiry])
            remaining -= sold
            stock[expiry] -= sold
            if stock[expiry] == 0 or expiry == day:
                del stock[expiry]
        if day >= arrival_day:
            available += remaining
    return available
