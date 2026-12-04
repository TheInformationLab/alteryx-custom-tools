"""Generate the S4 fixture and test workflows (.yxmd).

Every path is supplied at generation time, so generated workflows hold local absolute
paths and belong in the gitignored ``out/`` folder only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

PROBE_PLUGIN = "TilYxdbProbe_1_0"
SDK_VERSION = "2.6.1"
BASE_ENGINE = "AlteryxBasePluginsEngine.dll"
YXDB_FORMAT = "19"
CSV_FORMAT = "0"

NULL_IF = "IIF([id]=3, Null(), {expr})"
TYPE_FORMULAS = [
    ("f_bool", "Bool", "1", "[id]=1"),
    ("f_byte", "Byte", "1", "[id]*100"),
    ("f_int16", "Int16", "2", "-[id]*1000"),
    ("f_int32", "Int32", "4", "-2147483000 - [id]"),
    ("f_int64", "Int64", "8", "1234567890123 * [id]"),
    ("f_fixed", "FixedDecimal", "19.6", "12345.678901 * [id]"),
    ("f_float", "Float", "4", "1.5 * [id]"),
    ("f_double", "Double", "8", "3.141592653589793 * [id]"),
    ("f_string", "String", "10", '"abc" + ToString([id])'),
    ("f_wstring", "WString", "10", '"héllo €" + ToString([id])'),
    ("f_vstring", "V_String", "255", '"plain " + ToString([id])'),
    ("f_vwstring", "V_WString", "255", '"日本語 ünïcode " + ToString([id])'),
    ("f_date", "Date", "10", '"2026-12-0" + ToString([id])'),
    ("f_time", "Time", "8", '"13:45:3" + ToString([id])'),
    ("f_datetime", "DateTime", "19", '"2026-12-01 13:45:3" + ToString([id])'),
    ("f_spatial", "SpatialObj", "536870911", "ST_CreatePoint(-0.1278, 51.5074 + [id])"),
]
# Informational limits: values PyYXDBReader is expected to struggle with. The edge
# fixture also holds e_fixed_big, converted from text by a Select so Designer stores
# all 18 significant digits (a formula literal would pass through a double first).
EDGE_FIXED_TEXT = "123456789012.345678"
EDGE_FORMULAS = [
    ("e_int64_max", "Int64", "8", "9223372036854775807"),
    ("e_empty", "V_WString", "10", '""'),
    ("e_long", "V_WString", "200000", 'PadLeft("", 100000, "x")'),
    (
        "e_line",
        "SpatialObj",
        "536870911",
        "ST_CreateLine(ST_CreatePoint(-0.1278, 51.5074), ST_CreatePoint(-2.2426, 53.4808))",
    ),
    ("e_double_tiny", "Double", "8", "1.0E-300"),
]
LARGE_FORMULAS = [
    ("d", "Double", "8", "[n] / 7"),
    ("s", "V_WString", "64", '"row " + ToString([n])'),
    ("dt", "DateTime", "19", 'DateTimeAdd("2026-01-01 00:00:00", [n], "seconds")'),
    ("flag", "Bool", "1", "Mod([n], 2) = 0"),
]


@dataclass
class Workflow:
    """XML builder that tracks tool IDs and labels for the runner."""

    amp: bool
    nodes: list[str] = field(default_factory=list)
    connections: list[str] = field(default_factory=list)
    labels: dict[int, str] = field(default_factory=dict)

    def _node(self, plugin: str, config: str, engine: str, label: str, extra: str = "") -> int:
        tool_id = len(self.nodes) + 1
        self.labels[tool_id] = label
        x, y = 80 + 120 * (tool_id % 8), 80 + 90 * (tool_id // 8)
        self.nodes.append(
            f'    <Node ToolID="{tool_id}">\n'
            f'      <GuiSettings Plugin="{plugin}"><Position x="{x}" y="{y}" /></GuiSettings>\n'
            f"      <Properties><Configuration>{config}</Configuration>"
            f'<Annotation DisplayMode="0"><Name>{escape(label)}</Name></Annotation>{extra}</Properties>\n'
            f"      {engine}\n    </Node>\n"
        )
        return tool_id

    def _base(self, name: str, config: str, entry: str, label: str) -> int:
        engine = f'<EngineSettings EngineDll="{BASE_ENGINE}" EngineDllEntryPoint="{entry}" />'
        return self._node(f"AlteryxBasePluginsGui.{name}", config, engine, label)

    def connect(self, origin: int, dest: int, origin_anchor: str = "Output", dest_anchor: str = "Input") -> None:
        self.connections.append(
            f'    <Connection><Origin ToolID="{origin}" Connection="{origin_anchor}" />'
            f'<Destination ToolID="{dest}" Connection="{dest_anchor}" /></Connection>\n'
        )

    def input_data(self, path: Path, label: str) -> int:
        config = (
            f'<Passwords /><File OutputFileName="" RecordLimit="" SearchSubDirs="False" '
            f'FileFormat="{YXDB_FORMAT}">{escape(str(path))}</File><FormatSpecificOptions />'
        )
        return self._base("DbFileInput.DbFileInput", config, "AlteryxDbFileInput", label)

    def output_data(self, source: int, path: Path, label: str, anchor: str = "Output") -> int:
        if path.suffix.lower() == ".csv":
            options = (
                "<LineEndStyle>CRLF</LineEndStyle><Delimeter>,</Delimeter><ForceQuotes>False</ForceQuotes>"
                "<HeaderRow>True</HeaderRow><CodePage>65001</CodePage><WriteBOM>False</WriteBOM>"
            )
            fmt = CSV_FORMAT
        else:
            options, fmt = "<NoSpatialIndex>False</NoSpatialIndex><SaveSource>True</SaveSource>", YXDB_FORMAT
        config = (
            f'<File FileFormat="{fmt}" MaxRecords="">{escape(str(path))}</File><Passwords />'
            f'<FormatSpecificOptions>{options}</FormatSpecificOptions><MultiFile value="False" />'
        )
        tool_id = self._base("DbFileOutput.DbFileOutput", config, "AlteryxDbFileOutput", label)
        self.connect(source, tool_id, anchor)
        return tool_id

    def formula(self, source: int, formulas: list[tuple[str, str, str, str]], label: str) -> int:
        items = "".join(
            f'<FormulaField expression={quoteattr(expr)} field="{n}" size="{s}" type="{t}" />'
            for n, t, s, expr in formulas
        )
        tool_id = self._base("Formula.Formula", f"<FormulaFields>{items}</FormulaFields>", "AlteryxFormula", label)
        self.connect(source, tool_id)
        return tool_id

    def select(self, source: int, keep: list[str] | None, drop: list[str], label: str, anchor: str = "Output") -> int:
        rows = "".join(f'<SelectField field="{escape(n)}" selected="True" />' for n in keep or [])
        rows += "".join(f'<SelectField field="{escape(n)}" selected="False" />' for n in drop)
        rows += f'<SelectField field="*Unknown" selected="{"False" if keep else "True"}" />'
        config = f'<OrderChanged value="False" /><CommaDecimal value="False" /><SelectFields>{rows}</SelectFields>'
        tool_id = self._base("AlteryxSelect.AlteryxSelect", config, "AlteryxSelect", label)
        self.connect(source, tool_id, anchor)
        return tool_id

    def retype(self, source: int, name: str, type_: str, size: str, label: str) -> int:
        """Select that changes one field's type (string to FixedDecimal converts exactly)."""
        rows = f'<SelectField field="{escape(name)}" selected="True" type="{type_}" size="{size}" />'
        rows += '<SelectField field="*Unknown" selected="True" />'
        config = f'<OrderChanged value="False" /><CommaDecimal value="False" /><SelectFields>{rows}</SelectFields>'
        tool_id = self._base("AlteryxSelect.AlteryxSelect", config, "AlteryxSelect", label)
        self.connect(source, tool_id)
        return tool_id

    def field_info(self, source: int, label: str, anchor: str = "Output") -> int:
        tool_id = self._base("FieldInfo.FieldInfo", "", "AlteryxFieldInfo", label)
        self.connect(source, tool_id, anchor)
        return tool_id

    def expect_equal(self, expected: tuple[int, str], actual: tuple[int, str], label: str) -> int:
        tool_id = self._base("ExpectEqual.ExpectEqual", "", "AlteryxExpectEqual", label)
        self.connect(expected[0], tool_id, expected[1], "Expected")
        self.connect(actual[0], tool_id, actual[1], "Actual")
        return tool_id

    def probe(self, config: dict[str, str], label: str) -> int:
        body = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in config.items())
        sdk = (
            f'<SdkSettings Manifest="True" Language="Python" PluginDir="{PROBE_PLUGIN}" Transport="arrow">'
            f'<CustomParameters><Version Value="{SDK_VERSION}" /><ToolVersion Value="1.0" />'
            '<WritesOutputData Value="true" /></CustomParameters>'
            "<InputConnections>"
            '<Connection AllowMultiple="False" Label="I" Name="Input" Optional="True" Type="Connection" />'
            "</InputConnections><OutputConnections>"
            '<Connection AllowMultiple="False" Label="O" Name="Output" Optional="False" Type="Connection" />'
            '<Connection AllowMultiple="False" Label="D" Name="Diagnostics" Optional="True" Type="Connection" />'
            "</OutputConnections></SdkSettings>"
        )
        engine = '<EngineSettings EngineDll="SdkEnginePlugin.dll" EngineDllEntryPoint="SdkEnginePlugin" />'
        return self._node(PROBE_PLUGIN, body, engine, label, sdk)

    def compare(self, expected: tuple[int, str], actual: tuple[int, str], fields: tuple[str, ...]) -> None:
        """Whole-stream, metadata (Field Info) and per-field Expect Equal checks."""
        self.expect_equal(expected, actual, "EE all")
        meta = []
        for side in (expected, actual):
            info = self.field_info(side[0], "Field Info", side[1])
            meta.append((self.select(info, None, ["Source", "Description"], "Select meta"), "Output"))
        self.expect_equal(meta[0], meta[1], "EE meta")
        for name in fields:
            pair = [(self.select(s[0], [name], [], f"Select {name}", s[1]), "Output") for s in (expected, actual)]
            self.expect_equal(pair[0], pair[1], f"EE field {name}")

    def xml(self, name: str) -> str:
        return (
            '<?xml version="1.0"?>\n<AlteryxDocument yxmdVer="2022.1">\n  <Nodes>\n'
            + "".join(self.nodes)
            + "  </Nodes>\n  <Connections>\n"
            + "".join(self.connections)
            + "  </Connections>\n  <Properties>\n"
            '    <Memory default="True" /><GlobalRecordLimit value="0" /><TempFiles default="True" />\n'
            '    <Annotation on="True" includeToolName="False" /><ConvErrorLimit value="10" />\n'
            '    <ConvErrorLimit_Stop value="False" /><CancelOnError value="False" /><DisableBrowse value="True" />\n'
            f'    <EnablePerformanceProfiling value="False" /><RunWithE2 value="{self.amp}" />\n'
            '    <DisableAllOutput value="False" /><ShowAllMacroMessages value="False" />\n'
            f'    <MetaInfo><NameIsFileName value="True" /><Name>{escape(name)}</Name></MetaInfo>\n'
            "  </Properties>\n</AlteryxDocument>\n"
        )


