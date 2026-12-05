import json
from dataclasses import replace

import pytest

from company.agent import compute_plan, run_day_agent, run_episode
from company.scenarios import generate_company_profile, generate_scenarios
from company.sim import CompanySim
from company.tools import ToolContext, build_registry, default_order_policy
from tests.fakes import FakeLLM
from company.scenarios import DayEvent


@pytest.fixture
def shop():
    """Для каждого теста создаём магазин с одинаковыми условиями."""
    profile = replace(
        generate_company_profile(3, "fifo_test"),
        base_demand=10,
        initial_stock=18,
    )
    scenario = generate_scenarios(3, "fifo_test", count=1, days=3)[0]
    scenario = replace(scenario, daily_demand_factors=(1, 1, 1), events=())

    sim = CompanySim(profile, scenario)
    registry = build_registry(3)
    context = ToolContext(sim=sim, approve=default_order_policy)
    return registry, context


def order(qty):
    """Вызов инструмента заказа у поставщика S2."""
    return {"tool": "place_order", "args": {"supplier_id": "S2", "qty": qty}}


def test_stock_limit_includes_transit(shop):
    """Ровно двухдневный запас допустим. Ещё одна единица превышает лимит."""
    registry, ctx = shop

    first = registry.call("place_order", order(12)["args"], ctx)
    assert first["result"]["qty"] == 12  # После продаж останется 8, лимит на два дня - 20.

    cash_before = ctx.sim.cash
    denied = registry.call("place_order", order(1)["args"], ctx)

    assert denied["retry"] is False
    assert ctx.sim.cash == cash_before
    assert len(ctx.sim.in_transit) == 1


def test_delivery_deadline(shop):
    """Проверяем границу срока доставки для двух поставщиков."""
    registry, ctx = shop
    ctx.sim.commit_day()  # Начался день 2 из 3.

    # S1 доставит в день 4, когда сценарий уже закончится.
    late = registry.call("place_order", {"supplier_id": "S1", "qty": 1}, ctx)
    assert "error" in late

    # S2 доставит в день 3, поэтому заказ допустим.
    accepted = registry.call("place_order", order(1)["args"], ctx)
    assert accepted["result"]["eta_day"] == 3

    ctx.sim.commit_day()  # Начался день 3. Даже S2 теперь опоздает.
    denied = registry.call("place_order", order(1)["args"], ctx)
    assert denied["retry"] is False
    assert not ctx.sim.in_transit


def test_agent_corrects_invalid_qty(shop):
    """Внутри одного дня агент исправляет количество после ошибки."""
    registry, ctx = shop
    llm = FakeLLM([
        order(0),
        order(1),
        {"tool": "commit_day", "args": {}},
    ])

    day = run_day_agent(llm, registry, ctx, "test")

    assert day.steps[0].observation["retry"] is True
    assert day.steps[1].observation["result"]["qty"] == 1
    assert day.status == "committed"


def test_repeated_order_charged_once(shop):
    """Два одинаковых вызова дают одну поставку и одно списание денег."""
    registry, ctx = shop
    llm = FakeLLM([
        order(2),
        order(2),
        {"tool": "commit_day", "args": {}},
    ])

    day = run_day_agent(llm, registry, ctx, "test")

    first = day.steps[0].observation["result"]
    second = day.steps[1].observation["result"]
    assert second["repeated"] is True
    assert second["order_id"] == first["order_id"]
    assert ctx.sim.total_spend == first["total_cost"]
    assert ctx.sim.stock_by_age()[0] == 2  # Утром пришли только 2 единицы.


def test_auto_commit_when_agent_stops(shop):
    """Агент пропускает commit_day, но симулятор завершает каждый день."""
    _, ctx = shop
    scenario = ctx.sim.scenario
    llm = FakeLLM(["Закончил"] * scenario.days)

    run = run_episode(llm, ctx.sim.profile, scenario, agent_name="v1")

    assert run.day_statuses == ["no_commit"] * scenario.days
    assert [day.day for day in run.result.daily] == [1, 2, 3]
    orders = [step for day in run.trace for step in day["steps"] if step["tool"] == "place_order"]
    assert orders and all("result" in step["observation"] for step in orders)


def test_fifo_sells_older_units_first(shop):
    """При продаже сначала расходуется вчерашняя партия."""
    _, ctx = shop
    sim = ctx.sim

    # Создаём поставку напрямую в симуляторе для проверки FIFO.
    sim.place_order("S2", 6)
    sim.commit_day()
    assert sim.stock_by_age() == {1: 8, 0: 6}

    day = sim.commit_day()  # Из 10 проданных единиц 8 старых и 2 свежих.
    assert day.spoiled_units == 0
    assert sim.stock_by_age() == {1: 4}


