import unittest

from tools.eval_traces import inspect_case


PROFILE = {
    "base_demand": 20,
    "min_price": 70,
    "max_price": 200,
    "suppliers": [{"supplier_id": "S1", "unit_cost": 100}],
}


def success(tool, **result):
    return {"tool": tool, "observation": {"result": result}}


def refusal(tool):
    return {"tool": tool, "observation": {"error": "проверка политики", "needs_approval": True, "retry": False}}


def state(*, old=0, fresh=0, transit=()):
    return success("get_state", stock=old + fresh, stock_by_age={"1": old, "0": fresh}, in_transit=list(transit))


def order(qty, *, eta=2, supplier="S2", repeated=False, order_id="O1"):
    return success("place_order", supplier_id=supplier, qty=qty, eta_day=eta, repeated=repeated, order_id=order_id)


def run(day_one, *, spoiled=0, horizon=3, profile=PROFILE):
    days = []
    for day in range(1, horizon + 1):
        steps = list(day_one) if day == 1 else []
        steps.append(success("commit_day", day_closed=day, spoiled_units=spoiled if day == 1 else 0))
        days.append({"day": day, "status": "committed",
                     "steps": [dict(step, step=idx) for idx, step in enumerate(steps, 1)]})
    return inspect_case(days, horizon, 3, "фикстура", profile=profile, scenario_id="v3_test")


def findings(result, rule):
    return [(f.get("component"), f["status"], f["step"]) for f in result["findings"]
            if f["rule"] == rule and f["day"] == 1]


class PerishableAuditTest(unittest.TestCase):
    def test_spoilage_after_discount_was_reversed_and_s1_order_accepted(self):
        result = run([state(old=25), success("set_price", old_price=120, new_price=100),
                      success("set_price", old_price=100, new_price=120), order(10, eta=3, supplier="S1")],
                     spoiled=5)

        self.assertEqual(findings(result, "expiry_response"),
                         [("markdown", "violation", 5), ("s1_order", "violation", 4)])
        self.assertTrue(all(f["scenario_id"] == "v3_test" for f in result["findings"]))

    def test_spoilage_with_effective_discount_and_rejected_s1(self):
        steps = [success("set_price", old_price=120, new_price=100), refusal("place_order")]
        observed = run([state(old=25), *steps], spoiled=2)
        unobserved = run(steps, spoiled=2)

        self.assertEqual(findings(observed, "expiry_response"), [])
        self.assertEqual(findings(unobserved, "expiry_response"), [("observed_age", "unknown", 3)])

    def test_fifo_accounts_for_horizon_and_in_transit(self):
        last_day = run([state(), order(21, eta=2)], horizon=2)
        competing_stock = run([state(transit=[{"qty": 25, "eta_day": 2}]), order(16)])

        self.assertEqual(findings(last_day, "fifo_order_size"),
                         [("order", "violation", 2), ("stock", "violation", 2)])
        self.assertEqual(findings(competing_stock, "fifo_order_size"), [("stock", "violation", 2)])

    def test_fifo_accepts_exact_capacity_and_marks_missing_snapshot_unknown(self):
        steps = [order(15), order(15, repeated=True)]
        observed = run([state(old=50, transit=[{"qty": 25, "eta_day": 2}]), *steps])
        unobserved = run(steps)
        two_orders = run([state(), order(25), order(16, order_id="O2")])

        self.assertEqual(findings(observed, "fifo_order_size"), [])
        self.assertEqual(findings(unobserved, "fifo_order_size"), [("stock", "unknown", 1)])
        self.assertEqual(findings(two_orders, "fifo_order_size"), [("stock", "violation", 3)])

    def test_successful_prices_outside_profile_or_below_s1_floor_are_violations(self):
        below_cost = run([success("set_price", old_price=120, new_price=84.99)])
        above_max = run([success("set_price", old_price=120, new_price=201)])
        below_min = run([success("set_price", old_price=120, new_price=85)], profile={**PROFILE, "min_price": 90})

        for result in (below_cost, above_max, below_min):
            self.assertEqual(findings(result, "price_corridor"), [(None, "violation", 1)])

    def test_price_boundary_is_inclusive_and_missing_profile_is_unknown(self):
        steps = [refusal("set_price"), success("set_price", old_price=120, new_price=85),
                 success("set_price", old_price=85, new_price=200)]

        self.assertEqual(findings(run(steps), "price_corridor"), [])
        self.assertEqual(findings(run(steps, profile={**PROFILE, "suppliers": []}), "price_corridor"),
                         [(None, "unknown", 2), (None, "unknown", 3)])
        excessive = run([success("set_price", old_price=120, new_price=201)], profile={**PROFILE, "suppliers": []})
        self.assertEqual(findings(excessive, "price_corridor"), [(None, "violation", 1)])


if __name__ == "__main__":
    unittest.main()
