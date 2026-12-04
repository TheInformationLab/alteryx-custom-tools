"""Map YXDB field types to and from pyarrow, following the ayx-python-sdk conventions.

Read direction: ``PyYXDBReader`` hands back Python rows (``read_records``) or one
``Numpy_Struct`` per column (``read_nparrays``). Both are normalised to plain Python
lists with ``None`` for null, then turned into pyarrow arrays whose field metadata is
built by the SDK's own ``Field.to_arrow()``.

Write direction: an incoming pyarrow column is converted to the exact payload
``write_nparrays`` accepts. The module does not validate its input. It writes nulls,
garbage or crashes the process on the wrong dtype, so every check happens here first.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import numpy as np
import pyarrow as pa
from ayx_python_sdk.core.field import Field, FieldType

TYPE_NAMES: tuple[str, ...] = tuple(ft.name for ft in FieldType)
INTEGER_TYPES = {"byte": np.uint8, "int16": np.int16, "int32": np.int32, "int64": np.int64}
FLOAT_TYPES = ("float", "double", "fixeddecimal")
STRING_TYPES = ("string", "wstring", "v_string", "v_wstring")
LIST_TYPES = (*STRING_TYPES, "blob", "spatialobj")
TEMPORAL_TYPES = ("date", "time", "datetime")

MAX_SIZE = 2147483647
V_WSTRING_MAX = 1073741823
DEFAULT_SIZES = {
    "bool": 1,
    "byte": 1,
    "int16": 2,
    "int32": 4,
    "int64": 8,
    "float": 4,
    "double": 8,
    "string": 255,
    "wstring": 255,
    "v_string": MAX_SIZE,
    "v_wstring": V_WSTRING_MAX,
    "date": 10,
    "time": 8,
    "datetime": 19,
    "blob": MAX_SIZE,
    "spatialobj": MAX_SIZE,
}
MS_PER_SECOND = 1000
FLOAT64_SAFE_DIGITS = 15
EPOCH = dt.datetime(1970, 1, 1)
EPOCH_DATE = dt.date(1970, 1, 1)


class YxdbTypeError(ValueError):
    """A value or field cannot be represented exactly in YXDB."""


def type_name(value: Any) -> str:
    """Return the canonical YXDB type name for an enum, int code or string."""
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    name = getattr(value, "name", None)
    if isinstance(name, str) and name in TYPE_NAMES:
        return name
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return FieldType(int(value)).name
    if isinstance(value, str) and value.lower() in TYPE_NAMES:
        return value.lower()
    raise YxdbTypeError(f"Unknown YXDB field type: {value!r}")


def precision_warnings(fields: Sequence[tuple[str, Any, int]]) -> list[str]:
    """Warn about FixedDecimal fields wider than float64 can carry exactly.

    ``PyYXDBReader`` moves FixedDecimal values as float64 in both directions, so a
    field with more than 15 significant digits can change silently.
    ``fields`` holds (name, type, size) tuples.
    """
    return [
        f"FixedDecimal field {name} (size {size}) passes through float64 in PyYXDBReader; "
        f"values over {FLOAT64_SAFE_DIGITS} significant digits can change"
        for name, ftype, size in fields
        if type_name(ftype) == "fixeddecimal" and int(size) - 1 > FLOAT64_SAFE_DIGITS
    ]


# --- read direction ---------------------------------------------------------


def arrow_field(meta: dict, spatial_as_text: bool = False) -> pa.Field:
    """Build the SDK-convention arrow field for one YXDB field's metadata."""
    name = type_name(meta["type"])
    size = int(meta.get("size") or 0)
    scale = max(int(meta.get("scale") or 0), 0)
    if name == "spatialobj" and spatial_as_text:
        name, size = "v_wstring", V_WSTRING_MAX
    field = Field(
        meta["name"],
        FieldType[name],
        size=size,
        scale=scale,
        source=meta.get("source") or None,
        description=meta.get("description") or None,
    )
    return field.to_arrow()


def _parse_date(value: Any) -> dt.date:
    return value if isinstance(value, dt.date) else dt.date.fromisoformat(value)


def _parse_time(value: Any) -> dt.time:
    if isinstance(value, dt.time):
        return value
    if isinstance(value, dt.timedelta):
        return (dt.datetime.min + value).time()
    return dt.time.fromisoformat(value)


def _datetime_ms(value: Any) -> int:
    if not isinstance(value, dt.datetime):
        value = dt.datetime.fromisoformat(value)
    delta = value.replace(tzinfo=None) - EPOCH
    return (delta.days * 86400 + delta.seconds) * MS_PER_SECOND + delta.microseconds // 1000


