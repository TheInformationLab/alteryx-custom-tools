"""Type mapping between PyYXDBReader values and pyarrow."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pytest
from ayx_plugins import yxdb_types as t
from ayx_python_sdk.core.field import Field, FieldType
from fakes import meta

# Shapes taken from read_records on a Designer 2026.4 file (row 3 is all null).
TYPES_META = [
    meta("id", "byte", 1),
    meta("b64", "blob", 2147483647, 0),
    meta("f_bool", "bool", 1, 0),
    meta("f_byte", "byte", 1),
    meta("f_int16", "int16", 2),
    meta("f_int32", "int32", 4),
    meta("f_int64", "int64", 8),
    meta("f_fixed", "fixeddecimal", 19, 6),
    meta("f_float", "float", 4),
    meta("f_double", "double", 8),
    meta("f_string", "string", 10),
    meta("f_wstring", "wstring", 10),
    meta("f_vstring", "v_string", 255),
    meta("f_vwstring", "v_wstring", 255),
    meta("f_date", "date", 10),
    meta("f_time", "time", 8),
    meta("f_datetime", "datetime", 19),
    meta("f_spatial", "spatialobj", 2147483647, 0),
]
POINT = '{ "type": "Point", "coordinates": [ -0.127800, 52.507400 ] }'
ROWS = [
    [
        1,
        bytearray(b"hello"),
        True,
        100,
        -1000,
        -2147483001,
        1234567890123,
        12345.678901,
        1.5,
        3.141592653589793,
        "abc1",
        "héllo €1",
        "plain 1",
        "日本語 ünïcode 1",
        "2026-12-01",
        "13:45:31",
        "2026-12-01 13:45:31",
        POINT,
    ],
    [3, bytearray(b"hello")] + [None] * 16,
]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (FieldType.v_wstring, "v_wstring"),
        (15, "datetime"),
        ("15", "datetime"),
        ("V_WString", "v_wstring"),
        (b"5", "int64"),
        (SimpleNamespace(name="blob"), "blob"),
    ],
)
def test_type_name_accepts_enums_codes_and_names(value, expected):
    assert t.type_name(value) == expected


def test_type_name_rejects_unknown():
    with pytest.raises(t.YxdbTypeError):
        t.type_name("varchar")


@pytest.mark.parametrize("ft", list(FieldType))
def test_arrow_field_uses_sdk_convention_for_every_type(ft):
    field = t.arrow_field({"name": "x", "type": ft, "size": 8, "scale": 2})
    assert field.type == Field("x", ft).arrow_type()
    assert field.metadata[b"ayx.type"] == str(ft.value).encode()


def test_arrow_field_spatial_as_text():
    field = t.arrow_field(meta("g", "spatialobj", 2147483647), spatial_as_text=True)
    assert field.metadata[b"ayx.type"] == str(FieldType.v_wstring.value).encode()


def test_rows_to_table_maps_every_type_and_null():
    table = t.rows_to_table(TYPES_META, ROWS)
    first = {name: table.column(name)[0].as_py() for name in table.column_names}
    assert first["b64"] == b"hello"
    assert first["f_fixed"] == Decimal("12345.678901")
    assert first["f_date"] == dt.date(2026, 12, 1)
    assert first["f_time"] == dt.time(13, 45, 31)
    assert table.column("f_datetime").cast(pa.int64())[0].as_py() == 1796132731000
    assert first["f_spatial"] == POINT
    assert table.schema.field("f_float").type == pa.float32()
    assert all(table.column(n)[1].as_py() is None for n in table.column_names[2:])


def test_columns_and_rows_paths_agree():
    columns = [[row[i] for row in ROWS] for i in range(len(TYPES_META))]
    columns[7] = [12345.678901, float("nan")]  # bulk reads carry null FixedDecimal as NaN
    assert t.columns_to_table(TYPES_META, columns).equals(t.rows_to_table(TYPES_META, ROWS), check_metadata=True)


def test_column_to_arrow_accepts_temporal_objects():
    assert t.column_to_arrow("time", [dt.timedelta(seconds=49531)])[0].as_py() == dt.time(13, 45, 31)
    assert t.column_to_arrow("date", [dt.date(2026, 1, 2)])[0].as_py() == dt.date(2026, 1, 2)
    stamp = t.column_to_arrow("datetime", [dt.datetime(1970, 1, 1, 0, 0, 1)])
    assert stamp.cast(pa.int64())[0].as_py() == 1000


def struct(array=None, mask=None, lst=None):
    return SimpleNamespace(
        is_numpy=array is not None,
        numpy_array=array,
        list_data=lst,
        has_missing_mask=mask is not None,
        missing_mask=mask,
    )


@pytest.mark.parametrize(
    ("s", "expected"),
    [
        (struct(np.array([5, 0], dtype=np.int32), np.array([False, True])), [5, None]),
        (struct(np.array([1.5, np.nan])), [1.5, None]),
        (struct(np.array(["2026-12-01", "NaT"], dtype="datetime64[D]")), [dt.date(2026, 12, 1), None]),
        (struct(np.array([49531, "NaT"], dtype="timedelta64[s]")), [dt.timedelta(seconds=49531), None]),
        (struct(lst=["a", None]), ["a", None]),
    ],
)
def test_normalise_struct_handles_each_null_encoding(s, expected):
    assert t.normalise_struct(s) == expected


def ayx_field(name, ft, size=0, scale=0, arrow_type=None):
    return Field(name, ft, size=size, scale=scale).to_arrow().with_type(arrow_type or Field(name, ft).arrow_type())


def test_write_field_prefers_sdk_metadata():
    wf = t.write_field(ayx_field("a", FieldType.string, size=10))
    assert (wf.type, wf.size) == ("string", 10)


@pytest.mark.parametrize(
    ("arrow_type", "expected"),
    [
        (pa.bool_(), "bool"),
        (pa.uint8(), "byte"),
        (pa.int8(), "int16"),
        (pa.int32(), "int32"),
        (pa.uint64(), "int64"),
        (pa.float32(), "float"),
        (pa.float64(), "double"),
        (pa.date32(), "date"),
        (pa.date64(), "datetime"),
        (pa.timestamp("ms"), "datetime"),
        (pa.time64("us"), "time"),
        (pa.large_string(), "v_wstring"),
        (pa.binary(), "blob"),
    ],
)
def test_write_field_infers_type_without_metadata(arrow_type, expected):
    wf = t.write_field(pa.field("a", arrow_type))
    assert wf.type == expected
    assert wf.size == t.DEFAULT_SIZES[expected]


def test_write_field_decimal_without_metadata_uses_precision():
    assert t.write_field(pa.field("d", pa.decimal128(18, 4))) == t.WriteField("d", "fixeddecimal", 20, 4)


def test_write_field_rejects_unmappable_type():
    with pytest.raises(t.YxdbTypeError):
        t.write_field(pa.field("l", pa.list_(pa.int32())))


def wf(ft, size=8, scale=0):
    return t.WriteField("x", ft, size, scale)


@pytest.mark.parametrize(
    ("ft", "values", "arrow_type", "dtype"),
    [
        ("bool", [True, None], pa.bool_(), "bool"),
        ("byte", [200, None], pa.int64(), "uint8"),
        ("int16", [-5, None], pa.int64(), "int16"),
        ("int32", [7, None], pa.int32(), "int32"),
        ("int64", [2**62, None], pa.int64(), "int64"),
    ],
)
def test_payload_masked_numeric_types(ft, values, arrow_type, dtype):
    payload = t.column_payload(wf(ft), pa.array(values, arrow_type))
    assert payload.is_numpy and str(payload.numpy_array.dtype) == dtype
    assert payload.missing_mask.tolist() == [False, True]


@pytest.mark.parametrize("ft", ["float", "double", "fixeddecimal"])
def test_payload_floats_use_float64_and_nan_for_null(ft):
    payload = t.column_payload(wf(ft, 19, 6), pa.array([1.25, None], pa.float32()))
    assert payload.numpy_array.dtype == np.float64 and payload.missing_mask is None
    assert np.isnan(payload.numpy_array[1])


def test_payload_fixed_decimal_from_decimal_array():
    payload = t.column_payload(wf("fixeddecimal", 19, 6), pa.array([Decimal("12.5")], pa.decimal256(76, 36)))
    assert payload.numpy_array.tolist() == [12.5]


def test_payload_fixed_decimal_overflow_is_an_error_not_a_null():
    with pytest.raises(t.YxdbTypeError, match="does not fit"):
        t.column_payload(wf("fixeddecimal", 19, 6), pa.array([1234567890123.5]))


def test_payload_integer_overflow_is_an_error():
    with pytest.raises(t.YxdbTypeError, match="not in range"):
        t.column_payload(wf("int16"), pa.array([70000]))


def test_payload_temporal_types_use_exact_dtypes_and_nat():
    date = t.column_payload(wf("date"), pa.array([dt.date(2026, 12, 1), None]))
    assert date.numpy_array.dtype == "datetime64[D]" and np.isnat(date.numpy_array[1])
    time = t.column_payload(wf("time"), pa.array([dt.time(13, 45, 31), None], pa.time64("us")))
    assert time.numpy_array.tolist()[0] == dt.timedelta(seconds=49531) and np.isnat(time.numpy_array[1])
    stamp = t.column_payload(wf("datetime"), pa.array([1796132731000, None], pa.date64()))
    assert stamp.numpy_array.dtype == "datetime64[s]"
    assert stamp.numpy_array[0] == np.datetime64("2026-12-01T13:45:31")


def test_payload_datetime_from_timestamp_units():
    for unit, value in (("s", 10), ("ms", 10_000), ("us", 10_000_000), ("ns", 10_000_000_000)):
        payload = t.column_payload(wf("datetime"), pa.array([value], pa.timestamp(unit)))
        assert payload.numpy_array[0] == np.datetime64(10, "s")


def test_payload_subsecond_datetime_is_an_error():
    with pytest.raises(t.YxdbTypeError, match="sub-second"):
        t.column_payload(wf("datetime"), pa.array([1500], pa.timestamp("ms")))


def test_payload_list_types():
    assert t.column_payload(wf("v_wstring"), pa.array(["a", None])).list_data == ["a", None]
    blob = t.column_payload(wf("blob"), pa.chunked_array([pa.array([b"x", None])]))
    assert blob.list_data == [b"x", None] and not blob.is_numpy
    geo = t.column_payload(wf("spatialobj"), pa.array([POINT, None]))
    assert geo.list_data == [POINT, None]


def test_payload_spatial_rejects_wkt_that_would_become_null():
    with pytest.raises(t.YxdbTypeError, match="GeoJSON"):
        t.column_payload(wf("spatialobj"), pa.array(["POINT (1 2)"]))


def test_payload_rejects_unknown_type():
    with pytest.raises(t.YxdbTypeError):
        t.column_payload(wf("unknown"), pa.array([1]))


def test_precision_warnings_flag_wide_fixed_decimals_only():
    warnings = t.precision_warnings([("a", "fixeddecimal", 19), ("b", "fixeddecimal", 12), ("c", "double", 8)])
    assert len(warnings) == 1 and "a" in warnings[0]
