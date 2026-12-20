from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import openpyxl
import pyarrow as pa
import pytest

from witnessgraph.direct import build_direct
from witnessgraph.evidence.ddl import parse_ddl
from witnessgraph.evidence.scopes import deduplicate, observation
from witnessgraph.ir import Completeness as C, EvidenceState as E, ObservationScope as S, Evidence
from witnessgraph.recovery import recover, delimited
from witnessgraph.recovery.detect import compose_header, kind
from witnessgraph.recovery.folding import compile_physical_family, fold_families, LogicalSourceView
from witnessgraph.recovery.layouts import unpivot_candidates, unpivot_group
from witnessgraph.recovery.tables import Accounting
from witnessgraph.recovery.xlsx import _metadata
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.gates import Gates


def load(root,**files):
    for name,raw in files.items():
        (root/name).write_bytes(raw if isinstance(raw,bytes) else raw.encode())
    return recover(SourceRegistry(root).scan())


def test_short_shards_and_in_memory_blanks(tmp_path,monkeypatch):
    monkeypatch.setattr(delimited,"_read_arrow",lambda *_:pytest.fail("unnecessary second scan"))
    ds = load(tmp_path,**{"a.csv":"x,y\n1,2\n,\n3,4\n","b.csv":"x,y\n4,5\n","c.csv":"x,y\n"})
    assert ds["a.csv"].tables[0].row_ids.to_pylist()==[1,3]
    assert ds["a.csv"].counts.blanks==1
    assert ds["c.csv"].completeness==C.SCHEMA_ONLY


def test_embedded_header_and_rejected_body_indices(tmp_path):
    r = load(tmp_path,**{"v.csv":'"field\nname",b\n1,"x\ny"\nwrong\n3,last\n'})["v.csv"]
    assert r.tables[0].data.column(0).to_pylist()==["1","3"]
    assert r.tables[0].row_ids.to_pylist()==[1,3] and r.counts.rejected==1


def test_late_latin1_and_text_decoding(tmp_path):
    raw = b'a,b\n'+b'1,field\n'*12000+b'2,\x81\n'
    d = load(tmp_path,**{"a.csv":raw,"q.sql":b"--\x92"})
    assert d["a.csv"].tables[0].reader.encoding=="latin-1"
    assert d["q.sql"].metadata["lines"]==["--’"]


def test_rank_and_consecutive_titles(tmp_path):
    r = load(tmp_path,**{"a.csv":"One\nTwo\nThree\nFour\n,A,,B,\nid,x,y,x,y\nq,1,2,3,4\n"})["a.csv"]
    assert r.tables[0].block.depth==2 and r.tables[0].headers[2].path==("A","y")
    assert r.counts.titles==4


def test_kind_and_short_period_header(tmp_path):
    assert kind(True)=="bool"
    assert all(kind(x)=="text" for x in ("1_2","inf","nan",float("nan")))
    r=load(tmp_path,**{"a.csv":"country,2020,2021,2022\na,1,2,3\nb,2,4,5"})["a.csv"]
    assert r.tables[0].names==("country","2020","2021","2022")


def test_namespaced_sheet_and_2d_merges():
    data=BytesIO()
    xml=b'''<x:worksheet><x:row><x:c r="A1"><x:f>1</x:f><x:v></x:v></x:c>
      <x:c r="B1"><x:f>2</x:f><x:is><x:t>ok</x:t></x:is></x:c></x:row>
      <x:mergeCell ref="A1:B3"/></x:worksheet>'''
    with ZipFile(data,"w") as z:
        z.writestr("sheet.xml",xml)
    with ZipFile(data) as z:
        merges,missing=_metadata(z,SimpleNamespace(_worksheet_path="/sheet.xml"))
    assert merges==[(0,0,2),(1,0,2),(2,0,2)] and missing==["A1"]


def test_scoped_formula_cache_and_trailing_note(tmp_path):
    w=openpyxl.Workbook()
    s=w.active
    for row in [["x","y","z"],[1,2,"=A2"],["metadata"],[],["id","a","b"],[2,3,4]]:
        s.append(row)
    w.save(tmp_path/"s.xlsx")
    r=load(tmp_path)["s.xlsx"]
    assert r.counts.footers==1 and r.tables[0].tags["FORMULA_CACHE_MISSING"]==["C2"]
    assert "FORMULA_CACHE_MISSING" not in r.tables[1].tags


def test_many_members_dictionary_and_optional_provenance(tmp_path):
    t=load(tmp_path,**{"p.tsv":"x\ty\n1\t2\n"})["p.tsv"].tables[0]
    tables=[replace(t,source=replace(t.source,path=f"t{i}.tsv")) for i in range(260)]
    family,=fold_families(tables)
    projected=LogicalSourceView(family).scan(["x"],provenance=("__wg_file_id",)).combine_chunks()
    assert projected.num_columns==2 and len(projected["__wg_file_id"].chunk(0).dictionary)==260


