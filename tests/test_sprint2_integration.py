"""Cross-layer regressions for bound schemas, logical occurrences and compiler replay."""
from dataclasses import replace
from decimal import Decimal
import json

import duckdb
import pyarrow as pa
import pytest

from witnessgraph import registry
from witnessgraph.build import build, compile_burr, compile_ob
from witnessgraph.candidates.joins import measure
from witnessgraph.candidates.keys import Context, Relation
from witnessgraph.compiler.readback import prepare
from witnessgraph.direct import build_direct
from witnessgraph.evidence.ddl import parse_ddl
from witnessgraph.evidence.scopes import observation
from witnessgraph.ir import (Backbone, Completeness as C, ConflictWitness, Evidence, EvidenceState as E,
                             ObservationScope as S, make)
from witnessgraph.recovery import recover, delimited
from witnessgraph.runtime.gates import Gates
from witnessgraph.solver.cegis import WitnessCEGIS, Status
from witnessgraph.solver.factors import score, tabulate
from wg_experiments.validation import leakage
from wg_experiments.validation.go_gate import gate_verdict, loss_audit
from wg_experiments.validation.cases.helpers import files, model, pair, views
from wg_experiments.validation.official import OfficialOB


def test_blank_positions_in_hash_chunks_and_bulk_scan(tmp_path,monkeypatch):
    monkeypatch.setattr(registry,"HASH_CHUNK",3)
    monkeypatch.setattr(delimited,"_read_arrow",lambda *args:pytest.fail("second CSV scan"))
    inputs = files(tmp_path,{"a.csv":"x,y\r\n1,a\r\n\r\n2,b\r\n,\r\n3,c\r\n",
                             "b.csv":'x,y\n4,"a\n\nb"\n\n5,"c"\n'})
    data = recover(inputs)
    assert inputs.csv_blanks["a.csv"].tolist()==[2] and inputs.csv_blanks["b.csv"].tolist()==[2]
    assert data["a.csv"].tables[0].row_ids.to_pylist()==[1,3,5]
    assert data["a.csv"].counts.blanks==2
    b = data["b.csv"].tables[0]
    assert b.row_ids.to_pylist()==[1,3] and b.scan()["y"].to_pylist()==["a\n\nb","c"]


def test_late_prose_after_a_gap_is_accounted(tmp_path):
    raw = "id,region\n"+"".join(f"{i},abc\n" for i in range(140))
    data = recover(files(tmp_path,{"x.csv":raw+",\nProvisional estimates,\nSource report,\n"}))["x.csv"]
    assert data.counts.footers==2 and data.counts.blanks==1 and data.tables[0].rows==140
    assert data.counts.physical==144 and data.tables[0].reader.block.stop==141


def test_json_scalar_array_and_nested_heterogeneity(tmp_path):
    inputs = files(tmp_path,{"simple.json":'[1,"1",null]',"deep.json":'[{"a":[1,"1"],"b":0.0015}]',
                             "empty.json":"[{},{}]"})
    with duckdb.connect() as db:
        db.execute("create temp table _wg_records as select 7 as sentinel")
        data = recover(inputs,db)
        assert db.sql("select sentinel from _wg_records").fetchall()[0]==(7,)
    simple,deep = [data[k+".json"].tables[0] for k in ("simple","deep")]
    assert simple.scan()["value"].to_pylist()==["1",'"1"',None]
    assert deep.scan()["a"].to_pylist()==[["1",'"1"']]
    assert deep.scan()["b"][0].as_py()==Decimal("0.0015")
    assert '$."a"[*]' in deep.tags["encoded"]
    assert data["empty.json"].tables[0].rows==2


def test_schema_argument_binds_without_mutation_and_does_not_close_caller(tmp_path):
    sql = "CREATE TABLE Transactions(Id INT PRIMARY KEY, amount INT);"
    schema = parse_ddl(sql)
    reg = files(tmp_path,{"transactions.tsv":"ID\tamount\n1\t4\n2\t7\n","definition.sql":sql})
    with duckdb.connect() as con:
        r = build(reg,schema=schema,con=con)
        assert con.sql("select 1").fetchall()[0]==(1,)
    assert r.schema.resolve("Transactions").bindings["id"]=="ID"
    assert not schema.resolve("Transactions").bindings
    assert len(views(r,"physical")[0].k)==len(views(r,"entity")[0].k)==1
    assert any(isinstance(o,Evidence) and o.state==E.DECLARED for o in r.graph.objects)