def fixture_workflow(kind: str, amp: bool, target: Path, large_rows: int = 1_000_000) -> Workflow:
    """Designer writes a fixture: 'types', 'edge' or 'large'."""
    wf = Workflow(amp)
    if kind == "large":
        gen = (
            '<UpdateField value="False" /><UpdateField_Name /><CreateField_Name>n</CreateField_Name>'
            "<CreateField_Type>Int64</CreateField_Type><CreateField_Size>8</CreateField_Size>"
            f"<Expression_Init>1</Expression_Init><Expression_Cond>n &lt;= {large_rows}</Expression_Cond>"
            "<Expression_Loop>n + 1</Expression_Loop>"
        )
        source = wf._base("GenerateRows.GenerateRows", gen, "AlteryxGenerateRows", "Generate Rows")
        last = wf.formula(source, LARGE_FORMULAS, "Formula")
    else:
        edge = kind == "edge"
        extra_field = '<Field name="e_fixed_big" />' if edge else ""
        extra_cell = f"<c>{EDGE_FIXED_TEXT}</c>" if edge else ""
        rows = "".join(f"<r><c>{i}</c><c>aGVsbG8=</c>{extra_cell}</r>" for i in (1, 2, 3))
        text = (
            f'<NumRows value="3" /><Fields><Field name="id" /><Field name="b64" />{extra_field}</Fields>'
            f"<Data>{rows}</Data>"
        )
        source = wf._base("TextInput.TextInput", text, "AlteryxTextInput", "Text Input")
        if edge:
            source = wf.retype(source, "e_fixed_big", "FixedDecimal", "19.6", "Select to FixedDecimal")
        formulas = TYPE_FORMULAS if kind == "types" else EDGE_FORMULAS
        formula = wf.formula(source, [(n, t, s, NULL_IF.format(expr=e)) for n, t, s, e in formulas], "Formula")
        blob = '<ToBlob value="True" /><to_Field>b64</to_Field><to_Mode>Base64</to_Mode>'
        last = wf._base("BlobConvert.BlobConvert", blob, "AlteryxBlobConvert", "Blob Convert")
        wf.connect(formula, last)
    wf.output_data(last, target, "Output fixture")
    return wf


