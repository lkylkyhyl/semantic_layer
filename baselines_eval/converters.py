"""Deterministic, unit-tested converters & SQL packagers across Burr, EvoOntology, and Ossie+EOB.

Design principles (for strict fairness & auditability):
1. Pure mechanical serialization / translation — zero semantic hallucination or external heuristics.
2. Preserves physical table/column bindings, primary keys/URI patterns, joins, WHERE filters,
   inheritance (`extends` <-> `subClassOf`), and derived metrics where present in the source artifact.
3. Every Burr conversion targets Burr's exact `JsonMapping` -> `D2RQMapping` schema;
   every Ossie+EOB conversion targets official Apache Ossie 0.2.0.dev0 + EOB `check_eob.py` schema.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .common import assert_clean_builder_workspace, project_output

# ---------------------------------------------------------------------------
# 1. Pure-Python PostgreSQL DDL parser & Burr zero-leakage lake packager
# ---------------------------------------------------------------------------


@dataclass
class TableDDL:
    name: str
    columns: list[tuple[str, str]] = field(default_factory=list)  # (col_name, sql_type)
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[dict[str, Any]] = field(default_factory=list)  # {cols, ref_table, ref_cols}


def _strip_ident(raw: str) -> str:
    s = raw.strip().strip('"').strip("`").strip("'")
    if "." in s:
        s = s.split(".")[-1].strip('"').strip("`")
    return s


def _split_top_level_commas(body: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_sq = False
    in_dq = False
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "'" and not in_dq:
            in_sq = not in_sq
            buf.append(ch)
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
            buf.append(ch)
        elif not in_sq and not in_dq:
            if ch == "(":
                depth += 1
                buf.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                buf.append(ch)
            elif ch == "," and depth == 0:
                item = "".join(buf).strip()
                if item:
                    parts.append(item)
                buf = []
            else:
                buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def parse_sql_ddl(sql_text: str) -> dict[str, TableDDL]:
    """Parse PostgreSQL CREATE TABLE and ALTER TABLE PK/FK constraints into TableDDL objects."""
    # Remove single-line SQL comments
    cleaned_lines = [ln for ln in sql_text.splitlines() if not ln.lstrip().startswith("--")]
    text = "\n".join(cleaned_lines)

    tables: dict[str, TableDDL] = {}

    # 1. CREATE TABLE [IF NOT EXISTS] [schema.]name ( ... );
    ct_re = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:\"?[\w]+\"?\.)?\"?([\w]+)\"?\s*\(",
        re.IGNORECASE,
    )
    pos = 0
    while True:
        m = ct_re.search(text, pos)
        if not m:
            break
        tname = _strip_ident(m.group(1)).lower()
        # Find matching closing paren
        start = m.end()
        depth = 1
        in_sq = False
        in_dq = False
        idx = start
        while idx < len(text) and depth > 0:
            ch = text[idx]
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif not in_sq and not in_dq:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
            idx += 1
        body = text[start : idx - 1]
        pos = idx

        td = tables.setdefault(tname, TableDDL(name=tname))
        for item in _split_top_level_commas(body):
            item_clean = " ".join(item.split())
            if not item_clean:
                continue
            low = item_clean.lower()
            pk_m = re.match(r"(?:constraint\s+\S+\s+)?primary\s+key\s*\(([^)]+)\)", low)
            if pk_m:
                td.primary_key = [_strip_ident(c).lower() for c in pk_m.group(1).split(",")]
                continue
            fk_m = re.match(
                r"(?:constraint\s+\S+\s+)?foreign\s+key\s*\(([^)]+)\)\s+references\s+([^\s(]+)\s*(?:\(([^)]+)\))?",
                low,
            )
            if fk_m:
                cols = [_strip_ident(c).lower() for c in fk_m.group(1).split(",")]
                rtbl = _strip_ident(fk_m.group(2)).lower()
                rcols = [_strip_ident(c).lower() for c in fk_m.group(3).split(",")] if fk_m.group(3) else []
                td.foreign_keys.append({"cols": cols, "ref_table": rtbl, "ref_cols": rcols})
                continue
            if re.match(r"^(?:constraint|unique|check|exclude)\b", low):
                continue
            col_m = re.match(r'^"?([\w]+)"?\s+(.+)$', item_clean)
            if col_m:
                cname = _strip_ident(col_m.group(1)).lower()
                rest = col_m.group(2)
                ctype = re.split(r"\s+(?:constraint|not\s+null|null|default|primary|references|unique|check|generated|collate)\b", rest, maxsplit=1, flags=re.I)[0]
                if cname not in [c[0] for c in td.columns]:
                    td.columns.append((cname, ctype))
                if re.search(r"\bprimary\s+key\b", rest, re.IGNORECASE):
                    if cname not in td.primary_key:
                        td.primary_key.append(cname)
                ref_m = re.search(r"\breferences\s+([^\s(]+)\s*(?:\(([^)]+)\))?", rest, re.IGNORECASE)
                if ref_m:
                    rtbl = _strip_ident(ref_m.group(1)).lower()
                    rcols = [_strip_ident(c).lower() for c in ref_m.group(2).split(",")] if ref_m.group(2) else []
                    td.foreign_keys.append({"cols": [cname], "ref_table": rtbl, "ref_cols": rcols})

    # 2. ALTER TABLE [ONLY] [schema.]name ADD CONSTRAINT ... PRIMARY KEY / FOREIGN KEY
    text = re.sub(
        r'(ALTER\s+TABLE\s+(?:ONLY\s+)?[^\s;]+\s+)(ADD\s+[^;]+)',
        lambda m: m[1] + re.sub(r",\s*(?=ADD\s+)", lambda _: ";\n" + m[1], m[2], flags=re.I),
        text, flags=re.I,
    )
    alter_pk_re = re.compile(
        r"ALTER\s+TABLE\s+(?:ONLY\s+)?(?:\"?[\w]+\"?\.)?\"?([\w]+)\"?\s+ADD\s+(?:CONSTRAINT\s+\S+\s+)?PRIMARY\s+KEY\s*\(([^)]+)\)",
        re.IGNORECASE,
    )
    for m in alter_pk_re.finditer(text):
        tname = _strip_ident(m.group(1)).lower()
        if tname in tables:
            tables[tname].primary_key = [_strip_ident(c).lower() for c in m.group(2).split(",")]

    alter_fk_re = re.compile(
        r"ALTER\s+TABLE\s+(?:ONLY\s+)?(?:\"?[\w]+\"?\.)?\"?([\w]+)\"?\s+ADD\s+(?:CONSTRAINT\s+\S+\s+)?FOREIGN\s+KEY\s*\(([^)]+)\)\s+REFERENCES\s+([^\s(]+)\s*(?:\(([^)]+)\))?",
        re.IGNORECASE,
    )
    for m in alter_fk_re.finditer(text):
        tname = _strip_ident(m.group(1)).lower()
        if tname in tables:
            cols = [_strip_ident(c).lower() for c in m.group(2).split(",")]
            rtbl = _strip_ident(m.group(3)).lower()
            rcols = [_strip_ident(c).lower() for c in m.group(4).split(",")] if m.group(4) else []
            tables[tname].foreign_keys.append({"cols": cols, "ref_table": rtbl, "ref_cols": rcols})

    return tables


def _ddl_lines(lines):
    """Separate multi-line INSERT and COPY data from DDL, including SQL dumps."""
    in_copy = in_insert = False
    for line in lines:
        if in_copy:
            if line.strip() == r"\.":
                in_copy = False
            continue
        if in_insert or re.match(r"^\s*INSERT\s+INTO\s+", line, re.I):
            in_insert = not line.rstrip().endswith(";")
            continue
        if re.match(r"^\s*COPY\s+.*\s+FROM\s+stdin;", line, re.I):
            in_copy = True
            continue
        if re.match(r"^\s*(?:\\|--|SELECT\s+pg_|(?:CREATE|DROP)\s+DATABASE)", line, re.I):
            continue
        yield line.rstrip()


def _extract_ddl_only_sql(sql_text: str) -> str:
    return "\n".join(_ddl_lines(sql_text.splitlines())).strip() + "\n"


_TABLE = r'(?:"?\w+"?\.)?"?(\w+)"?'
_COPY_FILE = re.compile(r"^\s*\\copy\s+" + _TABLE + r"\s*(?:\(([^)]*)\))?\s+FROM\s+'([^']+)'(.*)", re.I)
_COPY_STDIN = re.compile(r"^\s*COPY\s+" + _TABLE + r"\s*(?:\(([^)]*)\))?\s+FROM\s+stdin;", re.I)
_INSERT = re.compile(r"^\s*INSERT\s+INTO\s+" + _TABLE + r"\s*(?:\(([^)]*)\))?\s*VALUES\s*", re.I)


def _as_cols(raw: str | None, table: TableDDL) -> list[str]:
    names = [c for c, _ in table.columns]
    if not raw:
        return names
    cols = [_strip_ident(c).lower() for c in raw.split(",")]
    if len(set(cols)) != len(cols) or not set(cols).issubset(names):
        raise ValueError(f"Unknown or repeated columns for {table.name}")
    return cols


def _sql_rows(values: str):
    # Single-row inserts dominate NPD. Only split on tuple boundaries outside quotes.
    values = values.strip().removesuffix(";").rstrip()
    groups = _split_top_level_commas(values) if re.search(r"\)\s*,\s*\(", values) else [values]
    for group in groups:
        if not group.startswith("(") or not group.endswith(")"):
            raise ValueError("Malformed INSERT values")
        raw = group[1:-1]
        if re.search(r"'null'|\n", raw, re.I):
            yield [("" if v.upper() == "NULL" else v[1:-1].replace("''", "'") if v.startswith("'") and v.endswith("'") else v)
                   for v in _split_top_level_commas(raw)]
        else:
            yield [("" if v.upper() == "NULL" else v) for v in
                   next(csv.reader([raw], quotechar="'", skipinitialspace=True))]


def export_burr_scenario_lake(
    burr_root: Path,
    sql_rel_path: str,
    out_lake_dir: Path,
    *,
    schema_rel_path: str | None = None,
    max_rows_per_table: int = 5000,
) -> dict[str, TableDDL]:
    """Package only declared tables, with one normalized, bounded CSV per table."""
    from contextlib import ExitStack
    root = burr_root.resolve()
    out_lake_dir = project_output(out_lake_dir)
    def source(rel: str) -> Path:
        path = root / rel
        if path.suffix.lower() != ".sql" or ".." in Path(rel).parts or not path.is_relative_to(root) or path.is_symlink():
            raise PermissionError("Expected a Burr SQL source")
        if not path.resolve().is_relative_to(root):
            raise PermissionError("SQL source outside Burr")
        return path
    sql_path = source(sql_rel_path)
    schema_path = source(schema_rel_path) if schema_rel_path else sql_path
    copies = {}
    with schema_path.open(encoding="utf-8", errors="replace") as src:
        def schema_lines():
            for line in src:
                if line.lstrip().lower().startswith("\\copy"):
                    match = _COPY_FILE.match(line)
                    if match:
                        tbl, cols, filename, options = match.groups()
                        delim = re.search(r"DELIMITER\s+'(.)'", options, re.I)
                        copies[tbl.lower()] = (Path(filename).name, cols, delim[1] if delim else ",")
                yield line
        ddl = "\n".join(_ddl_lines(schema_lines())).strip() + "\n"
    tables = parse_sql_ddl(ddl)
    if not tables or any(not t.columns for t in tables.values()):
        raise ValueError("SQL did not produce a usable schema")
    if root == out_lake_dir or root in out_lake_dir.parents or out_lake_dir in root.parents:
        raise PermissionError("Burr input and output trees must be disjoint")
    if out_lake_dir.exists():
        shutil.rmtree(out_lake_dir)
    out_lake_dir.mkdir(parents=True)
    (out_lake_dir / "schema.sql").write_text(ddl, encoding="utf-8")
    with ExitStack() as stack:
        writers, names, counts = {}, {}, dict.fromkeys(tables, 0)
        def write(tbl, cols, row, *, implicit=False):
            if counts[tbl] >= max_rows_per_table:
                return
            if implicit and len(row) < len(cols):
                # PostgreSQL INSERT without a column list can omit trailing defaults.
                row.extend([""] * (len(cols) - len(row)))
            if len(row) != len(cols):
                raise ValueError(f"{tbl} row {counts[tbl]+1}: expected {len(cols)} fields, got {len(row)}")
            if cols != names[tbl]:
                values = dict(zip(cols, row))
                row = [values.get(c, "") for c in names[tbl]]
            writers[tbl].writerow(row)
            counts[tbl] += 1

        files = {p.name.lower(): p for p in sql_path.parent.glob("*.csv")}
        for tbl, table in tables.items():
            names[tbl] = _as_cols(None, table)
            fh = stack.enter_context((out_lake_dir / f"{tbl}.csv").open("w", newline="", encoding="utf-8"))
            writers[tbl] = csv.writer(fh)
            writers[tbl].writerow(names[tbl])
            filename, raw, delim = copies.get(tbl, (tbl+".csv", None, ","))
            fp = files.get(filename.lower())
            if fp is None:
                continue
            if fp.is_symlink() or not fp.is_file():
                raise PermissionError("Unsafe CSV source")
            with fp.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, delimiter=delim)
                header = next(reader, [])
                cols = _as_cols(raw or ",".join(header), table)
                for row in reader:
                    if counts[tbl] >= max_rows_per_table:
                        break
                    if row:
                        write(tbl, cols, row)
        with sql_path.open(encoding="utf-8", errors="replace") as src:
            for line in src:
                if cm := _COPY_STDIN.match(line):
                    tbl = cm[1].lower()
                    cols = _as_cols(cm[2], tables[tbl]) if tbl in tables else []
                    for record in src:
                        if record.rstrip("\r\n") == r"\.":
                            break
                        if cols and counts[tbl] < max_rows_per_table:
                            row = ["" if v == r"\N" else v for v in record.rstrip("\r\n").split("\t")]
                            write(tbl, cols, row)
                elif im := _INSERT.match(line):
                    tbl = im[1].lower()
                    values = [line[im.end():]]
                    if not line.rstrip().endswith(";"):
                        for cont in src:
                            values.append(cont)
                            if cont.rstrip().endswith(";"):
                                break
                    if tbl not in tables or counts[tbl] >= max_rows_per_table:
                        continue
                    cols = _as_cols(im[2], tables[tbl]) if im[2] else names[tbl]
                    for row in _sql_rows("".join(values)):
                        write(tbl, cols, row, implicit=not im[2])
                        if counts[tbl] >= max_rows_per_table:
                            break
    assert_clean_builder_workspace(out_lake_dir)
    return tables


# ---------------------------------------------------------------------------
# 2. Ossie+EOB YAML -> Burr JsonMapping converter (for OGDA on Burr)
# ---------------------------------------------------------------------------


def _pascal_case(name: str) -> str:
    toks = re.findall(r"[A-Za-z0-9]+", str(name))
    if not toks:
        return "Concept"
    out = "".join(t[0].upper() + t[1:] for t in toks)
    return ("C" + out) if out[0].isdigit() else out


def _snake_case(name: str) -> str:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    toks = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", spaced)]
    out = "_".join(toks) if toks else "rel"
    return ("r_" + out) if out[0].isdigit() else out


def _map_sql_dtype_to_burr(dtype: str | None) -> str:
    low = (dtype or "string").lower()
    if any(k in low for k in ("int", "serial")):
        return "int"
    if any(k in low for k in ("float", "double", "dec", "num", "real")):
        return "float"
    if "bool" in low:
        return "boolean"
    if "date" in low or "time" in low:
        return "date"
    return "string"


def _resolve_physical_table_name(ds_name: str, ds_source: str | None, ddl_tables: dict[str, TableDDL]) -> str:
    candidates = [ds_name.lower(), _strip_ident(ds_name).lower(), Path(ds_name).stem.lower()]
    if ds_source:
        stem = Path(str(ds_source).strip().strip('"').strip("'")).stem.lower()
        candidates = [stem, _strip_ident(str(ds_source)).lower(), *candidates]
    for c in candidates:
        if c in ddl_tables:
            return c
    # Fuzzy match ignoring underscores/suffixes like _basic / _nopk / _with_attrs
    for c in candidates:
        matches = [t for t in ddl_tables if c.startswith(t + "_") or t.startswith(c + "_")]
        if len(matches) == 1:
            return matches[0]
    return ds_name.lower()


def _resolve_col(table: str, col: str, ddl_tables: dict[str, TableDDL]) -> str:
    c = col.strip().strip('"').strip("'").lower()
    if "." in c:
        c = c.split(".")[-1]
    if table in ddl_tables:
        valid = {x[0] for x in ddl_tables[table].columns}
        if c in valid:
            return c
        # Match ignoring underscores/non-alphanumerics (e.g. Ossie snake_case `conf_id` vs PG DDL `confid`)
        c_flat = re.sub(r"[^a-z0-9]", "", c)
        matches = [v for v in valid if re.sub(r"[^a-z0-9]", "", v) == c_flat]
        if len(matches) == 1:
            return matches[0]
    return c


def _build_uri_pattern(table: str, pk_cols: list[str], ddl_tables: dict[str, TableDDL]) -> str:
    cols = list(dict.fromkeys(c for c in pk_cols if c))
    if not cols and table in ddl_tables:
        cols = list(ddl_tables[table].primary_key)
    if not cols and table in ddl_tables and ddl_tables[table].columns:
        cols = [ddl_tables[table].columns[0][0]]
    if not cols:
        cols = ["id"]
    parts = "/".join(f"@@{table}.{_resolve_col(table, c, ddl_tables)}@@" for c in cols)
    return f"{table}/{parts}"


def _column_parts(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if v]
    return [x.strip() for x in re.split(r"[,;]", str(value or "")) if x.strip()]


def _predicates(value: Any) -> list[str]:
    if isinstance(value, list):
        return list(dict.fromkeys(p for v in value for p in _predicates(v)))
    if not isinstance(value, str):
        return []
    text = re.sub(r"^\s*WHERE\s+", "", value, flags=re.I).strip().rstrip(";")
    if not re.search(r"(?:[=<>]|\b(?:IS|IN|LIKE|BETWEEN)\b)", text, re.I):
        return []
    return [text]


def _conditions(obj: dict[str, Any]) -> list[str]:
    return _predicates([obj.get(k) for k in ("condition", "when", "filter", "semantic_filter", "where")])


def _burr_dtype(value: str) -> str:
    typ = {"int": "integer", "float": "double", "boolean": "boolean", "date": "date"}.get(value, "string")
    return f"<http://www.w3.org/2001/XMLSchema#{typ}>"


def _burr_bundle(classes, object_properties, data_properties):
    # JsonMapping uses the RDF datatype field. Bare xsd prefixes aren't declared in Burr.
    for attr in data_properties:
        if "type" in attr:
            attr["datatype"] = _burr_dtype(attr.pop("type"))
    return dict(classes=classes, object_properties=object_properties, data_properties=data_properties)


def _unique_name(name: str, names: set[str]) -> str:
    base, n = name, 1
    while name in names:
        name = f"{base}_{n}"
        n += 1
    names.add(name)
    return name


def _extract_expressions_from_om(om: dict[str, Any]) -> list[tuple[str, str]]:
    """Return [(rel_name, dataset.col)] recursively from an Ossie object_mapping."""
    out: list[tuple[str, str]] = []
    for rm in om.get("referent_mappings") or []:
        if not isinstance(rm, dict):
            continue
        rname = str(rm.get("relationship") or "id")
        if isinstance(rm.get("expression"), str) and "." in rm["expression"]:
            out.append((rname, rm["expression"]))
        out.extend((rname, expr) for _, expr in _extract_expressions_from_om(rm))
    return out


def ossie_to_burr_json(
    sm: dict[str, Any],
    ont: dict[str, Any],
    mp: dict[str, Any],
    ddl_tables: dict[str, TableDDL],
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically compile Ossie+EOB 3-layer YAML into Burr JsonMapping format."""
    prefix = str((meta or {}).get("relation_prefix") or "base")

    from .ossie_layer import _extract_eob_blocks
    conditional = [rule for obj in (sm, mp) for blk in _extract_eob_blocks(obj)
                   for rule in blk.get("conditional_mappings", []) if isinstance(rule, dict)]
    # Bind semantic names to the physical SQL columns, including explicitly aliased fields.
    aliases = {}
    def physical(ds, col):
        raw = str(col).strip('"').lower()
        return _resolve_col(ds_to_table.get(ds, ds), aliases.get((ds, raw), raw), ddl_tables)

    def predicate(text):
        return re.sub(r"\b(\w+)\.(\w+)\b", lambda m: f"{ds_to_table[m[1]]}.{physical(m[1],m[2])}"
                      if m[1] in ds_to_table else m[0], text)

    def filters(target, ds):
        result = []
        for rule in conditional:
            if rule.get("target") != target:
                continue
            roles = list((rule.get("roles") or {}).values())
            if roles and not any(str(v).startswith(ds+".") for v in roles):
                continue
            result.extend(map(predicate, _conditions(rule)))
        return list(dict.fromkeys(result))

    ds_to_table: dict[str, str] = {}
    ds_pk: dict[str, list[str]] = {}
    ds_dtypes: dict[str, dict[str, str]] = {}
    layout_aliases: set[str] = set()
    for ds in sm.get("datasets") or []:
        if not isinstance(ds, dict) or not ds.get("name"):
            continue
        dname = str(ds["name"])
        for ext in ds.get("custom_extensions") or []:
            if isinstance(ext, dict) and isinstance(ext.get("data"), str):
                try:
                    ed = json.loads(ext["data"])
                    if isinstance(ed, dict) and ed.get("layout_of"):
                        layout_aliases.add(dname)
                except Exception:
                    pass
        ptbl = _resolve_physical_table_name(dname, ds.get("source"), ddl_tables)
        ds_to_table[dname] = ptbl
        pk = [str(x).lower() for x in _column_parts(ds.get("primary_key"))]
        ds_pk[dname] = pk
        ds_dtypes[dname] = {}
        for f in (ds.get("fields") or []):
            if isinstance(f, dict) and f.get("name"):
                raw_fn = str(f["name"]).lower()
                expr = f.get("expression")
                if isinstance(expr, dict):
                    expr = expr.get("sql") or next((x.get("expression") for x in expr.get("dialects", []) if isinstance(x, dict)), "")
                if isinstance(expr, str) and re.fullmatch(r'(?:\w+\.)?"?\w+"?', expr.strip()):
                    aliases[dname, raw_fn] = _strip_ident(expr).lower()
                res_fn = physical(dname, raw_fn)
                b_dt = _map_sql_dtype_to_burr(f.get("datatype"))
                ds_dtypes[dname][raw_fn] = b_dt
                ds_dtypes[dname][res_fn] = b_dt

    # Index ontology concepts (EntityType vs ValueType, plus relationship target roles)
    entity_concepts: dict[str, dict[str, Any]] = {}
    value_concepts: set[str] = set()
    rel_target_concept: dict[tuple[str, str], str] = {}
    for c in ont.get("ontology") or []:
        if not isinstance(c, dict) or not c.get("concept"):
            continue
        cname_c = str(c["concept"])
        if c.get("type") == "EntityType":
            entity_concepts[cname_c] = c
            for r in c.get("relationships") or []:
                if isinstance(r, dict) and r.get("name"):
                    roles = r.get("roles") or []
                    if roles and isinstance(roles[-1], dict) and roles[-1].get("concept"):
                        rel_target_concept[(cname_c, str(r["name"]))] = str(roles[-1]["concept"])
        elif c.get("type") == "ValueType":
            value_concepts.add(cname_c)

    classes: list[dict[str, Any]] = []
    data_properties: list[dict[str, Any]] = []
    object_properties: list[dict[str, Any]] = []
    class_by_name: dict[str, dict[str, Any]] = {}
    owners = {}
    used_classes: set[str] = set()
    class_id_cols: dict[str, list[tuple[str, str]]] = {}  # concept -> [(table, pk_col)]
    table_to_class: dict[str, str] = {}
    seen_class_sig: set[tuple[str, str, tuple[str, ...]]] = set()
    seen_dp: set[tuple[str, str]] = set()  # (owner_cmap, table.col)
    seen_op: set[tuple[str, str, tuple[str, ...]]] = set()

    # 1. Extract classes & PK/object_mapping identity columns from concept_mappings
    for cm in mp.get("concept_mappings") or []:
        if not isinstance(cm, dict) or not cm.get("concept"):
            continue
        cname = str(cm["concept"])
        if cname in value_concepts:
            continue
        id_cols_by_ds: dict[str, list[tuple[str, str]]] = {}  # ds_n -> [(rel_name, col_n)]
        om_filters: dict[str, list[str]] = {}
        for om in cm.get("object_mappings") or []:
            if not isinstance(om, dict):
                continue
            for rname, expr in _extract_expressions_from_om(om):
                ds_n, col_n = expr.split(".", 1)
                if ds_n in layout_aliases:
                    continue
                id_cols_by_ds.setdefault(ds_n, []).append((rname.split(".")[-1], col_n))
                om_filters.setdefault(ds_n, []).extend(_conditions(om))

        if not id_cols_by_ds:
            for lm in cm.get("link_mappings") or []:
                if not isinstance(lm, dict):
                    continue
                for rname, expr in _extract_expressions_from_om(lm.get("object_mapping") or {}):
                    ds_n, col_n = expr.split(".", 1)
                    if ds_n in layout_aliases:
                        continue
                    id_cols_by_ds.setdefault(ds_n, []).append((rname.split(".")[-1], col_n))

        if not id_cols_by_ds:
            continue

        c_def = entity_concepts.get(cname, {})
        parents = [p for p in (c_def.get("extends") or []) if p in entity_concepts and p != cname]
        for ds_n, id_pairs in id_cols_by_ds.items():
            ptbl = ds_to_table.get(ds_n, _resolve_physical_table_name(ds_n, None, ddl_tables))
            id_pairs = list(dict.fromkeys(id_pairs))
            pks = [physical(ds_n, c) for _, c in id_pairs] or ds_pk.get(ds_n, [])
            uri_pat = _build_uri_pattern(ptbl, pks, ddl_tables)
            conditions = list(dict.fromkeys(map(predicate, _conditions(cm) + om_filters.get(ds_n, []) + filters(cname, ds_n))))
            signature = (cname, uri_pat, tuple(conditions))
            if signature in seen_class_sig:
                continue
            seen_class_sig.add(signature)
            cmap_name = _unique_name(cname, used_classes)
            entry: dict[str, Any] = {
                "name": cmap_name,
                "class": cname,
                "prefix": prefix,
                "id": uri_pat,
            }
            if parents:
                entry["subClassOf"] = parents
            if conditions:
                entry["condition"] = conditions
            owners[cname, ptbl] = cmap_name
            classes.append(entry)
            class_by_name.setdefault(cname, entry)
            table_to_class.setdefault(ptbl, cmap_name)
            for rel_short, col_n in id_pairs:
                col_res = physical(ds_n, col_n)
                class_id_cols.setdefault(cname, []).append((ptbl, col_res))
                # Preserve natural/non-surrogate PK attributes (e.g., director.name); skip surrogate integer *_id PKs
                tgt_c = rel_target_concept.get((cname, rel_short))
                dtype = ds_dtypes.get(ds_n, {}).get(col_res, "string")
                col_flat = re.sub(r"[^a-z0-9]", "", col_res)
                is_surrogate_pk = (col_flat == "id") or (col_flat.endswith("id") and dtype == "int")
                is_non_surrogate = (not is_surrogate_pk) and (tgt_c not in value_concepts or not tgt_c.lower().endswith("id"))
                if is_non_surrogate and (cmap_name, f"{ptbl}.{col_res}") not in seen_dp:
                    seen_dp.add((cmap_name, f"{ptbl}.{col_res}"))
                    data_properties.append(
                        {
                            "property": _snake_case(rel_short),
                            "belongsToClassMap": cmap_name,
                            "type": dtype,
                            "column": f"{ptbl}.{col_res}",
                        }
                    )

    # 1b. Second pass over concept_mappings: extract data_properties, 1-hop joins, AND 2-hop N:M bridge joins!
    bridge_tables: set[str] = set()
    for cm in mp.get("concept_mappings") or []:
        if not isinstance(cm, dict) or not cm.get("concept"):
            continue
        cname = str(cm["concept"])
        if cname not in class_by_name:
            continue
        owner_ids = class_id_cols.get(cname) or []
        owner_primary_tbls = {t for t, _ in owner_ids}
        owner_concept_cmap = (class_by_name.get(cname) or {}).get("name", cname)

        for lm in cm.get("link_mappings") or []:
            if not isinstance(lm, dict):
                continue
            om_exprs = _extract_expressions_from_om(lm.get("object_mapping") or {})
            base_ds = om_exprs[0][1].split(".", 1)[0] if om_exprs else ""
            if base_ds in layout_aliases:
                continue
            base_tbl = ds_to_table.get(base_ds, _resolve_physical_table_name(base_ds, None, ddl_tables)) if base_ds else ""
            is_bridge_lm = bool(base_tbl and owner_primary_tbls and base_tbl not in owner_primary_tbls)
            bridge_first_hops: list[str] = []
            if is_bridge_lm:
                bridge_tables.add(base_tbl)
                owner_cmap = owner_concept_cmap
                for o_rel, b_expr in om_exprs:
                    b_ds, b_col = b_expr.split(".", 1)
                    if b_ds in layout_aliases:
                        continue
                    b_tbl = ds_to_table.get(b_ds, _resolve_physical_table_name(b_ds, None, ddl_tables))
                    b_col_res = physical(b_ds, b_col)
                    o_hint = re.sub(r"[^a-z0-9]", "", o_rel.split(".")[-1].lower())
                    ot, oc = "", ""
                    for cand_t, cand_c in owner_ids:
                        if re.sub(r"[^a-z0-9]", "", cand_c) == o_hint:
                            ot, oc = cand_t, cand_c
                            break
                    if not ot and owner_ids:
                        ot, oc = owner_ids[0]
                    if ot and oc:
                        bridge_first_hops.append(f"{ot}.{oc} = {b_tbl}.{b_col_res}")
            else:
                owner_cmap = owners.get((cname, base_tbl), owner_concept_cmap)

            for ch in lm.get("children") or []:
                if not isinstance(ch, dict):
                    continue
                rel_name = str(ch.get("relationship") or "attr").split(".")[-1]
                ch_om = ch.get("object_mapping") or {}
                ch_concept = str(ch_om.get("concept") or rel_target_concept.get((cname, rel_name), ""))
                predicates = list(dict.fromkeys(map(predicate, _conditions(lm) + _conditions(ch) +
                                                     _conditions(ch_om) + filters(f"{cname}.{rel_name}", base_ds))))
                cond_fields = {"condition": predicates} if predicates else {}
                expr = ch_om.get("expression")
                ch_refs = _extract_expressions_from_om(ch_om)

                # Case A: Entity-reference join encoded in OGDA mapping.yaml (1-hop FK or 2-hop N:M bridge!)
                if ch_refs and (ch_concept in entity_concepts or ch_concept in class_by_name):
                    target_cmap = (class_by_name.get(ch_concept) or {}).get("name", ch_concept)
                    target_ids = class_id_cols.get(ch_concept) or []
                    joins: list[str] = list(bridge_first_hops)
                    for tgt_rel, src_expr in ch_refs:
                        s_ds, s_col = src_expr.split(".", 1)
                        if s_ds in layout_aliases:
                            continue
                        s_tbl = ds_to_table.get(s_ds, _resolve_physical_table_name(s_ds, None, ddl_tables))
                        s_col_res = physical(s_ds, s_col)
                        tgt_col_hint = re.sub(r"[^a-z0-9]", "", tgt_rel.split(".")[-1].lower())
                        t_tbl, t_col_res = "", ""
                        for cand_t, cand_c in target_ids:
                            if re.sub(r"[^a-z0-9]", "", cand_c) == tgt_col_hint:
                                t_tbl, t_col_res = cand_t, cand_c
                                break
                        if not t_tbl and target_ids:
                            t_tbl, t_col_res = target_ids[0]
                        if t_tbl and t_col_res:
                            joins.append(f"{s_tbl}.{s_col_res} = {t_tbl}.{t_col_res}")
                    if len(joins) > len(bridge_first_hops) and owner_cmap and target_cmap:
                        okey = (owner_cmap, target_cmap, tuple(sorted(joins)))
                        if okey not in seen_op:
                            seen_op.add(okey)
                            object_properties.append(
                                {
                                    "property": _snake_case(rel_name),
                                    "belongsToClassMap": owner_cmap,
                                    "refersToClassMap": target_cmap,
                                    "join": joins,
                                    **cond_fields,
                                }
                            )
                    continue

                # Case B: Scalar attribute mapped via `expression`
                if isinstance(expr, str) and "." in expr:
                    c_ds, c_col = expr.split(".", 1)
                    if c_ds in layout_aliases:
                        continue
                    c_tbl = ds_to_table.get(c_ds, _resolve_physical_table_name(c_ds, None, ddl_tables))
                    col_res = physical(c_ds, c_col)
                    key = (owner_cmap, f"{c_tbl}.{col_res}")
                    if key not in seen_dp:
                        seen_dp.add(key)
                        dtype = ds_dtypes.get(c_ds, {}).get(col_res, "string")
                        data_properties.append(
                            {
                                "property": _snake_case(rel_name),
                                "belongsToClassMap": owner_cmap,
                                "type": dtype,
                                "column": f"{c_tbl}.{col_res}",
                                **cond_fields,
                                **({"join": bridge_first_hops} if bridge_first_hops else {}),
                            }
                        )

    # 2. Materialize any unmapped non-alias, non-bridge dataset explicitly declared in semantic_model.yaml
    for ds in sm.get("datasets") or []:
        if not isinstance(ds, dict) or not ds.get("name"):
            continue
        ds_n = str(ds["name"])
        if ds_n in layout_aliases:
            continue
        ptbl = ds_to_table[ds_n]
        if ptbl not in table_to_class and ptbl not in bridge_tables:
            cname = _unique_name(_pascal_case(ptbl), used_classes)
            entry = {
                "name": cname,
                "class": cname,
                "prefix": prefix,
                "id": _build_uri_pattern(ptbl, [physical(ds_n,c) for c in ds_pk.get(ds_n, [])], ddl_tables),
            }
            classes.append(entry)
            table_to_class[ptbl] = cname
            for f in ds.get("fields") or []:
                if not isinstance(f, dict) or not f.get("name"):
                    continue
                col_res = physical(ds_n, str(f["name"]))
                key = (cname, f"{ptbl}.{col_res}")
                if key not in seen_dp:
                    seen_dp.add(key)
                    data_properties.append(
                        {
                            "property": _snake_case(col_res),
                            "belongsToClassMap": cname,
                            "type": _map_sql_dtype_to_burr(f.get("datatype")),
                            "column": f"{ptbl}.{col_res}",
                        }
                    )

    # 3. Extract object_properties from semantic_model.relationships
    for rel in sm.get("relationships") or []:
        if not isinstance(rel, dict):
            continue
        f_ds = str(rel.get("from") or "")
        t_ds = str(rel.get("to") or "")
        f_cols = _column_parts(rel.get("from_columns"))
        t_cols = _column_parts(rel.get("to_columns"))
        if not f_ds or not t_ds or not f_cols or len(f_cols) != len(t_cols):
            continue
        f_tbl = ds_to_table.get(f_ds, _resolve_physical_table_name(f_ds, None, ddl_tables))
        t_tbl = ds_to_table.get(t_ds, _resolve_physical_table_name(t_ds, None, ddl_tables))
        if f_tbl not in table_to_class or t_tbl not in table_to_class:
            continue
        joins = [
            f"{f_tbl}.{physical(f_ds, fc)} = {t_tbl}.{physical(t_ds, tc)}"
            for fc, tc in zip(f_cols, t_cols)
        ]
        src_cm = table_to_class[f_tbl]
        dst_cm = table_to_class[t_tbl]
        okey = (src_cm, dst_cm, tuple(sorted(joins)))
        if okey not in seen_op:
            seen_op.add(okey)
            object_properties.append(
                {
                    "property": _snake_case(str(rel.get("name") or f"has_{t_tbl}")),
                    "belongsToClassMap": src_cm,
                    "refersToClassMap": dst_cm,
                    "join": joins,
                }
            )

    return _burr_bundle(classes, object_properties, data_properties)