def test_match_full_is_refuted_without_any_target_observation(tmp_path):
    sql = """create table parent(a int,b int,primary key(a,b));
             create table child(x int,y int,foreign key(x,y) references parent(a,b) match full);"""
    reg = files(tmp_path,{"schema.sql":sql,"parent.csv":"a,b\n","child.csv":"x,y\n1,2\n"})
    recovered = recover(reg)
    left = pa.table({"x":[1],"y":pa.array([None],type=pa.int64())})
    recovered["child.csv"].tables[0].data = left
    d = build_direct(reg,recovered)
    assert any(isinstance(o,Evidence) and o.state==E.CONTRADICTED and o.claim=="child.fk0"
               for o in d.graph.objects)
    with pair(left.to_pydict(),{"a":[],"b":[]}) as (x,y):
        src = Relation("x","x",Context("x",C.COMPLETE,"s"),None,(),dict.fromkeys("xy"),x)
        dst = Relation("y","y",Context("y",C.SCHEMA_ONLY,"s"),None,(),dict.fromkeys("ab"),y)
        cols = (("x","a"),("y","b"))
        full = measure(src,dst,cols,declared=True,match="FULL")
        simple = measure(src,dst,cols,declared=True)
        assert full.partial==1 and full.evidence[-1].state==E.CONTRADICTED
        assert not simple.partial and simple.evidence[-1].state==E.UNOBSERVABLE


def test_union_retains_two_subject_maps_and_exposes_ambiguity(tmp_path):
    sql = "create table activity(id int primary key); create table activity_2(id int primary key);"
    r = model(tmp_path,sql=sql,activity="id\n1\n2",activity_2="id\n2\n3")
    union, = views(r,"horizontal_union")
    assert len(union.sources)==2
    obj = {o.id:o for o in r.graph.objects}
    assert obj[union.q].op=="UNION_ALL" and obj[union.slots[0][1]].backbone==Backbone.UNDERDETERMINED
    docs = compile_burr(r,None).project(r.graph).documents
    assert len({x["class"] for x in docs["classes"]})==1
    assert len({x["id"] for x in docs["classes"]})==2


def test_unique_measure_does_not_become_a_business_key(tmp_path):
    r = model(tmp_path,readings="price,volume\n1,1\n2,1\n3,1")
    entity, = views(r,"entity")
    assert entity.g and not entity.k


def test_ob_rejects_changed_native_match_totals_and_preserves_gaps(tmp_path):
    r = model(tmp_path/"src",region="id,code\n1,x\n2,y",sales="region_id,amount\n1,4\n,\n1,5\n2,7")
    compiler = compile_ob(r,OfficialOB(r.registry))
    target = tmp_path/"stage"
    plan = prepare(compiler,r.graph,target)
    links,expected = compiler.match_checks[0]
    report = compiler.validate(target)
    assert expected==sum(report["matches"][n] for n in links)==3
    assert sum(report["rows"].values())==5
    ds = plan.documents["semantic_model"]["datasets"]
    assert any(x.get("unique_keys") for x in ds) and not any(x.get("primary_key") for x in ds)
    compiler.match_checks = [(links,expected+1)]
    with pytest.raises(ValueError,match="relationship matches changed"):
        compiler.validate(target)


def test_sample_view_cannot_certify_verified_instance_and_untrusted_anchor(tmp_path):
    result = model(tmp_path,level=C.SAMPLE,t="id,code\n1,x\n2,y")
    g = result.graph
    view, = views(result,"physical")
    sample = observation(claim="identity",test="UCC",root=view.id,anchors=(view.id,),scope=S.LOGICAL,
                         completeness=C.COMPLETE,scope_hash=g.scopes[0],state=E.VERIFIED_INSTANCE)
    with pytest.raises(ValueError,match="incomplete observation"):
        Gates(replace(g,objects=(*g.objects,sample)),result.registry).native()
    w = make(ConflictWitness,check="domain",scope_hash=g.scopes[0],anchors=(view.q,),
             expected="one",observed="two",replay=view.q,support=())
    with pytest.raises(ValueError,match="unanchored"):
        Gates(replace(g,objects=(*g.objects,w)),result.registry).native()


