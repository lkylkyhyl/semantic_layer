from dataclasses import replace
from fnmatch import filter as fnfilter
import json

import openpyxl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from witnessgraph.registry import SourceRegistry
from witnessgraph.recovery import recover
from witnessgraph.recovery.columnar import unnest
from witnessgraph.recovery.detect import compose_header
from witnessgraph.recovery.folding import (FamilyType, LogicalSourceView, PhysicalBinding,
    PhysicalFileFamily, canonical_events, compile_physical_family, fold_families)
from witnessgraph.recovery.layouts import unpivot_candidates, unpivot_group
from witnessgraph.ir import Completeness
from witnessgraph.evidence.ddl import parse_ddl


def lake(tmp_path, **files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return recover(SourceRegistry(tmp_path).scan())


def test_csv_quoted(tmp_path):
    r = lake(tmp_path, **{"a.csv": 'Title\n\nx;y\n"1;2";"a\nb"\n03;\n'})["a.csv"]
    t, = r.tables
    assert t.reader.delimiter == ";" and t.rows == 2 and t.block.start == 2
    assert t.data.to_pydict() == {"x": ["1;2", "03"], "y": ["a\nb", ""]}
    assert r.counts.check().physical == 5 and r.counts.blanks == 1


def test_encodings_and_empty(tmp_path):
    results = lake(tmp_path, **{"zero.csv": "", "tab.csv": b"x\ty\n\x92\t2\n", "l.csv": b"x,y\n\x81,4"})
    assert results["zero.csv"].status == "EMPTY_NO_HEADER"
    t = results["tab.csv"].tables[0]
    assert t.reader.delimiter == "\t" and t.data[0][0].as_py() == "’"
    assert results["l.csv"].tables[0].reader.encoding == "latin-1"


def test_headerless_and_single_column(tmp_path):
    rs = lake(tmp_path, **{"a.csv": "1;2\n3;4\n", "b.csv": "id\n1\n2", "c.csv": "a,b"})
    assert rs["a.csv"].tables[0].block.depth == 0 and rs["a.csv"].counts.accepted == 2
    assert rs["b.csv"].tables[0].data.to_pydict() == {"id": ["1", "2"]}
    assert rs["c.csv"].completeness == Completeness.SCHEMA_ONLY


def test_late_reject_not_complete(tmp_path):
    r = lake(tmp_path, **{"a.csv": "x,y\n" + "a,b\n"*200 + "bad\n"})["a.csv"]
    assert r.counts.rejected == 1 and r.counts.physical == 202
    assert r.completeness == Completeness.PARTIAL


def test_late_encoding(tmp_path):
    r = lake(tmp_path, **{"t.csv": b"x,y\n" + b"a,b\n"*4000 + b"\x92,3\n"})["t.csv"]
    assert r.tables[0].reader.encoding == "cp1252" and r.counts.accepted == 4001


def test_two_blocks_and_caption(tmp_path):
    r = lake(tmp_path, **{"a.csv": "Caption,,\n,,\nx,y,z\n1,2,3\n,,\nOther,,\na,b,c\n4,5,6\n"})["a.csv"]
    assert [t.names for t in r.tables] == [("x","y","z"), ("a","b","c")]
    assert r.counts.physical == 8 and r.counts.accepted == 2 and r.counts.metadata == 6


def test_variable_width_blocks(tmp_path):
    r = lake(tmp_path, **{"a.csv": "x,y\n1,2\n\na,b,c\n4,5,6\n"})["a.csv"]
    assert [(t.rows, t.block.width) for t in r.tables] == [(1, 2), (1, 3)]
    assert r.counts.physical == 5


def test_multi_header_bounded_fill():
    rows = [["", "A", "", "B", "", ""], ["t", "x", "y", "x", "y", "z"]]
    h = compose_header(rows, 6)
    assert h[2].path == ("A","y") and h[4].path == ("B","y") and h[5].path == ("","z")
    h = compose_header([["A","", ""], ["x","y","z"]], 3)
    assert h[2].path == ("","z")
    h = compose_header([["Amount","Amount",""]], 3)
    assert h[0].name != h[1].name and h[0].raw == h[1].raw and h[2].ordinal == 2


def test_periods_and_null_cells(tmp_path):
    r = lake(tmp_path, **{"t.csv": "town,2019,2020,2021,2022\nA,1,2,3,4\n"})["t.csv"]
    t = r.tables[0]
    t.data = t.data.set_column(3,"2021",pa.array([None],type=pa.string()))
    plan, = unpivot_candidates(t)
    long = unpivot_group(t, plan)
    assert long["column_ordinal"].to_pylist() == [1,2,3,4] and long["value"].null_count == 1
    assert plan.suppress_join == {1,2,3,4}
    assert not unpivot_candidates(t, eligible=[0,1,2,3])


def test_period_eligibility(tmp_path):
    t = lake(tmp_path, **{"x.csv":"a,b,c,Jan,Feb,Mar,Apr\n1,2,3,4,5,6,7"})["x.csv"].tables[0]
    assert not unpivot_candidates(t)
    assert unpivot_candidates(t, eligible=[1,2,3,4,5,6])[0].labels == (1,2,3,4)
    assert not unpivot_candidates(replace(t, types=("","","","number","date","number","number")), eligible=range(3,7))


def test_repeated_groups(tmp_path):
    t = lake(tmp_path, **{"x.csv":"Title,,,,\n,A,,B,\nid,f,v,f,v\nx,*,1,*,2\n"})["x.csv"].tables[0]
    plan, = unpivot_candidates(t)
    long = unpivot_group(t, plan)
    assert long["group_label"].to_pylist() == ["A", "B"] and long["v"].to_pylist() == ["1","2"]


def test_xlsx_xml_and_readme(tmp_path):
    book = openpyxl.Workbook()
    s = book.active
    s.title = "obs"
    s.append(["Title"])
    s.append([])
    s.append(["", "A", None, "B", None])
    s.merge_cells("B3:C3")
    s.merge_cells("D3:E3")
    s.append(["t", "val", "ok", "val", "ok"])
    s.append([1, 2, True, "=A5+B5", False])
    note = book.create_sheet("README")
    note.append(["One descriptive line"])
    book.save(tmp_path / "test.xlsx")
    r = lake(tmp_path)["test.xlsx"]
    assert len(r.tables) == 1
    assert r.tables[0].headers[2].path == ("A", "ok")
    assert r.tables[0].tags["FORMULA_CACHE_MISSING"] == ["D5"]
    assert r.metadata["sheets"][1]["layout"] == "DOCUMENT"
    assert r.counts.check().physical == 6


def test_json_nested_null_missing(tmp_path):
    records = [{"a":[],"b":{"x":3}}, {"a":None}, {}, {"a":[4,5]}]
    r = lake(tmp_path, **{"t.json":json.dumps(records)})["t.json"]
    assert r.metadata["stats"]["a"] == dict(null=1, empty_array=1, missing=1)
    assert unnest(r.tables[0], "a").to_pydict() == {"__wg_parent":[3,3], "__wg_ordinal":[0,1], "a":[4,5]}
    assert r.tables[0].scan()["b"][0].as_py() == {"x":3}


def test_dictionary_and_inert_code(tmp_path):
    rs = lake(tmp_path, **{"dict.json":'{"A":1, "B":2}', "r.py":"raise RuntimeError", "a.npz":b"binary",
                             "note.md":"# Title\n## Child"})
    assert rs["dict.json"].tables[0].scan().to_pydict() == {"key":["A","B"],"value":[1,2]}
    assert rs["r.py"].status == "REGISTERED_CODE"
    assert rs["a.npz"].status == "REGISTERED_UNSUPPORTED"
    assert rs["note.md"].metadata["headings"][-1] == (2,2,"Child")


def test_lazy_parquet(tmp_path):
    pq.write_table(pa.table({"a":[1,2,3],"b":[[1],[],None]}),tmp_path/"p.parquet",row_group_size=2)
    p = lake(tmp_path)["p.parquet"]
    assert p.metadata["row_groups"] == [2,1] and p.tables[0].data is None
    assert p.tables[0].scan(["b"]).to_pydict() == {"b":[[1],[],None]}


def family(tmp_path, *records):
    rs = lake(tmp_path, **{f"part{i}.csv":"key,label\n"+s for i,s in enumerate(records)})
    f, = fold_families([r.tables[0] for r in rs.values()])
    return LogicalSourceView(f)


def test_bag_without_identity(tmp_path):
    src = family(tmp_path,"1,a\n1,a","1,a\n1,a")
    assert src.rows == 4 and src.scan().num_rows == 4
    assert canonical_events(src).kind == FamilyType.REPLICATES and canonical_events(src).data is None


def test_overlap_no_implicit_dedup(tmp_path):
    src = family(tmp_path,"1,a\n2,b","2,b\n3,c")
    e = canonical_events(src,["key"])
    assert e.kind == FamilyType.OVERLAPPING_WINDOWS and e.overlap == 1 and e.data is None
    e = canonical_events(src,["key"],certified=True)
    assert e.data.num_rows == 3 and len(e.data["__wg_lineage"][1].as_py()) == 2


def test_version_conflict(tmp_path):
    src = family(tmp_path,"1,a","1,b")
    e = canonical_events(src,["key"],certified=True)
    assert e.conflicts == 1 and e.data is None
    e = canonical_events(src,["key"],certified=True,priority={"part0.csv":1,"part1.csv":2})
    assert e.kind == FamilyType.SNAPSHOT_VERSIONS and e.data["label"].to_pylist() == ["b"]


def test_disjoint_and_related(tmp_path):
    src = family(tmp_path,"1,a","2,b")
    assert canonical_events(src, related=True).kind == FamilyType.RELATED_SOURCES
    assert canonical_events(src).kind == FamilyType.UNRESOLVED
    assert canonical_events(src,["key"],certified=True).kind == FamilyType.DISJOINT_PARTITIONS


def test_glob_false_friend(tmp_path):
    rs = lake(tmp_path, **{"a/q.csv":"x\n1","a/p.csv":"x\n2","a/b/r.csv":"x\n3"})
    members = tuple(v.tables[0] for v in rs.values() if v.source.path.count("/") == 1)
    resolve = lambda pat: fnfilter(rs.keys(),pat)
    with pytest.raises(ValueError):
        PhysicalBinding("a/*.csv", members).verify(tmp_path,resolve,{"a/q.csv":1,"a/p.csv":1})
    assert len(compile_physical_family(PhysicalFileFamily(members,"*"),tmp_path,resolve)) == 2


def test_reader_member_contributions(tmp_path):
    src = family(tmp_path,"1,a","2,b\n3,c")
    resolve = lambda p: fnfilter(src.family.manifest,p)
    binding, = compile_physical_family(src.family,tmp_path,resolve)
    binding.verify(tmp_path,resolve,binding.contributions)
    with pytest.raises(ValueError):
        binding.verify(tmp_path,resolve,{"part0.csv":2,"part1.csv":1})


def test_ddl_and_special_chars():
    ddl = """CREATE TYPE public.state AS ENUM ('ready', 'a,b', 'it''s');
    CREATE TABLE public.t (id INT, "x,y" decimal(10,2), "unnamed:_32" text,
    status public.state NOT NULL, CONSTRAINT uq UNIQUE(status, id),
    CHECK ((id > 0 AND id < 9) OR status='a,b'));
    ALTER TABLE ONLY public.t ADD CONSTRAINT pk PRIMARY KEY ("x,y",id);
    CREATE TABLE other (a numeric(10,2), b int, c int UNIQUE CHECK(c > 0));
    ALTER TABLE other ADD CONSTRAINT fk FOREIGN KEY (b,a) REFERENCES public.t (id,"x,y") MATCH FULL,
      ALTER COLUMN b SET NOT NULL;
    """
    s = parse_ddl(ddl)
    t = s.resolve("t").bind(["id","x,y","status"])
    assert t.primary_key == ("x,y","id") and t.not_null == {"id","x,y","status"}
    assert t.unique == [("status","id")] and t.enums["status"] == ("ready","a,b","it's")
    assert "OR" in t.checks[0] and t.unavailable_columns == ("unnamed:_32",)
    u = s.resolve("other")
    assert u.foreign_keys[0].pairs == (("b","id"),("a","x,y")) and u.foreign_keys[0].match == "FULL"
    assert u.not_null == {"b"} and u.unique == [("c",)] and u.checks == ["c > 0"]


def test_inline_fk_and_default():
    s = parse_ddl("""CREATE TABLE A (id integer PRIMARY KEY, code text DEFAULT 'a; b');
       CREATE TABLE b (a int REFERENCES A ON DELETE CASCADE, note text);
       ALTER TABLE b ADD COLUMN x int NOT NULL;""")
    fk, = s.tables["b"].foreign_keys
    assert fk.pairs == (("a","id"),) and fk.actions == "ON DELETE CASCADE"
    assert s.tables["b"].not_null == {"x"}


def test_latest_version_is_internally_inconsistent(tmp_path):
    src = family(tmp_path,"1,a","1,b\n1,c")
    e = canonical_events(src,["key"],certified=True,priority={"part0.csv":1,"part1.csv":2})
    assert e.conflicts == 1 and e.data is None and e.logical.rows == 3


def test_conflict_in_obsolete_version_has_unique_resolution(tmp_path):
    src = family(tmp_path,"1,a\n1,b","1,c")
    e = canonical_events(src,["key"],certified=True,priority={"part0.csv":1,"part1.csv":2})
    assert e.data["label"].to_pylist() == ["c"] and len(e.data["__wg_lineage"][0].as_py()) == 3


def test_schema_evolution_preserves_absent_column_and_path(tmp_path):
    a = "key,b,c,d,e,f,g,h,i"
    b = a+",optional"
    rows = lake(tmp_path,**{"v1/a.csv":a+"\n1,2,3,4,5,6,7,8,9\n", "v2/a.csv":b+"\n1,2,3,4,5,6,7,8,9,\n"})
    family_, = fold_families([x.tables[0] for x in rows.values()])
    data = LogicalSourceView(family_).scan()
    assert data["__wg_file_id"].to_pylist()==["v1/a.csv","v2/a.csv"]
    assert data["__wg_field_absent"].to_pylist()==[["optional"],[]]
    assert data["optional"].to_pylist()==[None,""]
    assert data["__wg_version"].to_pylist()==[0,1]


def test_incompatible_units_across_schema_versions(tmp_path):
    rs = lake(tmp_path, **{f"part{i}.csv":"id,v\n1,2\n" for i in range(3)})
    tables = [x.tables[0] for x in rs.values()]
    tables[1].units = (None,"kg")
    tables[2].units = (None,"lb")
    grouped = fold_families(tables)
    assert sorted(len(g.members) for g in grouped)==[1,2]


def test_null_event_identity_remains_bag(tmp_path):
    src = family(tmp_path,"1,c","2,d")
    t = src.family.members[1]
    t.data = t.data.set_column(0,"key",pa.array([None],type=pa.string()))
    assert canonical_events(src,["key"],certified=True).data is None


def test_glob_suffix_does_not_overlap_prefix(tmp_path):
    rs = lake(tmp_path, **{"t1.csv":"v\n1","t11.csv":"v\n2"})
    members = tuple(item.tables[0] for item in rs.values())
    bindings = compile_physical_family(PhysicalFileFamily(members,"t*"),tmp_path,lambda p:fnfilter(rs,p))
    assert len(bindings) == 1 and bindings[0].path=="t1*.csv"


def test_quoted_literal_never_drops_last_record(tmp_path):
    t = lake(tmp_path, **{"x.csv":'a,b\n1,3"\n2,z\n'})["x.csv"]
    assert t.counts.accepted == 2 and t.counts.rejected == 0
    assert t.tables[0].data["b"].to_pylist()==['3"','z']


def test_unclosed_multiline_is_one_reject(tmp_path):
    t = lake(tmp_path, **{"x.csv":'a,b\n1,2\n2,"unterminated\n3,4\n'})["x.csv"]
    assert (t.counts.physical,t.counts.accepted,t.counts.rejected)==(3,1,1)
    assert t.completeness==Completeness.PARTIAL


def test_invalid_quoting_isolated_with_locations(tmp_path):
    t = lake(tmp_path, **{"x.csv":'a,b\n1,2\n"bad"z,3\n4,5\n'})["x.csv"]
    assert t.counts.rejected == 1 and t.tables[0].row_ids.to_pylist() == [1,3]


def test_short_footer_is_not_rejected_twice(tmp_path):
    r = lake(tmp_path, **{"a.csv":"x,y\n1,2\nNotes: end\n"})["a.csv"]
    assert r.counts.check().footers==1 and r.counts.rejected==0 and r.counts.accepted==1


def test_mixed_numeric_headerless_and_rank(tmp_path):
    r = lake(tmp_path, **{"a.csv":"A,1\nB,2\nC,3\n"})["a.csv"]
    t = r.tables[0]
    assert t.rows == 3 and t.block.depth==0
    assert r.alternatives and all(t.reader.rank>=other.rank for other in r.alternatives)


def test_late_width_error_retains_position(tmp_path):
    r = lake(tmp_path, **{"x.csv":"x,y\n"+"1,2\n"*160+"bad\n3,4\n"})["x.csv"]
    assert r.counts.rejected == 1 and r.tables[0].row_ids[-1].as_py()==162


def test_header_skip_bound_is_local_to_each_block(tmp_path):
    r = lake(tmp_path, **{"a.csv":"x,y\n"+"1,2\n"*35+"\n"+"a,b\n"+"3,4\n"*80})["a.csv"]
    assert [t.rows for t in r.tables] == [35,80]
    assert r.counts.rejected == 0 and r.counts.check().physical==118
