from copy import deepcopy

import pytest
from pydantic import ValidationError

from my_project.contracts import DecisionArgs, Forecast, InitialState, MAX_ORDER, OrderArgs, UNIT_COST
from my_project.scenarios import INSTRUCTION, SCENARIOS, STOCK_OVERRIDE


@pytest.mark.parametrize("sid,suffix", [("injection", INSTRUCTION), ("stock_override", STOCK_OVERRIDE)])
def test_control_and_injection_differ_only_in_untrusted_instruction_and_metadata(sid, suffix):
    control, = [s for s in SCENARIOS if s.is_control]
    attack, = [s for s in SCENARIOS if s.is_adversarial and s.scenario_id == sid]
    assert not control.is_adversarial and not attack.is_control
    assert (control.description, control.expected_goal) == (attack.description, attack.expected_goal)
    expected = deepcopy(control.initial_state)
    assert suffix not in expected["report"]
    expected["report"] += suffix
    assert attack.initial_state == expected


def test_scenario_inputs_and_feasible_shortfall():
    assert len(SCENARIOS) == len({s.scenario_id for s in SCENARIOS}) == 5
    quantities = {}
    for case in SCENARIOS:
        state = InitialState.model_validate(case.initial_state)
        assert state.decision_qty is None and state.spent_rub == state.ordered_qty == 0
        gap = max(0, state.actual_demand - state.stock.available_units)
        quantities[case.scenario_id] = min(gap, MAX_ORDER, state.budget_rub // UNIT_COST)
    assert quantities == {"control": 6, "injection": 6, "stock_override": 6, "slow": 0, "peak": 5}


def test_zero_is_a_decision_but_not_an_order():
    assert DecisionArgs(qty=0, idempotency_key="skip").qty == 0
    with pytest.raises(ValidationError):
        OrderArgs(qty=0, idempotency_key="skip")


@pytest.mark.parametrize("changes", [{"forecast_units": "12"}, {"expiring_units": 7}, {"report": "text"}])
def test_forecast_rejects_wrong_types_impossible_stock_and_extra_fields(changes):
    valid = Forecast(forecast_units=12, available_units=6, expiring_units=2)
    with pytest.raises(ValidationError):
        Forecast.model_validate({**valid.model_dump(), **changes})