def fixture_fields(kind: str) -> tuple[str, ...]:
    """Field names a fixture holds, in order."""
    if kind == "large":
        return ("n", *(n for n, *_ in LARGE_FORMULAS))
    if kind == "types":
        return ("id", "b64", *(n for n, *_ in TYPE_FORMULAS))
    return ("id", "b64", "e_fixed_big", *(n for n, *_ in EDGE_FORMULAS))


def probe_config(mode: str, path: Path, read_method: str = "chunked", chunk_rows: int = 100_000) -> dict[str, str]:
    return {
        "Mode": mode,
        "Path": str(path),
        "ChunkRows": str(chunk_rows),
        "ReadMethod": read_method,
        "Spatial": "spatialobj",
    }


def t1_read_workflow(fixture: Path, result: Path, amp: bool, diag_csv: Path, read_method: str) -> Workflow:
    """T1 step on the engine under test: probe read -> native Output Data."""
    wf = Workflow(amp)
    probe = wf.probe(probe_config("read", fixture, read_method), "Probe read")
    wf.output_data(probe, result, "Save probe output")
    wf.output_data(probe, diag_csv, "Diagnostics CSV", "Diagnostics")
    return wf


def t2_write_workflow(fixture: Path, result: Path, amp: bool, diag_csv: Path) -> Workflow:
    """T2 step on the engine under test: native Input Data -> probe write."""
    wf = Workflow(amp)
    native = wf.input_data(fixture, "Native Input Data")
    probe = wf.probe(probe_config("write", result), "Probe write")
    wf.connect(native, probe)
    wf.output_data(probe, diag_csv, "Diagnostics CSV", "Diagnostics")
    return wf


def verify_workflow(fixture: Path, result: Path, fields: tuple[str, ...]) -> Workflow:
    """Compare a result file with its source fixture. Always AMP: Expect Equal is AMP-only in 2026.4."""
    wf = Workflow(amp=True)
    source = wf.input_data(fixture, "Expected: fixture")
    actual = wf.input_data(result, "Actual: probe result")
    wf.compare((source, "Output"), (actual, "Output"), fields)
    return wf