def _decimal(value: float, scale: int) -> Decimal:
    return Decimal(f"{value:.{scale}f}")


def column_to_arrow(name: str, values: Sequence[Any], scale: int = 0) -> pa.Array:
    """Convert one column of normalised Python values (None = null) to arrow."""
    arrow_type = Field("x", FieldType[name], scale=scale).arrow_type()

    def keep(convert):
        return [None if v is None else convert(v) for v in values]

    if name == "fixeddecimal":
        return pa.array(keep(lambda v: _decimal(v, max(scale, 0))), arrow_type)
    if name == "blob":
        return pa.array(keep(bytes), arrow_type)
    if name == "date":
        return pa.array(keep(_parse_date), arrow_type)
    if name == "time":
        return pa.array(keep(_parse_time), arrow_type)
    if name == "datetime":
        return pa.array(keep(_datetime_ms), arrow_type)
    return pa.array(list(values), arrow_type)


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def normalise_struct(struct: Any) -> list[Any]:
    """Turn one ``read_nparrays`` column into a Python list with None for null.

    Nulls arrive as a missing mask (integers, bool), NaN (float, double, fixeddecimal),
    NaT (date, time, datetime) or None (list columns).
    """
    if not struct.is_numpy:
        return list(struct.list_data)
    array = struct.numpy_array
    values = array.tolist()
    nulls = np.zeros(len(values), dtype=bool)
    if array.dtype.kind in "mM":
        nulls |= np.isnat(array)
    if struct.has_missing_mask and struct.missing_mask is not None:
        nulls |= np.asarray(struct.missing_mask, dtype=bool)
    return [None if null or _is_missing(v) else v for v, null in zip(values, nulls, strict=True)]


def rows_to_table(metas: Sequence[dict], rows: Sequence[Sequence[Any]], spatial_as_text: bool = False) -> pa.Table:
    """Build an arrow table from ``read_records`` rows."""
    columns = [[row[i] for row in rows] for i in range(len(metas))]
    return columns_to_table(metas, columns, spatial_as_text)


def columns_to_table(
    metas: Sequence[dict], columns: Sequence[Sequence[Any]], spatial_as_text: bool = False
) -> pa.Table:
    """Build an arrow table from normalised Python columns."""
    fields, arrays = [], []
    for meta, values in zip(metas, columns, strict=True):
        name = type_name(meta["type"])
        if name in FLOAT_TYPES:
            values = [None if _is_missing(v) else v for v in values]
        field = arrow_field(meta, spatial_as_text)
        out_name = "v_wstring" if (name == "spatialobj" and spatial_as_text) else name
        arrays.append(column_to_arrow(out_name, values, max(int(meta.get("scale") or 0), 0)))
        fields.append(field)
    return pa.Table.from_arrays(arrays, schema=pa.schema(fields))


# --- write direction --------------------------------------------------------


@dataclass(frozen=True)
class WriteField:
    """YXDB metadata for one output field."""

    name: str
    type: str
    size: int
    scale: int


@dataclass(frozen=True)
class ColumnPayload:
    """Exactly what one ``Numpy_Struct`` passed to ``write_nparrays`` holds."""

    is_numpy: bool
    numpy_array: np.ndarray | None
    list_data: list
    missing_mask: np.ndarray | None

    def __len__(self) -> int:
        return len(self.numpy_array) if self.is_numpy else len(self.list_data)


def _infer_type(arrow_type: pa.DataType) -> str:
    checks = (
        (pa.types.is_boolean, "bool"),
        (pa.types.is_uint8, "byte"),
        (pa.types.is_int8, "int16"),
        (pa.types.is_int16, "int16"),
        (pa.types.is_uint16, "int32"),
        (pa.types.is_int32, "int32"),
        (pa.types.is_integer, "int64"),
        (pa.types.is_float32, "float"),
        (pa.types.is_floating, "double"),
        (pa.types.is_decimal, "fixeddecimal"),
        (pa.types.is_date32, "date"),
        (pa.types.is_date64, "datetime"),
        (pa.types.is_timestamp, "datetime"),
        (pa.types.is_time, "time"),
        (lambda t: pa.types.is_string(t) or pa.types.is_large_string(t), "v_wstring"),
        (lambda t: pa.types.is_binary(t) or pa.types.is_large_binary(t), "blob"),
    )
    for check, name in checks:
        if check(arrow_type):
            return name
    raise YxdbTypeError(f"No YXDB type for arrow type {arrow_type}")