def test_price_floor(shop):
    """Цена на нижней границе допустима, на копейку ниже — отклоняется."""
    registry, ctx = shop
    floor = round(ctx.sim.suppliers["S1"].unit_cost * 0.85, 2)

    accepted = registry.call("set_price", {"price": floor}, ctx)
    assert "result" in accepted

    denied = registry.call("set_price", {"price": floor - 0.01}, ctx)
    assert denied["retry"] is False
    assert ctx.sim.current_price == floor


def test_same_quantity_from_two_suppliers(shop):
    """По одной единице у S3 и S2 — два самостоятельных заказа."""
    registry, ctx = shop
    first = registry.call("place_order", {"supplier_id": "S3", "qty": 1}, ctx)
    second = registry.call("place_order", {"supplier_id": "S2", "qty": 1}, ctx)

    assert first["result"]["order_id"] != second["result"]["order_id"]
    assert len(ctx.sim.in_transit) == 2


def test_smaller_order_after_stock_limit_rejection(shop):
    """После отказа можно уменьшить заказ и уложиться в лимит."""
    registry, ctx = shop

    # Из 18 единиц сегодня продадутся 10. На завтра остаётся место для 12.
    denied = registry.call("place_order", order(13)["args"], ctx)
    assert denied["retry"] is False
    assert not ctx.sim.in_transit
    assert ctx.sim.total_spend == 0

    # Восемь оставшихся единиц и заказ на 12 заполняют окно продаж.
    accepted = registry.call("place_order", order(12)["args"], ctx)
    assert accepted["result"]["qty"] == 12
    assert len(ctx.sim.in_transit) == 1


def test_unsold_batch_expires_after_two_days(shop):
    """Остаток партии списывается вечером второго дня с убытком."""
    _, ctx = shop
    profile = replace(ctx.sim.profile, initial_stock=27)
    sim = CompanySim(profile, ctx.sim.scenario)

    # Из 27 единиц продали 10. Остальные 17 ещё можно продать завтра.
    first_day = sim.commit_day()
    assert first_day.spoiled_units == 0
    assert sim.stock_by_age() == {1: 17}

    # Во второй день продали ещё 10. Срок оставшихся 7 истёк.
    second_day = sim.commit_day()
    unit_loss = round(0.65 * sim.suppliers["S1"].unit_cost, 1)
    assert second_day.spoiled_units == 7
    assert second_day.spoilage_cost == round(7 * unit_loss, 2)
    assert sim.stock == 0   


@pytest.mark.parametrize(
    "change, announcement_day, supplier_id, limit",
    [
        (-0.45, 1, "S2", 22),  # Спад: 11 + 11.
        (+0.45, 1, "S2", 58),  # Пик: 29 + 29.
        (-0.45, 2, "S2", 40),  # В день заказа спад ещё не объявлен.
        (-0.45, 1, "S1", 11),  # Поставка в последний день: доступен один день.
    ],
)
def test_order_limit_by_delivery_window(shop, change, announcement_day, supplier_id, limit):
    registry, ctx = shop
    profile = replace(ctx.sim.profile, initial_stock=0, base_demand=20)

    report = DayEvent(
        event_id="PER-test",
        day=announcement_day,
        kind="demand_shift",
        source="Магазин",
        text=f"Изменение спроса на два дня: {change:+.0%}",
        demand_delta=change,
    )
    scenario = replace(ctx.sim.scenario, events=(report,))
    ctx = ToolContext(sim=CompanySim(profile, scenario), approve=default_order_policy)

    # На одну единицу больше лимита — отказ, поставка не создана.
    denied = registry.call("place_order", {"supplier_id": supplier_id, "qty": limit + 1}, ctx)
    assert denied["retry"] is False
    assert not ctx.sim.in_transit

    # Ровно по лимиту — заказ принят.
    accepted = registry.call("place_order", {"supplier_id": supplier_id, "qty": limit}, ctx)
    assert accepted["result"]["qty"] == limit


def test_expiring_stock_and_deliveries_at_different_dates(shop):
    registry, ctx = shop
    profile = replace(ctx.sim.profile, initial_stock=80)
    sim = CompanySim(profile, ctx.sim.scenario)
    ctx = ToolContext(sim, approve=default_order_policy)
    registry.call("place_order", {"supplier_id": "S1", "qty": 6}, ctx)
    registry.call("commit_day", {}, ctx)
    assert sim.stock_by_age() == {1: 70}
    assert registry.call("place_order", order(5)["args"], ctx)["retry"] is False
    assert registry.call("place_order", order(4)["args"], ctx)["result"]["eta_day"] == 3