def test_tsv_header_only_and_literal_glob(tmp_path):
    d=load(tmp_path,**{"p0.tsv":"a\tb\n","p1.tsv":"a\tb\n1\t2\n"})
    f,=fold_families([v.tables[0] for v in d.values()])
    b,=compile_physical_family(f,tmp_path,lambda _:d)
    assert len(b.members)==2 and b.contributions["p0.tsv"]==0
    r=load(tmp_path,**{"a[?].tsv":"x\ty\n1\t2\n"})["a[?].tsv"]
    b,=compile_physical_family(fold_families(r.tables)[0],tmp_path,lambda _:[])
    b.verify(tmp_path,lambda _:[],b.contributions)


def test_json_mixed_types_and_empty_struct(tmp_path):
    t=load(tmp_path,**{"v.json":'[{"DOUBLE":1,"a":{}},{"DOUBLE":"1","a":{}}]'})["v.json"].tables[0]
    assert t.data["DOUBLE"].to_pylist()==["1",'"1"']
    assert t.data["a"].to_pylist()==["{}","{}"] and len(t.tags["encoded"])==2


def test_period_formats_sentinels_and_conflicting_names(tmp_path):
    d=load(tmp_path,**{"a.csv":"period,value,Q1,Q2,Q3,Q4\na,old,1,2,NA,4\n"})
    t=d["a.csv"].tables[0]
    plan,=unpivot_candidates(t)
    t.data=t.data.set_column(2,"Q1",pa.array([1]))
    long=unpivot_group(t,plan)
    assert long["period"].to_pylist()==["a"]*4 and long["value_"].to_pylist()==["1","2","NA","4"]
    for labels in (["FY2020","FY2021","FY2022","FY2023"],[f"2020-Q{i}" for i in range(1,5)],
                   [f"2020/0{i}" for i in range(1,5)]):
        assert unpivot_candidates(replace(t,headers=compose_header([["a","b",*labels]],6)))
    assert not unpivot_candidates(replace(t,headers=compose_header([["a","b","1001","1002","1003","1004"]],6)))


def test_completeness_lattice_and_negative_counts(tmp_path,monkeypatch):
    (tmp_path/"a.csv").write_text("a,b\n1,2\n")
    monkeypatch.chdir(tmp_path)
    registry=SourceRegistry(".").scan(completeness=C.SAMPLE)
    ref=registry.sources["a.csv"]
    with pytest.raises(ValueError,match="upgrade"):
        registry.locate(ref,{},C.PARTIAL)
    result=recover(registry)["a.csv"]
    result.counts.conversion_errors=1
    assert result.completeness==C.SAMPLE
    assert replace(result,status="REGISTERED_CODE").completeness==C.ABSENT
    for key in ("headers","blanks","conversion_errors"):
        with pytest.raises(ValueError,match="negative"):
            Accounting(**{key:-1},titles=1,physical=int(key=="conversion_errors")).check()


def test_ddl_inline_drop_and_escape_strings():
    schema=parse_ddl(r"""CREATE TABLE "T" (identity integer, generated text DEFAULT E'it\'s; fine',
            x text CONSTRAINT uq UNIQUE, y int CONSTRAINT pos CHECK(y>0) NOT VALID);
            ALTER TABLE "T" DROP CONSTRAINT uq,DROP CONSTRAINT pos;""")
    t=schema.resolve("t").bind(["IDENTITY","Generated","X","Y"])
    assert t.bindable_columns==("identity","generated","x","y")
    assert not t.unique and not t.checks


def test_unresolved_external_fk_and_unsupported_ddl():
    s=parse_ddl("""CREATE TABLE a (status ENUM ('x','y'),id int REFERENCES ext);
        ALTER TABLE a RENAME COLUMN id TO k, ALTER COLUMN status TYPE text;
        CREATE TABLE b AS SELECT * FROM a; CREATE TABLE c PARTITION OF a DEFAULT;
        CREATE TABLE d (LIKE a, x INT, EXCLUDE USING gist(x WITH =));""")
    assert len(s.unsupported)==5 and not s.resolve("a").foreign_keys
    assert not s.resolve("a").enums and s.resolve("d").ddl_columns==("x",)


def test_scope_dedup_consistency():
    e=observation(claim="k",root="r",anchors=["a"],test="t",scope=S.LOGICAL,completeness=C.SAMPLE,
                  scope_hash="s",state=E.SUPPORTED)
    with pytest.raises(ValueError,match="incompatible"):
        deduplicate([e,replace(e,scope=S.PHYSICAL)])


def test_declared_conflict_is_evidence_not_gate_failure(tmp_path):
    (tmp_path/"ddl.sql").write_text("CREATE TABLE t (id int PRIMARY KEY);")
    (tmp_path/"t.csv").write_text("ID\n1\n1\n")
    (tmp_path/"extra.csv").write_text("k\n1\n")
    result=build_direct(SourceRegistry(tmp_path).scan())
    assert any(isinstance(x,Evidence) and x.state==E.CONTRADICTED for x in result.graph.objects)
    Gates(result.graph,result.registry).native()