def test_static_import_alias_and_simulated_trace(tmp_path,monkeypatch):
    monkeypatch.setattr(leakage,"ROOT",tmp_path)
    module = tmp_path/"witnessgraph"/"dynamic.py"
    module.parent.mkdir()
    module.write_text('from importlib import import_module as fetch\nfetch("openai.client")')
    with pytest.raises(AssertionError,match="dynamic"):
        leakage.imports()
    trace = tmp_path/"sample.trace"
    header = '7 landlock_restrict_self(5, 0) = 0\n7 openat(AT_FDCWD, "/dev/null", O_WRONLY) = 3</dev/null>\n'
    trace.write_text(header)
    assert leakage.analyze(trace)["external_writes"]==0
    trace.write_text(header+'7 socket(AF_UNIX, SOCK_STREAM, 0) = -1 EACCES\n')
    with pytest.raises(AssertionError,match="'network_sockets': 1"):
        leakage.analyze(trace)


def test_asymmetric_hub_with_independent_unsplit_oracle():
    """Assign leaves first, retaining a vector of bounds for the as-yet-unassigned hub."""
    names = sorted(f"p{i}" for i in range(25))
    ds = {**dict.fromkeys(names,(0,1)),"z":(0,1,2)}
    factors = [tabulate(ds,("z",f"p{i}"),lambda z,p,i=i:score(i=int((z+i)%3==p),utility=p))
               for i in range(25)]
    solution = WitnessCEGIS(ds,factors,limit=8).solve()
    assert solution.status==Status.OPTIMAL_VERIFIED and any(c["hubs"] for c in solution.components)
    # Bound on possible evidence for each still-available value of z. Explore both bit choices on a tie.
    suffix = [(0,0,0)]
    for name in reversed(names):
        suffix.append(tuple(suffix[-1][z]+int((z+int(name[1:]))%3<2) for z in ds["z"]))
    best,winners = -1,[]
    def visit(bits,counts):
        nonlocal best,winners
        if max(a+b for a,b in zip(counts,suffix[len(names)-len(bits)]))<best:
            return
        if len(bits)==len(names):
            if max(counts)>best:
                best,winners = max(counts),[]
            winners.extend((*bits,z) for z,value in enumerate(counts) if value==best)
            return
        i = int(names[len(bits)][1:])
        for p in ds[names[len(bits)]]:
            visit((*bits,p),tuple(counts[z]+int((z+i)%3==p) for z in ds["z"]))
    visit((),(0,0,0))
    opt = min(winners,key=lambda x:(-sum(x[:-1]),x))
    assert solution.score==score(i=best,utility=sum(opt[:-1]))
    assert solution.assignment==dict(zip(ds,opt))
    for k,values in zip(ds,zip(*winners)):
        assert (solution.backbone[k]==Backbone.DETERMINED)==(len(set(values))==1)

def test_loss_inventory_keeps_structured_projection_reasons(tmp_path):
    info = {"separate_datasets":["a.csv","b.csv"],"union":"retained in native graph"}
    rows = {"u":["STRUCTURAL_LOSS",info],"v":["STRUCTURAL_LOSS",dict(reversed(info.items()))],
            "source":["UNSUPPORTED","no rows"],"name":["RENAMED",None]}
    (tmp_path/"changes.json").write_text(json.dumps(rows))
    arm = dict(loss_log="changes.json",telemetry=dict(projection_losses=3),renamed=1)
    reasons = loss_audit(tmp_path,[arm])
    assert reasons.total()==3 and reasons["no rows"]==1
    assert json.loads(reasons.most_common(1)[0][0])==info


def test_phase1_verdict_requires_all_twenty_numbered_passes():
    gates = [dict(number=i, passed=True) for i in range(1, 21)]
    result = gate_verdict(gates)
    assert result["all_passed"] is result["passed"] is True
    assert result["passed_count"] == len(result["gates"]) == 20
    for incomplete in ([], gates[:-1], gates[:-1]+[gates[0]], gates+[gates[0]]):
        result = gate_verdict(incomplete)
        assert result["all_passed"] is result["passed"] is False
    gates[7]["passed"] = False
    result = gate_verdict(gates)
    assert result["all_passed"] is result["passed"] is False
    assert result["passed_count"] == 19