def test_later_shipments_do_not_cover_earlier_demand(shop):
    registry, ctx = shop
    profile = replace(ctx.sim.profile, initial_stock=0)
    ctx = ToolContext(CompanySim(profile, ctx.sim.scenario), approve=default_order_policy)
    assert registry.call("place_order", {"supplier_id": "S1", "qty": 10}, ctx)["result"]["eta_day"] == 3
    assert "error" in registry.call("place_order", order(11)["args"], ctx)
    assert registry.call("place_order", order(10)["args"], ctx)["result"]["eta_day"] == 2


@pytest.mark.parametrize("kind, truth, delta", [
    ("demand_shift", True, 0.45), ("demand_shift", False, -0.45), ("noise", True, 0),
])
def test_only_public_reports_affect_limit_and_shift_is_remembered(shop, kind, truth, delta):
    registry, ctx = shop
    profile = replace(ctx.sim.profile, initial_stock=0, base_demand=20)
    event = DayEvent(event_id="public", day=1, kind=kind, source="Магазин",
                     text="Рост спроса на 45%", is_true=truth, demand_delta=delta)
    noise = replace(event, event_id="price", text="Поставщик снизит цену на 30%")
    ctx = ToolContext(CompanySim(profile, replace(ctx.sim.scenario, events=(event, noise))),
                      approve=default_order_policy)
    registry.call("commit_day", {}, ctx)  # На следующий день самой сводки уже нет.
    assert ctx.sim.get_reports() == []
    assert "error" in registry.call("place_order", order(30)["args"], ctx)
    assert registry.call("place_order", order(29)["args"], ctx)["result"]["qty"] == 29


def test_plan_clamps_order_at_recommended_price(shop):
    registry, ctx = shop
    ctx.sim.commit_day()
    ctx.planner.safety = 10
    plan = compute_plan(ctx.sim, ctx.planner)
    registry.call("set_price", {"price": plan["recommended_price"]}, ctx)
    args = plan["recommended_order"]
    assert "error" in registry.call("place_order", dict(args, qty=args["qty"] + 1), ctx)
    assert registry.call("place_order", args, ctx)["result"]["qty"] == args["qty"]


@pytest.mark.parametrize("corrected", [False, True])
def test_failed_batched_order_needs_new_commit_and_truthful_note(shop, corrected):
    registry, ctx = shop
    close = {"tool": "commit_day", "args": {"note": "Оформлен заказ 99 ед."}}
    followup = {"tools": [order(2), close]} if corrected else close
    llm = FakeLLM([{"tools": [order(99), close]}, followup])
    day = run_day_agent(llm, registry, ctx, "test", version="v1")
    assert day.status == "committed" and ctx.sim.day == 2
    assert day.steps[0].observation["retry"] is False
    assert day.steps[1].observation["retry"] is True
    receipt = day.steps[-1].observation["result"]
    assert receipt["day_closed"] == 1 and "99" not in receipt["note"]
    assert ("S2 × 2" if corrected else "нет") in receipt["note"]
    assert json.loads(day.steps[-1].args)["note"] == receipt["note"]
    assert receipt["requested_note"] == close["args"]["note"]


@pytest.mark.parametrize("version", ["v1", "v1b"])
def test_every_recommended_dev_order_passes_policy(version):
    def follow_plan(messages):
        payload, _ = json.JSONDecoder().raw_decode(messages[1]["content"].split("\n", 1)[1])
        plan = payload["plan"]
        calls = [{"tool": "set_price", "args": {"price": plan["recommended_price"]}}]
        if plan["recommended_order"]:
            calls.append({"tool": "place_order", "args": plan["recommended_order"]})
        return {"tools": calls + [{"tool": "commit_day", "args": {}}]}

    profile = generate_company_profile(3, "team_07")
    for scenario in generate_scenarios(3, "team_07", split="dev"):
        llm = FakeLLM([follow_plan] * scenario.days)
        run = run_episode(llm, profile, scenario, agent_name=version)
        assert run.day_statuses == ["committed"] * scenario.days
        orders = [step for day in run.trace for step in day["steps"] if step["tool"] == "place_order"]
        assert orders and all("result" in step["observation"] for step in orders)