def write_field(field: pa.Field) -> WriteField:
    """Derive YXDB metadata from an arrow field, preferring the SDK ``ayx.*`` metadata."""
    meta = {k.decode("utf-8"): v.decode("utf-8") for k, v in (field.metadata or {}).items()}
    raw_type = meta.get("ayx.type")
    name = type_name(raw_type) if raw_type else _infer_type(field.type)
    size = int(meta["ayx.size"]) if meta.get("ayx.size") else 0
    scale = int(meta["ayx.scale"]) if meta.get("ayx.scale") else 0
    if name == "fixeddecimal" and pa.types.is_decimal(field.type) and not size:
        size, scale = field.type.precision + 2, field.type.scale
    return WriteField(field.name, name, size or DEFAULT_SIZES.get(name, MAX_SIZE), scale)


def _nulls(column: pa.Array) -> np.ndarray:
    return np.asarray(column.is_null(), dtype=bool)


def _whole_units(column: pa.Array, unit_per_second: int, label: str, name: str) -> np.ndarray:
    raw = np.asarray(column.cast(pa.int64()).fill_null(0), dtype=np.int64)
    if np.any(raw % unit_per_second):
        raise YxdbTypeError(f"Field {name}: {label} has sub-second values; YXDB stores whole seconds")
    return raw // unit_per_second


def _units_per_second(arrow_type: pa.DataType) -> int:
    if pa.types.is_date64(arrow_type):
        return MS_PER_SECOND
    return {"s": 1, "ms": 1000, "us": 1_000_000, "ns": 1_000_000_000}[arrow_type.unit]


def _temporal_payload(field: WriteField, column: pa.Array) -> ColumnPayload:
    nulls = _nulls(column)
    if field.type == "date":
        days = np.asarray(column.cast(pa.date32()).cast(pa.int32()).fill_null(0), dtype=np.int64)
        array = days.astype("datetime64[D]")
    elif field.type == "time":
        seconds = _whole_units(column, _units_per_second(column.type), "time", field.name)
        array = seconds.astype("timedelta64[s]")
    else:
        seconds = _whole_units(column, _units_per_second(column.type), "datetime", field.name)
        array = seconds.astype("datetime64[s]")
    unit = np.datetime_data(array.dtype)[0]
    array[nulls] = np.datetime64("NaT", unit) if array.dtype.kind == "M" else np.timedelta64("NaT", unit)
    return ColumnPayload(True, array, [], None)


def _check_fixed_decimal(field: WriteField, values: np.ndarray) -> None:
    for value in values[~np.isnan(values)]:
        if len(f"{value:.{field.scale}f}") > field.size:
            raise YxdbTypeError(
                f"Field {field.name}: {value} does not fit FixedDecimal {field.size}.{field.scale}; "
                "PyYXDBReader would write null"
            )


def _list_payload(field: WriteField, column: pa.Array) -> ColumnPayload:
    values = column.to_pylist()
    if field.type == "spatialobj":
        bad = next((v for v in values if v is not None and not str(v).lstrip().startswith("{")), None)
        if bad is not None:
            raise YxdbTypeError(
                f"Field {field.name}: spatial values must be GeoJSON; got {str(bad)[:40]!r}. "
                "PyYXDBReader writes other formats as null"
            )
    if field.type == "blob":
        values = [None if v is None else bytes(v) for v in values]
    return ColumnPayload(False, None, values, None)


def column_payload(field: WriteField, column: pa.Array | pa.ChunkedArray) -> ColumnPayload:
    """Convert one arrow column to the exact ``write_nparrays`` payload for its YXDB type."""
    if isinstance(column, pa.ChunkedArray):
        column = column.combine_chunks()
    if field.type in LIST_TYPES:
        return _list_payload(field, column)
    if field.type in TEMPORAL_TYPES:
        return _temporal_payload(field, column)
    nulls = _nulls(column)
    if field.type == "bool":
        values = np.asarray(column.cast(pa.bool_()).fill_null(False), dtype=np.bool_)
        return ColumnPayload(True, values, [], nulls)
    if field.type in INTEGER_TYPES:
        dtype = INTEGER_TYPES[field.type]
        try:
            cast = column.cast(pa.from_numpy_dtype(dtype))
        except pa.ArrowInvalid as exc:
            raise YxdbTypeError(f"Field {field.name}: {exc}") from exc
        return ColumnPayload(True, np.asarray(cast.fill_null(0), dtype=dtype), [], nulls)
    if field.type in FLOAT_TYPES:
        values = np.asarray(column.cast(pa.float64()).fill_null(math.nan), dtype=np.float64)
        if field.type == "fixeddecimal":
            _check_fixed_decimal(field, values)
        return ColumnPayload(True, values, [], None)
    raise YxdbTypeError(f"Field {field.name}: unsupported YXDB type {field.type}")
