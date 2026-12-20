from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_VALUE_ALIASES = {
    "price_above": "threshold",
    "price_below": "threshold",
    "percent_profit": "percentage",
    "percent_loss": "percentage",
}
_MACD_TRENDS = {"bullish": "above", "bearish": "below"}


class DecisionResult(BaseModel):
    met: bool
    reason: str
    details: dict[str, Any] | None = None


class ConditionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    value: float | str | None = None
    expression: str | None = None
    period: int | None = Field(default=None, gt=0)
    fast_period: int | None = Field(default=None, gt=0)
    slow_period: int | None = Field(default=None, gt=0)
    signal_period: int | None = Field(default=None, gt=0)
    upper: float | None = Field(default=None, ge=0, le=100)
    lower: float | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="before")
    @classmethod
    def unpack_parameters(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        condition = dict(data)
        params = condition.pop("params", {})
        if not isinstance(params, dict):
            raise ValueError("Condition params must be a mapping")
        if "type" in params:
            raise ValueError("Condition type must be a top-level field")

        def add_parameter(key: str, value: Any) -> None:
            if key in condition and condition[key] != value:
                raise ValueError(f"Conflicting values for condition parameter {key!r}")
            condition[key] = value

        for key, value in params.items():
            add_parameter(key, value)

        condition_type = condition.get("type")
        if not isinstance(condition_type, str):
            return condition
        alias = _VALUE_ALIASES.get(condition_type)
        if alias is not None and alias in condition:
            add_parameter("value", condition.pop(alias))
        if condition_type == "macd" and "trend" in condition:
            trend = condition.pop("trend")
            if not isinstance(trend, str) or trend not in _MACD_TRENDS:
                raise ValueError("MACD trend must be bullish or bearish")
            add_parameter("value", _MACD_TRENDS[trend])
        if condition_type == "time_based" and (
            "start_time" in condition or "end_time" in condition
        ):
            start = condition.pop("start_time", None)
            end = condition.pop("end_time", None)
            if not isinstance(start, str) or not isinstance(end, str):
                raise ValueError(
                    "Specify both start_time and end_time as quoted HH:MM strings"
                )
            add_parameter("value", f"{start}-{end}")
        return condition

    @model_validator(mode="after")
    def validate_condition_value(self) -> Self:
        if self.type in _VALUE_ALIASES or (
            self.type in {"rsi", "allocation_percentage"} and self.value is not None
        ):
            try:
                finite = self.value is not None and isfinite(float(self.value))
            except ValueError:
                finite = False
            if not finite:
                raise ValueError(f"{self.type} requires a finite numeric value")
        if self.type == "macd" and self.value not in {
            None,
            "above",
            "below",
            "histogram_positive",
            "histogram_negative",
        }:
            raise ValueError("Invalid MACD direction")
        if self.type == "ma_crossover" and self.value not in {None, "above", "below"}:
            raise ValueError("MA crossover direction must be above or below")
        if self.type == "rsi":
            if self.value is not None and (
                self.lower is not None or self.upper is not None
            ):
                raise ValueError("Use a numeric RSI value or RSI bounds, not both")
            if (
                self.lower is not None
                and self.upper is not None
                and self.lower >= self.upper
            ):
                raise ValueError("RSI lower must be less than upper")
        if self.type == "time_based" and self.value is not None:
            try:
                start_time, end_time = str(self.value).split("-")
                datetime.strptime(start_time, "%H:%M")
                datetime.strptime(end_time, "%H:%M")
            except ValueError as exc:
                raise ValueError(
                    "Expected a time window in HH:MM-HH:MM format"
                ) from exc
        return self


class SellRule(BaseModel):
    symbol: str
    condition: ConditionConfig


class BuyQueueEntry(BaseModel):
    symbol: str
    priority: int = Field(default=1, ge=1)
    condition: ConditionConfig


class RulesConfig(BaseModel):
    sell_rules: list[SellRule] = Field(default_factory=list)
    buy_queue: list[BuyQueueEntry] = Field(default_factory=list)