# ---------------------------------------------------------------------------
# 3. EvoOntology 5-file store -> Burr JsonMapping converter
# ---------------------------------------------------------------------------

_JOIN_PAIR_RE = re.compile(r"([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)\s*=\s*([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)")


def _load_evo_v0(evo_v0_dir: Path) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for kind in ("evidence", "terms", "mappings", "relations", "constraints"):
        p = evo_v0_dir / f"{kind}.json"
        loaded = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(loaded, list) or any(not isinstance(r, dict) for r in loaded):
            raise ValueError(f"Malformed Evo {kind}")
        out[kind] = loaded
    return out


def evo_to_burr_json(
    evo_v0_dir: Path,
    ddl_tables: dict[str, TableDDL],
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically compile EvoOntology 5-file store into Burr JsonMapping format."""
    prefix = str((meta or {}).get("relation_prefix") or "base")
    store = _load_evo_v0(evo_v0_dir)
    terms_by_id = {str(t["id"]): t for t in store["terms"] if isinstance(t, dict) and t.get("id")}

    # Group mappings by term_id
    maps_by_term: dict[str, list[dict[str, Any]]] = {}
    for m in store["mappings"]:
        if isinstance(m, dict) and m.get("term_id"):
            maps_by_term.setdefault(str(m["term_id"]), []).append(m)

    # Identify hierarchy relations (source extends target)
    parents_by_term: dict[str, list[str]] = {}
    for r in store["relations"]:
        if isinstance(r, dict) and str(r.get("relation_type", "")).lower() == "hierarchy":
            s_id, t_id = str(r.get("source") or ""), str(r.get("target") or "")
            if s_id in terms_by_id and t_id in terms_by_id:
                parents_by_term.setdefault(s_id, []).append(_pascal_case(terms_by_id[t_id].get("name") or t_id))

    # Index all mappings by physical table so entity terms whose attributes live on separate
    # dimension/attribute terms (standard EvoOntology pattern!) still resolve to their table & grain.
    maps_by_table: dict[str, list[dict[str, Any]]] = {}
    for m in store["mappings"]:
        if not isinstance(m, dict):
            continue
        raw_tbl = str(m.get("table") or "").strip()
        if raw_tbl:
            ptbl = _resolve_physical_table_name(raw_tbl, None, ddl_tables)
            maps_by_table.setdefault(ptbl, []).append(m)

    classes: list[dict[str, Any]] = []
    data_properties: list[dict[str, Any]] = []
    object_properties: list[dict[str, Any]] = []
    term_to_class: dict[str, str] = {}
    class_for = {}
    used_classes: set[str] = set()
    table_to_class: dict[str, str] = {}
    seen_dp: set[tuple[str, str]] = set()
    seen_op: set[tuple[str, str, tuple[str, ...]]] = set()

    def _infer_tables_for_entity_term(tid: str, term: dict[str, Any]) -> list[str]:
        found: list[str] = []
        # 1) Direct mappings on this term
        for m in maps_by_term.get(tid) or []:
            rt = str(m.get("table") or "").strip()
            if rt:
                pt = _resolve_physical_table_name(rt, None, ddl_tables)
                if pt not in found:
                    found.append(pt)
        if found:
            return found
        # 2) Match term name / aliases / scope against tables present in mappings.json
        cand_tokens = {
            _snake_case(term.get("name") or ""),
            _snake_case(tid.removeprefix("t_")),
            *(_snake_case(a) for a in (term.get("aliases") or [])),
        }
        scope_low = str(term.get("scope") or "").lower()
        for pt in sorted(maps_by_table):
            if pt in cand_tokens or any(tok and (tok == pt or tok.rstrip("s") == pt.rstrip("s")) for tok in cand_tokens):
                found.append(pt)
            elif re.search(rf"\b{re.escape(pt)}\b", scope_low):
                found.append(pt)
        return found

    # 1. Build ClassMaps for entity/concept terms (NOT category/dimension attribute terms!)
    for tid, term in terms_by_id.items():
        ttype = str(term.get("type") or "").lower()
        if ttype not in ("entity", "concept"):
            continue
        backed_tables = _infer_tables_for_entity_term(tid, term)
        if not backed_tables:
            continue
        cname = _pascal_case(term.get("name") or tid)
        for idx, ptbl in enumerate(backed_tables):
            direct = [m for m in maps_by_table.get(ptbl, []) if str(m.get("term_id")) == tid]
            tbl_maps = direct or maps_by_table.get(ptbl, [])
            pk_cols: list[str] = []
            conds: list[str] = []
            for m in tbl_maps:
                grain = ",".join(_column_parts(m.get("grain")))
                if grain:
                    for part in re.split(r"[,;/\s]+", grain):
                        col = _resolve_col(ptbl, part, ddl_tables)
                        if ptbl in ddl_tables and col in {c[0] for c in ddl_tables[ptbl].columns} and col not in pk_cols:
                            pk_cols.append(col)
            # A field filter is not a class restriction. Only promote predicates
            # common to the entity's direct mappings for this particular table.
            if direct:
                conds = [v for v in _conditions(direct[0]) if all(v in _conditions(m) for m in direct)]
            cmap_name = _unique_name(cname, used_classes)
            c_entry: dict[str, Any] = {
                "name": cmap_name,
                "class": cname,
                "prefix": prefix,
                "id": _build_uri_pattern(ptbl, pk_cols, ddl_tables),
            }
            if conds:
                c_entry["condition"] = conds
            if parents_by_term.get(tid):
                clean_parents = sorted({p for p in parents_by_term[tid] if p != cname})
                if clean_parents:
                    c_entry["subClassOf"] = clean_parents
            classes.append(c_entry)
            class_for[tid, ptbl] = c_entry
            term_to_class.setdefault(tid, cmap_name)
            table_to_class.setdefault(ptbl, cmap_name)

    # 1b. If mappings.json referenced any physical table with no matched entity term, materialize its ClassMap
    for ptbl, tbl_maps in sorted(maps_by_table.items()):
        if ptbl in table_to_class:
            continue
        pk_cols = []
        for m in tbl_maps:
            for part in re.split(r"[,;/\s]+", str(m.get("grain") or "")):
                col = _resolve_col(ptbl, part, ddl_tables)
                if ptbl in ddl_tables and col in {c[0] for c in ddl_tables[ptbl].columns} and col not in pk_cols:
                    pk_cols.append(col)
        cname = _unique_name(_pascal_case(ptbl), used_classes)
        classes.append({"name": cname, "class": cname, "prefix": prefix, "id": _build_uri_pattern(ptbl, pk_cols, ddl_tables)})
        table_to_class[ptbl] = cname

    # 2. Attach all mapped physical columns to their table's ClassMap as data_properties
    #    (skip pure FK columns already used as join sources if they match a relation join, and skip surrogate `id`)
    fk_join_cols: set[tuple[str, str]] = set()
    for r in store["relations"]:
        if isinstance(r, dict) and str(r.get("relation_type") or "").lower() not in ("hierarchy", "derivation"):
            for t1, c1, _, _ in _JOIN_PAIR_RE.findall(str(r.get("connection_condition") or "")):
                pt1 = _resolve_physical_table_name(t1, None, ddl_tables)
                fk_join_cols.add((pt1, _resolve_col(pt1, c1, ddl_tables)))

    for m in store["mappings"]:
        if not isinstance(m, dict):
            continue
        raw_tbl = str(m.get("table") or "").strip()
        col_raw = _column_parts(m.get("column"))
        if not raw_tbl or not col_raw:
            continue
        ptbl = _resolve_physical_table_name(raw_tbl, None, ddl_tables)
        tid = str(m.get("term_id") or "")
        binding = class_for.get((tid, ptbl), {})
        owner = binding.get("name") or table_to_class.get(ptbl)
        if not owner:
            continue
        term = terms_by_id.get(tid) or {}
        if str(term.get("type") or "").lower() == "metric":
            continue
        conds = [v for v in _conditions(m) if v not in binding.get("condition", [])]
        for piece in col_raw:
            col_res = _resolve_col(ptbl, piece, ddl_tables)
            if not col_res or col_res == "id" or ((ptbl, col_res) in fk_join_cols and not conds):
                continue
            key = (owner, f"{ptbl}.{col_res}", tuple(conds))
            if key in seen_dp:
                continue
            seen_dp.add(key)
            dtype = "string"
            if ptbl in ddl_tables:
                if col_res not in dict(ddl_tables[ptbl].columns):
                    continue
                for cn, ct in ddl_tables[ptbl].columns:
                    if cn == col_res:
                        dtype = _map_sql_dtype_to_burr(ct)
                        break
            data_properties.append(
                {
                    "property": _snake_case(col_res),
                    "belongsToClassMap": owner,
                    "type": dtype,
                    "column": f"{ptbl}.{col_res}",
                    **({"condition": conds} if conds else {}),
                }
            )

    # 3. Extract object_properties from non-hierarchy/non-derivation relations with join conditions
    for r in store["relations"]:
        if not isinstance(r, dict):
            continue
        rtype = str(r.get("relation_type") or "").lower()
        if rtype in ("hierarchy", "derivation"):
            continue
        cond = str(r.get("connection_condition") or "")
        pairs = _JOIN_PAIR_RE.findall(cond)
        if not pairs:
            continue
        joins: list[str] = []
        src_tbl = dst_tbl = ""
        for t1, c1, t2, c2 in pairs:
            pt1 = _resolve_physical_table_name(t1, None, ddl_tables)
            pt2 = _resolve_physical_table_name(t2, None, ddl_tables)
            rc1 = _resolve_col(pt1, c1, ddl_tables)
            rc2 = _resolve_col(pt2, c2, ddl_tables)
            joins.append(f"{pt1}.{rc1} = {pt2}.{rc2}")
            if not src_tbl:
                src_tbl, dst_tbl = pt1, pt2
        sid, tid = str(r.get("source") or ""), str(r.get("target") or "")
        src_cm = class_for.get((sid, src_tbl), {}).get("name") or term_to_class.get(sid) or table_to_class.get(src_tbl)
        dst_cm = class_for.get((tid, dst_tbl), {}).get("name") or term_to_class.get(tid) or table_to_class.get(dst_tbl)
        if not src_cm or not dst_cm:
            continue
        extras = _conditions(r)
        for part in re.split(r"\s+AND\s+", cond, flags=re.I):
            if not _JOIN_PAIR_RE.search(part):
                extras.extend(_predicates(part))
        okey = (src_cm, dst_cm, tuple(sorted(joins)), tuple(extras))
        if okey not in seen_op:
            seen_op.add(okey)
            prop_name = _snake_case(str(r.get("name") or r.get("id") or f"{src_cm}_to_{dst_cm}"))
            object_properties.append(
                {
                    "property": prop_name,
                    "belongsToClassMap": src_cm,
                    "refersToClassMap": dst_cm,
                    "join": joins,
                    **({"condition": extras} if extras else {}),
                }
            )

    return _burr_bundle(classes, object_properties, data_properties)


# ---------------------------------------------------------------------------
# 4. EvoOntology 5-file store -> Official Apache Ossie + EOB YAML converter
# ---------------------------------------------------------------------------


def _infer_ossie_dtype(pandas_dtype: str) -> str:
    low = str(pandas_dtype).lower()
    if "bool" in low:
        return "Boolean"
    if "int" in low:
        return "Integer"
    if "float" in low or "double" in low or "dec" in low:
        return "Decimal"
    if "datetime" in low or "timestamp" in low:
        return "DateTime"
    if "date" in low:
        return "Date"
    return "String"


def _introspect_lake_files(lake_dir: Path) -> dict[str, dict[str, Any]]:
    """Mechanically read physical file paths, columns, and dtypes from lake_dir for Ossie serialization."""
    import pandas as pd
    assert_clean_builder_workspace(lake_dir)

    inventory: dict[str, dict[str, Any]] = {}
    for p in sorted(lake_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(lake_dir).as_posix()
        ext = p.suffix.lower()
        stem_key = _snake_case(p.stem)
        cols: list[tuple[str, str]] = []
        fmt = ext.lstrip(".")
        parse = {}
        try:
            if ext == ".parquet":
                import pyarrow.parquet as pq

                schema = pq.read_schema(p)
                cols = [(f.name, _infer_ossie_dtype(str(f.type))) for f in schema]
            elif ext == ".csv":
                with p.open(encoding="utf-8-sig", errors="replace") as f:
                    sample = f.read(16384)
                try:
                    delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
                except csv.Error:
                    delimiter = ","
                if delimiter != ",":
                    parse["delimiter"] = delimiter
                df = pd.read_csv(p, nrows=50, sep=delimiter, encoding_errors="replace", on_bad_lines="skip")
                cols = [(str(c), _infer_ossie_dtype(str(df[c].dtype))) for c in df.columns]
            elif ext in (".tsv", ".tab"):
                parse["delimiter"] = "\t"
                df = pd.read_csv(p, sep="\t", nrows=50)
                cols = [(str(c), _infer_ossie_dtype(str(df[c].dtype))) for c in df.columns]
            elif ext == ".json":
                if p.stat().st_size > 16 * 1024**2:
                    continue
                raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                if isinstance(raw, list) and raw and isinstance(raw[0], dict):
                    df = pd.DataFrame(raw[:50])
                    cols = [(str(c), _infer_ossie_dtype(str(df[c].dtype))) for c in df.columns]
                elif isinstance(raw, dict):
                    cols = [(str(k), "String") for k in list(raw.keys())[:50]]
            elif ext in (".xlsx", ".xls"):
                with pd.ExcelFile(p) as book:
                    for sheet in book.sheet_names:
                        df = book.parse(sheet_name=sheet, nrows=50)
                        if not len(df.columns):
                            continue
                        sheet_cols = [(str(c), _infer_ossie_dtype(str(df[c].dtype))) for c in df.columns]
                        key = _unique_name(_snake_case(f"{stem_key}_{sheet}"), set(inventory))
                        inventory[key] = {"rel_path": rel, "format": fmt, "columns": sheet_cols,
                                          "stem": p.stem.lower(), "parse": {"sheet": sheet}}
        except Exception:
            cols = []
        if cols:
            key = stem_key
            if key in inventory:
                key = _snake_case(rel.replace("/", "_").rsplit(".", 1)[0])
            key = _unique_name(key, set(inventory))
            inventory[key] = {"rel_path": rel, "format": fmt, "columns": cols, "stem": p.stem.lower(), "parse": parse}
    return inventory


def _match_table_to_inventory(raw_table: str, inventory: dict[str, dict[str, Any]]) -> str | None:
    if not raw_table:
        return None
    low = raw_table.strip().strip('"').lower().removeprefix("./").removeprefix("lake/")
    norm = _snake_case(Path(low).stem)
    exact, matches = [], []
    for k, info in inventory.items():
        path = info["rel_path"].lower()
        sheet = str(info.get("parse", {}).get("sheet", "")).lower()
        if low in {path, path.rsplit(".", 1)[0], f"{path}#{sheet}", f"{path}:{sheet}"}:
            exact.append(k)
        elif low in {k, info["stem"], sheet} or norm in {k, _snake_case(info["stem"])}:
            matches.append(k)
    candidates = exact or matches
    return candidates[0] if len(candidates) == 1 else None


def _field_name(raw: str) -> str:
    return raw.split(".")[-1].strip().strip('"').strip("[]").lower()


def _grain_columns(value: Any, valid: dict[str, str]) -> list[str]:
    result = []
    for part in _column_parts(value):
        tokens = [part] if _field_name(part) in valid else re.split(r"[/+\s]+", part)
        for token in tokens:
            col = valid.get(_field_name(token))
            if col and col not in result:
                result.append(col)
    return result


def evo_to_eob_ossie(
    evo_v0_dir: Path,
    lake_dir: Path,
    *,
    dataset: str,
    unit: str,
    out_dir: Path,
    model_label: str = "evo_coldstart:qwen3.8-27b-fp8",
) -> dict[str, Any]:
    """Compile validated EvoOntology 5-file store into official 3-file Ossie+EOB YAML.

    Strictly derives concepts, column bindings, joins, derived metrics, hierarchies, and constraints
    from EvoOntology's own records; uses `lake_dir` ONLY to resolve exact physical file paths/columns
    required by Ossie's schema and OntologyBench's physical column anchoring.
    """
    out_dir = project_output(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    store = _load_evo_v0(evo_v0_dir)
    inventory = _introspect_lake_files(lake_dir)

    terms_by_id = {str(t["id"]): t for t in store["terms"] if isinstance(t, dict) and t.get("id")}
    maps_by_term: dict[str, list[dict[str, Any]]] = {}
    mapped_tables: set[str] = set()
    pks_by_ds: dict[str, list[str]] = {}
    col_notes_by_ds: dict[str, dict[str, str]] = {}

    for m in store["mappings"]:
        if not isinstance(m, dict) or not m.get("term_id"):
            continue
        maps_by_term.setdefault(str(m["term_id"]), []).append(m)
        ds_key = _match_table_to_inventory(str(m.get("table") or ""), inventory)
        if ds_key:
            mapped_tables.add(ds_key)
            valid_cols = {c[0].lower(): c[0] for c in inventory[ds_key]["columns"]}
            for exact in _grain_columns(m.get("grain"), valid_cols):
                if exact not in pks_by_ds.setdefault(ds_key, []):
                    pks_by_ds[ds_key].append(exact)
            for piece in _column_parts(m.get("column")):
                exact = valid_cols.get(piece.strip().lower()) or valid_cols.get(_field_name(piece))
                if exact:
                    term_def = (terms_by_id.get(str(m["term_id"])) or {}).get("definition") or ""
                    if term_def:
                        col_notes_by_ds.setdefault(ds_key, {})[exact] = str(term_def)[:300]

    # Include only datasets referenced by EvoOntology mappings or physical joins.
    join_pairs: list[tuple[str, str, list[str], list[str], str]] = []
    for r in store["relations"]:
        if not isinstance(r, dict):
            continue
        rtype = str(r.get("relation_type") or "").lower()
        if rtype in ("hierarchy", "derivation"):
            continue
        pairs = _JOIN_PAIR_RE.findall(str(r.get("connection_condition") or ""))
        if not pairs:
            continue
        by_pair: dict[tuple[str, str], tuple[list[str], list[str]]] = {}
        for t1, c1, t2, c2 in pairs:
            d1 = _match_table_to_inventory(t1, inventory)
            d2 = _match_table_to_inventory(t2, inventory)
            if not d1 or not d2:
                continue
            v1 = {c[0].lower(): c[0] for c in inventory[d1]["columns"]}
            v2 = {c[0].lower(): c[0] for c in inventory[d2]["columns"]}
            e1, e2 = v1.get(c1.lower()), v2.get(c2.lower())
            if e1 and e2:
                if d1 == d2 and (e1 == e2 or str(r.get("source") or "") != str(r.get("target") or "")):
                    continue
                mapped_tables.add(d1)
                mapped_tables.add(d2)
                fc, tc = by_pair.setdefault((d1, d2), ([], []))
                if e1 not in fc or e2 not in tc:
                    fc.append(e1)
                    tc.append(e2)
        for (d1, d2), (fc, tc) in by_pair.items():
            join_pairs.append((d1, d2, fc, tc, str(r.get("description") or "")))

    active_ds_keys = sorted(mapped_tables)

    # 1. Build semantic_model.yaml
    datasets_yaml: list[dict[str, Any]] = []
    for ds_key in active_ds_keys:
        info = inventory[ds_key]
        fields_yaml = []
        for col_name, dtype in info["columns"]:
            f_entry: dict[str, Any] = {
                "name": col_name,
                "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": '"' + col_name.replace('"', '""') + '"'}]},
                "datatype": dtype,
            }
            desc = col_notes_by_ds.get(ds_key, {}).get(col_name)
            if desc:
                f_entry["description"] = desc
            fields_yaml.append(f_entry)
        eob_ds = {
            "source_kind": info["format"],
            "raw": {"path": info["rel_path"], "format": info["format"], "table": ds_key},
        }
        if pks_by_ds.get(ds_key):
            eob_ds["grain"] = pks_by_ds[ds_key]
        if info.get("parse"):
            eob_ds["parse"] = info["parse"]
        ds_entry: dict[str, Any] = {
            "name": ds_key,
            "source": info["rel_path"],
            "fields": fields_yaml,
            "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps(eob_ds, ensure_ascii=False)}],
        }
        if pks_by_ds.get(ds_key):
            ds_entry["primary_key"] = pks_by_ds[ds_key]
        datasets_yaml.append(ds_entry)

    sm_rels: list[dict[str, Any]] = []
    seen_sm_rel: set[tuple[str, str, tuple[str, ...], tuple[str, ...]]] = set()
    for idx, (d1, d2, fc, tc, desc) in enumerate(join_pairs, 1):
        rk = (d1, d2, tuple(fc), tuple(tc))
        if rk in seen_sm_rel:
            continue
        seen_sm_rel.add(rk)
        rel_obj: dict[str, Any] = {
            "name": f"{d1}_to_{d2}_{idx}",
            "from": d1,
            "to": d2,
            "from_columns": fc,
            "to_columns": tc,
        }
        sm_rels.append(rel_obj)

    # Derived metrics from EvoOntology metric terms
    sm_metrics: list[dict[str, Any]] = []
    seen_metrics: set[str] = set()
    for tid, term in terms_by_id.items():
        if str(term.get("type") or "").lower() != "metric":
            continue
        mname = _snake_case(term.get("name") or tid)
        if mname in seen_metrics:
            continue
        tmaps = maps_by_term.get(tid) or []
        agg_expr = None
        for m in tmaps:
            ds_key = _match_table_to_inventory(str(m.get("table") or ""), inventory)
            if not ds_key:
                continue
            vcols = {c[0].lower(): c[0] for c in inventory[ds_key]["columns"]}
            col_exact = vcols.get(_field_name(str(m.get("column") or "")))
            agg = str(m.get("aggregation_semantics") or "").strip()
            if col_exact:
                if re.fullmatch(r"(?:SUM|AVG|MIN|MAX|COUNT)\s*\([^;]+\)(?:\s*FILTER\s*\([^;]+\))?", agg, re.I):
                    agg_expr = agg
                    break
                op = re.match(r"^(sum|avg|average|mean|min|minimum|max|maximum|count)\b", agg, re.I)
                if not op:
                    continue
                fn = {"AVERAGE": "AVG", "MEAN": "AVG", "MINIMUM": "MIN", "MAXIMUM": "MAX"}.get(op[1].upper(), op[1].upper())
                distinct = "DISTINCT " if re.search(r"\bdistinct\b", agg, re.I) else ""
                field = col_exact if col_exact.isidentifier() else '"' + col_exact.replace('"','""') + '"'
                agg_expr = f"{fn}({distinct}{ds_key}.{field})"
                if _conditions(m):
                    agg_expr += " FILTER (WHERE " + " AND ".join(_conditions(m)) + ")"
                break
        if agg_expr:
            seen_metrics.add(mname)
            sm_metrics.append(
                {
                    "name": mname,
                    "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": agg_expr}]},
                    "datatype": "Decimal",
                    "description": str(term.get("definition") or term.get("name") or "")[:300],
                }
            )

    sm_yaml: dict[str, Any] = {
        "version": "0.2.0.dev0",
        "name": _snake_case(unit),
        "description": f"EvoOntology cold-start semantic model for {unit}",
        "custom_extensions": [
            {
                "vendor_name": "EOB",
                "data": json.dumps(
                    {
                        "eob_version": "0.2",
                        "source": {"dataset": dataset, "item": unit},
                        "provenance": {"method": "evo_coldstart", "author": model_label},
                    },
                    ensure_ascii=False,
                ),
            }
        ],
        "datasets": datasets_yaml,
    }
    if sm_rels:
        sm_yaml["relationships"] = sm_rels
    if sm_metrics:
        sm_yaml["metrics"] = sm_metrics

    # 2. Build ontology.yaml & mapping.yaml from EvoOntology terms, mappings, relations, constraints
    ont_name = _pascal_case(unit)
    concepts_list: list[dict[str, Any]] = []
    concept_mappings: list[dict[str, Any]] = []
    value_types_added: dict[str, str] = {}
    term_to_entity_name: dict[str, str] = {}
    ds_to_entity_name: dict[str, str] = {}

    # First pass: create EntityTypes ONLY from true entity/concept terms (NOT category/dimension/metric attributes!)
    entity_defs: dict[str, dict[str, Any]] = {}
    entity_bindings: dict[str, list[tuple[str, str, str]]] = {}  # concept -> [(ds_key, col_exact, dtype)]
    col_vt_hint: dict[tuple[str, str], tuple[str, str]] = {}  # (ds_key, col_exact) -> (vt_name_hint, description)

    def _infer_ob_ds_for_entity(tid: str, term: dict[str, Any]) -> list[str]:
        found: list[str] = []
        for m in maps_by_term.get(tid) or []:
            dsk = _match_table_to_inventory(str(m.get("table") or ""), inventory)
            if dsk and dsk not in found:
                found.append(dsk)
        if found:
            return found
        cand_tokens = {
            _snake_case(term.get("name") or ""),
            _snake_case(tid.removeprefix("t_")),
            *(_snake_case(a) for a in (term.get("aliases") or [])),
        }
        scope_low = str(term.get("scope") or "").lower()
        for dsk in active_ds_keys:
            if dsk in cand_tokens or any(tok and (tok == dsk or tok.rstrip("s") == dsk.rstrip("s")) for tok in cand_tokens):
                found.append(dsk)
            elif re.search(rf"\b{re.escape(dsk)}\b", scope_low):
                found.append(dsk)
        return found

    for tid, term in terms_by_id.items():
        ttype = str(term.get("type") or "").lower()
        if ttype not in ("entity", "concept"):
            continue
        tmaps = maps_by_term.get(tid) or []
        valid_bindings: list[tuple[str, str, str]] = []
        for m in tmaps:
            ds_key = _match_table_to_inventory(str(m.get("table") or ""), inventory)
            if not ds_key:
                continue
            vcols = {c[0].lower(): (c[0], c[1]) for c in inventory[ds_key]["columns"]}
            col_raw = _column_parts(m.get("column"))
            if col_raw:
                for piece in col_raw:
                    hit = vcols.get(piece.strip().lower()) or vcols.get(_field_name(piece))
                    if hit:
                        valid_bindings.append((ds_key, hit[0], hit[1]))
            else:
                pk_list = pks_by_ds.get(ds_key) or ([inventory[ds_key]["columns"][0][0]] if inventory[ds_key]["columns"] else [])
                for pkc in pk_list:
                    hit = vcols.get(pkc.lower())
                    if hit:
                        valid_bindings.append((ds_key, hit[0], hit[1]))
        inferred_ds = _infer_ob_ds_for_entity(tid, term)
        if not valid_bindings and inferred_ds:
            for ds_key in inferred_ds:
                vcols = {c[0].lower(): (c[0], c[1]) for c in inventory[ds_key]["columns"]}
                pk_list = pks_by_ds.get(ds_key) or ([inventory[ds_key]["columns"][0][0]] if inventory[ds_key]["columns"] else [])
                for pkc in pk_list:
                    hit = vcols.get(pkc.lower())
                    if hit:
                        valid_bindings.append((ds_key, hit[0], hit[1]))
        if not valid_bindings:
            continue
        cname = _pascal_case(term.get("name") or tid)
        if cname in entity_defs:
            cname = f"{cname}_{len(entity_defs)+1}"
        term_to_entity_name[tid] = cname
        for dsk in (inferred_ds or [valid_bindings[0][0]]):
            ds_to_entity_name.setdefault(dsk, cname)
        entity_defs[cname] = {
            "concept": cname,
            "type": "EntityType",
            "description": str(term.get("definition") or term.get("name") or "")[:300],
            "relationships": [],
        }
        entity_bindings[cname] = list(dict.fromkeys(valid_bindings))

    # Fallback: materialize a table-level EntityType for any active dataset lacking an explicit entity term
    for ds_key in active_ds_keys:
        if ds_key in ds_to_entity_name:
            continue
        vcols = {c[0].lower(): (c[0], c[1]) for c in inventory[ds_key]["columns"]}
        pk_list = pks_by_ds.get(ds_key) or ([inventory[ds_key]["columns"][0][0]] if inventory[ds_key]["columns"] else [])
        init_bindings = [
            (ds_key, vcols[pkc.lower()][0], vcols[pkc.lower()][1])
            for pkc in pk_list
            if pkc.lower() in vcols
        ]
        if not init_bindings and inventory[ds_key]["columns"]:
            c0, dt0 = inventory[ds_key]["columns"][0]
            init_bindings = [(ds_key, c0, dt0)]
        if not init_bindings:
            continue
        cname = _pascal_case(ds_key)
        if cname in entity_defs:
            cname = f"{cname}Table"
        ds_to_entity_name[ds_key] = cname
        entity_defs[cname] = {
            "concept": cname,
            "type": "EntityType",
            "description": f"Entity backed by dataset {ds_key}",
            "relationships": [],
        }
        entity_bindings[cname] = init_bindings

    # Attach ALL non-entity mapped terms (category/dimension/attribute/metric column refs) to their dataset's EntityType
    # and preserve shared EvoOntology category/dimension term names as Ossie ValueTypes!
    entity_name_set = set(entity_defs.keys())
    for tid, term in terms_by_id.items():
        if tid in term_to_entity_name:
            continue
        ttype = str(term.get("type") or "").lower()
        raw_vt = _pascal_case(term.get("name") or tid)
        if raw_vt in entity_name_set:
            raw_vt = f"{raw_vt}Val"
        tdef = str(term.get("definition") or "")[:300]
        for m in maps_by_term.get(tid) or []:
            ds_key = _match_table_to_inventory(str(m.get("table") or ""), inventory)
            if not ds_key or ds_key not in ds_to_entity_name:
                continue
            cname = ds_to_entity_name[ds_key]
            vcols = {c[0].lower(): (c[0], c[1]) for c in inventory[ds_key]["columns"]}
            for piece in _column_parts(m.get("column")):
                hit = vcols.get(piece.strip().lower()) or vcols.get(_field_name(piece))
                if hit:
                    if (ds_key, hit[0], hit[1]) not in entity_bindings[cname]:
                        entity_bindings[cname].append((ds_key, hit[0], hit[1]))
                    if ttype != "metric":
                        col_vt_hint.setdefault((ds_key, hit[0]), (raw_vt, tdef))

    # Resolve every attribute against the mapping's own physical dataset. Never
    # use a second table's fields as child links on the first table's identity.
    value_type_descs: dict[str, str] = {}
    role_index = {}
    object_refs = {}
    for cname, cdef in entity_defs.items():
        bindings = entity_bindings[cname]
        groups = {}
        for dsk, col, dtype in bindings:
            groups.setdefault(dsk, {})[col] = dtype
        used_rel_names: set[str] = set()
        cm_entry = {"concept": cname, "object_mappings": []}
        for dsk, bound in groups.items():
            available = dict(inventory[dsk]["columns"])
            for col in pks_by_ds.get(dsk, []):
                bound.setdefault(col, available[col])
            pk_cols = pks_by_ds.get(dsk) or [next(iter(bound))]
            by_col, children = {}, []
            for col, dtype in bound.items():
                hint = col_vt_hint.get((dsk, col))
                vt, desc = hint or (f"{_pascal_case(col)}Val", "")
                if vt in entity_name_set or vt in {"String", "Boolean", "Decimal", "Integer", "Date", "Float", "DateTime", "Any"}:
                    vt += "Value"
                if not hint and vt in value_types_added and value_types_added[vt] != dtype:
                    vt = f"{cname}{vt}"
                if desc:
                    value_type_descs.setdefault(vt, desc)
                if vt in value_types_added and value_types_added[vt] != dtype:
                    # A shared coded ValueType can span numerical and text storage.
                    value_types_added[vt] = "String"
                else:
                    value_types_added[vt] = dtype
                rname = _unique_name(_snake_case(col), used_rel_names)
                cdef["relationships"].append({
                    "name": rname, "roles": [{"concept": vt}], "multiplicity": "ManyToOne",
                    "verbalizes": [f"{{{cname}}} has {rname} {{{vt}}}"],
                })
                expr = f"{dsk}.{col}"
                role_index[cname, dsk, col] = (rname, vt)
                if col in pk_cols:
                    by_col[col] = {"relationship": rname, "expression": expr}
                else:
                    children.append({"relationship": rname, "object_mapping": {"concept": vt, "expression": expr}})
            refs = [by_col[col] for col in pk_cols]
            cdef.setdefault("identify_by", [rm["relationship"] for rm in refs])
            obj = {"referent_mappings": refs}
            object_refs[cname, dsk] = refs
            cm_entry["object_mappings"].append(obj)
            if children:
                cm_entry.setdefault("link_mappings", []).append({"object_mapping": obj, "children": children})
        concept_mappings.append(cm_entry)

    annotations = []
    conditional = []
    polysemous = set()
    target_names = {tid: [name] for tid, name in term_to_entity_name.items()}
    for tid, mappings in maps_by_term.items():
        for m in mappings:
            dsk = _match_table_to_inventory(str(m.get("table") or ""), inventory)
            owner = term_to_entity_name.get(tid) or ds_to_entity_name.get(dsk)
            if not owner or (owner, dsk) not in object_refs:
                continue
            refs = object_refs[owner, dsk]
            cols = {col.lower(): col for col, _ in inventory[dsk]["columns"]}
            for piece in _column_parts(m.get("column")):
                col = cols.get(piece.lower()) or cols.get(_field_name(piece))
                role = role_index.get((owner, dsk, col))
                if not role:
                    continue
                relname, vt = role
                target = f"{owner}.{relname}"
                target_names.setdefault(str(m.get("id")), []).append(target)
                if tid not in term_to_entity_name:
                    target_names.setdefault(tid, []).append(vt)
                predicates = _conditions(m)
                if predicates:
                    if tid in term_to_entity_name:
                        rule = {"target": owner, "roles": {owner: refs[0]["expression"]}}
                    else:
                        rule = {"target": target, "roles": {owner: refs[0]["expression"], vt: f"{dsk}.{col}"}}
                    rule["when"] = " AND ".join(predicates)
                    if rule not in conditional:
                        conditional.append(rule)
                    polysemous.add((dsk, col))
    for ds in datasets_yaml:
        for fld in ds["fields"]:
            if (ds["name"], fld["name"]) in polysemous:
                fld["custom_extensions"] = [{"vendor_name": "EOB", "data": '{"polysemous":true}'}]

    # Add EntityType hierarchy (`extends`) & concept-to-concept relationships from EvoOntology relations
    for r in store["relations"]:
        if not isinstance(r, dict):
            continue
        s_ent = term_to_entity_name.get(str(r.get("source") or ""))
        t_ent = term_to_entity_name.get(str(r.get("target") or ""))
        if not s_ent or not t_ent or s_ent == t_ent:
            continue
        rtype = str(r.get("relation_type") or "").lower()
        if rtype == "derivation":
            continue
        if rtype == "hierarchy":
            exts = entity_defs[s_ent].setdefault("extends", [])
            if t_ent not in exts:
                exts.append(t_ent)
        else:
            rname = _snake_case(str(r.get("id") or f"rel_{t_ent}"))
            existing_names = {x["name"] for x in entity_defs[s_ent]["relationships"]}
            if rname not in existing_names:
                entity_defs[s_ent]["relationships"].append(
                    {
                        "name": rname,
                        "roles": [{"concept": t_ent}],
                        "multiplicity": "ManyToOne",
                        "verbalizes": [f"{{{s_ent}}} relates to {{{t_ent}}}"],
                        "description": str(r.get("description") or "")[:200],
                    }
                )

    for vt_name, base_type in sorted(value_types_added.items()):
        vt_obj: dict[str, Any] = {"concept": vt_name, "type": "ValueType", "extends": [base_type]}
        if vt_name in value_type_descs:
            vt_obj["description"] = value_type_descs[vt_name]
        concepts_list.append(vt_obj)
    for cname in sorted(entity_defs):
        concepts_list.append(entity_defs[cname])

    concept_index = {c["concept"]: c for c in concepts_list}
    for c in concepts_list:
        for rel in c.get("relationships", []):
            concept_index[f"{c['concept']}.{rel['name']}"] = rel
    for constraint in store["constraints"]:
        targets = target_names.get(str(constraint.get("target") or ""), [])
        text = str(constraint.get("description") or "").strip()
        # Explicit SQL expressions belong in requires. Retain prose as an EOB caveat.
        sql = constraint.get("predicate") or constraint.get("sql_expression") or constraint.get("expression")
        if not sql and re.match(r"""^(?:"[^"]+"|[A-Za-z_]\w*)(?:\.[A-Za-z_]\w*)?\s*(?:[=<>!]|IS\s|IN\s*\(|BETWEEN\s|LIKE\s)""", text, re.I):
            sql = text
        for target in dict.fromkeys(targets):
            obj = concept_index.get(target)
            if obj is None:
                continue
            if isinstance(sql, str) and sql.strip():
                rules = obj.setdefault("requires", [])
                if sql not in rules:
                    rules.append(sql)
            if text and text != sql:
                annotations.append({"target": target, "description": text, "nl_only": True})

    ont_yaml = {
        "version": "0.2.0.dev0",
        "name": ont_name,
        "ontology": concepts_list,
    }
    mp_yaml = {
        "version": "0.2.0.dev0",
        "name": f"{_snake_case(unit)}_mapping",
        "ontology_ref": {"name": ont_name, "iri": f"./{unit}.ontology.yaml"},
        "semantic_model_ref": {"name": _snake_case(unit), "iri": f"./{unit}.semantic_model.yaml"},
        "concept_mappings": concept_mappings,
        "custom_extensions": [
            {
                "vendor_name": "EOB",
                "data": json.dumps(
                    {
                        **({"conditional_mappings": conditional} if conditional else {}),
                        **({"annotations": annotations} if annotations else {}),
                        "eob_version": "0.2",
                        "provenance": {"method": "evo_coldstart", "author": model_label},
                    },
                    ensure_ascii=False,
                ),
            }
        ],
    }

    (out_dir / f"{unit}.semantic_model.yaml").write_text(
        yaml.safe_dump(sm_yaml, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    (out_dir / f"{unit}.ontology.yaml").write_text(
        yaml.safe_dump(ont_yaml, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    (out_dir / f"{unit}.mapping.yaml").write_text(
        yaml.safe_dump(mp_yaml, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return {
        "datasets": len(datasets_yaml),
        "joins": len(sm_rels),
        "metrics": len(sm_metrics),
        "entities": len(entity_defs),
        "value_types": len(value_types_added),
        "concept_mappings": len(concept_mappings),
        "conditional_mappings": len(conditional),
        "constraints": sum(len(obj.get("requires", [])) for obj in concept_index.values()),
        "annotations": len(annotations),
        "unmatched_tables": sorted({str(m.get("table")) for m in store["mappings"] if not _match_table_to_inventory(str(m.get("table") or ""), inventory)}),
    }
