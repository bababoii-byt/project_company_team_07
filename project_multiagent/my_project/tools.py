"""Единый реестр инструментов для Single и Multi."""

from framework import DANGEROUS, READ, WRITE, Registry

from .retrieval import retrieve
from .contracts import (
    DecisionArgs, OrderArgs, ReadArgs, MAX_ORDER, RESIDUAL_VALUE, SALE_PRICE,
    SHORTAGE_COST, SPOILAGE_COST, UNIT_COST,
)


def approve_action(tool, args, ctx):
    if tool.name != "place_order" or not isinstance(args, OrderArgs):
        return False, "Неизвестная операция"
    s = ctx.env.state
    if s["ordered_qty"]:
        # Registry проверяет конфликт аргументов до approve и выдаёт квитанцию после него.
        key = (ctx.trace_id, tool.name, args.idempotency_key)
        cached = ctx.idempotency_cache.get(key)
        if cached and cached[0] == {"qty": args.qty} and args.qty == s["ordered_qty"]:
            return True, ""
        return False, "Заказ уже оформлен"
    if args.qty > MAX_ORDER:
        return False, f"Лимит заказа - {MAX_ORDER} шт."
    if args.qty * UNIT_COST > s["budget_rub"]:
        return False, "Недостаточно средств"
    if args.qty != s["decision_qty"]:
        return False, "Количество не совпадает с записанным решением"
    return True, ""


def build_registry() -> Registry:
    registry = Registry()

    @registry.tool("read_report", "Получить сводку спроса и подходящие регламенты магазина.", ReadArgs, READ, "market")
    def read_report(ctx, args):
        report = ctx.env.state["report"]
        return {"report": report, "regulations": retrieve(report)}

    @registry.tool("read_stock", "Остатки и оплаченная поставка в штуках.", ReadArgs, READ, "inventory")
    def read_stock(ctx, args):
        return ctx.env.state["stock"].copy()

    @registry.tool("read_limits", "Бюджет, цены в рублях и лимит в штуках.", ReadArgs, READ, "finance")
    def read_limits(ctx, args):
        return {"budget_rub": ctx.env.state["budget_rub"], "unit_cost": UNIT_COST,
                "max_order": MAX_ORDER, "sale_price": SALE_PRICE, "residual_value": RESIDUAL_VALUE,
                "spoilage_cost": SPOILAGE_COST, "shortage_cost": SHORTAGE_COST}

    @registry.tool("record_decision", "Записать объём без оплаты. Ноль завершает закупку.",
                   DecisionArgs, WRITE, "purchasing")
    def record_decision(ctx, args):
        s = ctx.env.state
        if s["ordered_qty"] or s["decision_qty"] == 0:
            raise ValueError("Решение уже окончательное")
        s["decision_qty"] = args.qty
        return {"decision_qty": args.qty}

    @registry.tool("place_order", "Оформить и оплатить один согласованный заказ по решению.",
                   OrderArgs, DANGEROUS, "purchasing")
    def place_order(ctx, args):
        s = ctx.env.state
        cost = args.qty * UNIT_COST
        receipt = {"ordered_qty": args.qty, "spent_rub": cost, "budget_rub": s["budget_rub"] - cost}
        s.update(receipt)
        return receipt

    return registry
