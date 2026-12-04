"""Shared contract for every retail data source.

Every adapter returns a DataFrame that matches a `SourceSpec` exactly: same
columns, same order, same dtypes. `validate_frame` is the gate that enforces
it, so a malformed source fails loudly at the edge instead of silently
producing garbage rows in the warehouse.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List

import pandas as pd


class SourceSchemaError(RuntimeError):
    """Raised when a source returns something other than the agreed schema."""


# The only dtype families adapters are allowed to declare.
DTYPE_FAMILIES = {
    "string": "object",
    "float": "float64",
    "int": "Int64",  # pandas nullable int, survives NaN
    "date": "object",
    "timestamp": "datetime64[ns, UTC]",
    "bool": "boolean",
}


@dataclass(frozen=True)
class SourceSpec:
    """Declarative description of one source's output contract."""

    name: str
    columns: Dict[str, str]  # column name -> dtype family
    primary_key: List[str]  # NOT NULL and part of the dedupe key downstream
    bigquery_table: str  # target table inside the retail_raw dataset


def _coerce(series: pd.Series, family: str, column: str) -> pd.Series:
    if family == "string":
        return series.astype("string")
    if family == "float":
        return pd.to_numeric(series, errors="coerce").astype("float64")
    if family == "int":
        return pd.to_numeric(series, errors="coerce").astype("Int64")
    if family == "date":
        return pd.to_datetime(series, errors="coerce").dt.date
    if family == "timestamp":
        return pd.to_datetime(series, errors="coerce", utc=True)
    if family == "bool":
        return series.astype("boolean")
    raise SourceSchemaError(f"{column}: unknown dtype family '{family}'")


def validate_frame(frame: pd.DataFrame, spec: SourceSpec) -> pd.DataFrame:
    """Return a frame that conforms to `spec`, or raise with a precise reason."""
    missing = [c for c in spec.columns if c not in frame.columns]
    if missing:
        raise SourceSchemaError(f"{spec.name}: missing columns {missing}")

    unexpected = [c for c in frame.columns if c not in spec.columns]
    if unexpected:
        raise SourceSchemaError(f"{spec.name}: unexpected columns {unexpected}")

    out = frame[list(spec.columns)].copy()

    for column, family in spec.columns.items():
        coerced = _coerce(out[column], family, column)
        if coerced.isna().all() and len(coerced) > 0 and family != "string":
            raise SourceSchemaError(
                f"{spec.name}.{column}: every value failed to convert to {family}"
            )
        out[column] = coerced

    for key in spec.primary_key:
        nulls = int(out[key].isna().sum())
        if nulls:
            raise SourceSchemaError(
                f"{spec.name}: primary key column '{key}' has {nulls} null value(s)"
            )

    return out


# name -> (spec, fetch callable). Adapters register themselves in __init__.py.
REGISTRY: Dict[str, tuple[SourceSpec, Callable[..., pd.DataFrame]]] = {}


def register(spec: SourceSpec, fetch: Callable[..., pd.DataFrame]) -> None:
    REGISTRY[spec.name] = (spec, fetch)


def get_source(name: str) -> tuple[SourceSpec, Callable[..., pd.DataFrame]]:
    if name not in REGISTRY:
        raise KeyError(
            f"Unknown source '{name}'. Registered: {sorted(REGISTRY)}"
        )
    return REGISTRY[name]
