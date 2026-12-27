"""Fórmulas de los campos calculados (dialecto `suno/form@2`, ADR-0053).

Una fórmula es un **árbol de datos**, no texto que se ejecute: números, valores de
otros campos y las cuatro operaciones. Se evalúa igual en el teléfono, en la web y
aquí: los tres usan coma flotante de 64 bits y el mismo redondeo, y los casos de
`openapi/fixtures/forms_parity.json` lo comprueban.

La evaluación es **total**: sin dato, dividiendo entre cero o fuera de rango el
resultado es `None` ("sin calcular"), nunca una excepción.
"""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from suno.forms.visibility import FieldKey

MAX_FORMULA_DEPTH = 8
MAX_ARGS = 16
#: Por encima, la coma flotante ya no guarda los centavos.
MAX_RESULT = 1e15

LookupProperty = Literal["code", "name", "unit", "quantity", "unit_price"]


class _Node(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NumberNode(_Node):
    op: Literal["value"]
    value: Annotated[float, Field(allow_inf_nan=False, ge=-MAX_RESULT, le=MAX_RESULT)]


class FieldNode(_Node):
    """El valor de otro campo; `property`, si ese campo es una lista del proyecto."""

    op: Literal["field"]
    field: FieldKey
    property: LookupProperty | None = None


class OperationNode(_Node):
    """`sub` y `div` van de izquierda a derecha: `[a, b, c]` es `(a - b) - c`."""

    op: Literal["add", "sub", "mul", "div"]
    args: list[Formula] = Field(min_length=2, max_length=MAX_ARGS)


Formula = Annotated[NumberNode | FieldNode | OperationNode, Field(discriminator="op")]
OperationNode.model_rebuild()


def formula_depth(node: Formula) -> int:
    if isinstance(node, OperationNode):
        return 1 + max(formula_depth(arg) for arg in node.args)
    return 1


def formula_fields(node: Formula) -> list[FieldNode]:
    if isinstance(node, OperationNode):
        return [leaf for arg in node.args for leaf in formula_fields(arg)]
    return [node] if isinstance(node, FieldNode) else []


def read_value(answers: dict[str, Any], key: str, prop: str | None) -> Any:
    """La respuesta de `key`, o uno de los datos del elemento elegido."""
    value = answers.get(key)
    if prop is None:
        return value
    return value.get(prop) if isinstance(value, dict) else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not -MAX_RESULT <= value <= MAX_RESULT:  # también descarta NaN e infinitos
        return None
    return float(value)


def _evaluate(node: Formula, answers: dict[str, Any]) -> float | None:
    if isinstance(node, NumberNode):
        return node.value
    if isinstance(node, FieldNode):
        return _number(read_value(answers, node.field, node.property))
    result = _evaluate(node.args[0], answers)
    for arg in node.args[1:]:
        operand = _evaluate(arg, answers)
        if result is None or operand is None:
            return None
        if node.op == "add":
            result += operand
        elif node.op == "sub":
            result -= operand
        elif node.op == "mul":
            result *= operand
        elif operand == 0:
            return None
        else:
            result /= operand
    return result


def calculate(node: Formula, answers: dict[str, Any], decimals: int) -> float | None:
    """El resultado redondeado a `decimals` (la mitad se aleja del cero)."""
    result = _evaluate(node, answers)
    if result is None or not math.isfinite(result) or abs(result) > MAX_RESULT:
        return None
    scale = 10.0**decimals
    # El factor compensa que 1.005 se guarde como 1.00499999999999989.
    rounded = math.floor(abs(result) * scale * (1 + 1e-15) + 0.5) / scale
    return -rounded if result < 0 and rounded else rounded


def same_result(answer: float, expected: float, decimals: int) -> bool:
    """¿Es `answer` ese resultado? Con margen de medio decimal."""
    return abs(answer - expected) <= 0.5 / 10.0**decimals + abs(expected) * 1e-12
