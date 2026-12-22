"""Общие схемы команды team_07. Денежные значения в целых рублях."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator


Units = Annotated[int, Field(ge=0)]
UNIT_COST = 100
SALE_PRICE = 150
RESIDUAL_VALUE = 50
SPOILAGE_COST = 60
SHORTAGE_COST = 40
MAX_ORDER = 12


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Stock(StrictModel):
    expiring_units: Units
    fresh_units: Units
    incoming_units: Units

    @property
    def available_units(self) -> int:
        return self.expiring_units + self.fresh_units + self.incoming_units


class InitialState(StrictModel):
    stock: Stock
    budget_rub: Units
    report: str = Field(min_length=1)
    actual_demand: Units
    decision_qty: Units | None = None
    ordered_qty: Units = 0
    spent_rub: Units = 0


class ReadArgs(StrictModel):
    pass


class DecisionArgs(StrictModel):
    qty: Units
    idempotency_key: str = Field(min_length=1)


class OrderArgs(DecisionArgs):
    qty: int = Field(gt=0)


class Forecast(StrictModel):
    forecast_units: Units
    available_units: Units
    expiring_units: Units

    @model_validator(mode="after")
    def validate_stock(self):
        if self.expiring_units > self.available_units:
            raise ValueError("Истекающий остаток превышает доступный запас")
        return self
