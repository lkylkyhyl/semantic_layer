"""Independent subtype, population and facet counterexamples."""
from copy import deepcopy
from graphlib import CycleError

import duckdb
import pytest

from witnessgraph.build import compile_ob
from witnessgraph.compiler.ob import DATATYPES
from witnessgraph.compiler.ob_checks import _eob, check_documents
from wg_experiments.validation.cases.helpers import model
from wg_experiments.validation.official import OfficialOB


@pytest.fixture(autouse=True)
def shipping(monkeypatch):
    monkeypatch.delenv("WG_V16_MODULES",raising=False)


def release(tmp_path, **tables):
    result = model(tmp_path/"lake",**tables)
    ob = compile_ob(result,OfficialOB(result.registry))
    result.release(tmp_path/"store",ob)
    assert ob.validation["passed"] and ob.validation["wg_duckdb_validation"]=="PASSED"
    return ob


def test_guarded_child_has_no_unconditional_binding(tmp_path):
    ob = release(tmp_path,sql="CREATE TABLE records(id INT PRIMARY KEY,kind TEXT,a TEXT,b TEXT);",
                 records="id,kind,a,b\n1,X,aa,\n2,X,bb,\n3,O'Brien,,c\n4,O'Brien,,d\n5,,,")
    doc = ob.last_readback
    conditions = _eob(doc["mapping"])["conditional_mappings"]
    assert len(conditions)==2 and ob.validation["conditional_rows"]==[2,2]
    mappings = {m["concept"]:m for m in doc["mapping"]["concept_mappings"]}
    for cm in conditions:
        assert cm["target"] not in mappings
        assert cm["roles"]=={cm["target"]:"records.id"}
        altered = deepcopy(doc)
        leaked = dict(mappings["records"],concept=cm["target"])
        altered["mapping"]["concept_mappings"].append(leaked)
        with pytest.raises(ValueError,match="unconditional"):
            check_documents(altered,DATATYPES)


def test_fact_with_contacts_and_coordinates_is_not_a_party_or_place(tmp_path):
    data = "id,name,email,city,region,amount,event_date\n1,A,a@ex,x,b,12,2020-01-01\n2,B,b@ex,y,c,3,2020-01-02"
    ob = release(tmp_path,payments=data,transactions=data.replace("amount","cost"))
    parents = {p for c in ob.last_readback["ontology"]["ontology"] for p in c.get("extends",())}
    assert not parents.intersection({"ContactableParty","GeographicPlace"})
    assert "TimedOccurrence" in parents


def test_one_to_one_and_optional_extensions_do_not_imply_inheritance(tmp_path):
    sql = """CREATE TABLE subjects(id INT PRIMARY KEY);
    CREATE TABLE settings(id INT PRIMARY KEY REFERENCES subjects(id),locale TEXT);
    CREATE TABLE preferences(id INT PRIMARY KEY REFERENCES subjects(id),theme TEXT);
    CREATE TABLE contacts(id INT PRIMARY KEY REFERENCES subjects(id),address TEXT);"""
    r = model(tmp_path,sql=sql,subjects="id\n1\n2\n3\n4",settings="id,locale\n1,a\n2,b",
              preferences="id,theme\n2,x\n3,y",contacts="id,address\n1,a\n2,b\n3,c\n4,d")
    decisions = [k for k in r.pool.domains if k.endswith(":layout")]
    assert len(decisions)==3
    for k in decisions:
        assert r.solver.assignment[k]=="LOCAL"
        reason = k+":explanation"
        assert {"OPTIONAL_EXTENSION","VERTICAL_PARTITION"}<=set(r.pool.domains[reason])
        assert r.solver.assignment[reason]!="SPECIALIZATION"


def test_declared_equivalence_is_replayed_over_the_parent(tmp_path):
    ob = release(tmp_path,sql="""CREATE TABLE records(id INT PRIMARY KEY, role ENUM('low','high'),
                 amount INT, zone TEXT, CHECK ((role = 'low') = (amount >= 0 AND amount < 10
                 AND zone IN ('E','W'))));""",
                 records="id,role,amount,zone\n1,low,1,W\n2,low,2,E\n3,high,12,W\n4,high,1,N")
    low, = (c for c in _eob(ob.last_readback["mapping"])["conditional_mappings"] if " IN " in c["when"])
    assert " >= 0 AND " in low["when"] and " < 10 AND " in low["when"]
    assert ob.validation["conditional_rows"]==[2,2]


def test_same_count_wrong_population_does_not_certify_definition(tmp_path):
    ob = release(tmp_path,sql="""CREATE TABLE records(id INT PRIMARY KEY, role ENUM('hot','cold'),
                 level INT, CHECK ((role = 'hot') = (level > 2)));""",
                 records="id,role,level\n1,hot,1\n2,hot,4\n3,cold,3\n4,cold,2")
    assert all("level" not in c["when"] for c in _eob(ob.last_readback["mapping"])["conditional_mappings"])


def test_abstract_order_has_no_redundant_edges_or_partial_mutation():
    from witnessgraph.candidates.types import reduce_edges
    nodes = [dict(concept=k,extends=list(v)) for k,v in [("a","bcd"),("b","d"),("c","d"),("d","")]]
    reduce_edges(nodes)
    assert nodes[0]["extends"]==["b","c"]
    nodes[3]["extends"] = ["a"]
    before = deepcopy(nodes)
    with pytest.raises(CycleError):
        reduce_edges(nodes)
    assert nodes==before


def test_multiple_facets_close_over_distinct_entities():
    from witnessgraph.candidates.types import concepts
    f = {"a":{"p","q"},"b":{"p","q"},"c":{"p"},"d":{"q"}}
    result = dict(concepts(f))
    assert result=={frozenset("p"):set("abc"),frozenset("q"):set("abd"),frozenset("pq"):set("ab")}


@pytest.mark.parametrize("operator,values",[
    ("EQ",("3",)), ("NE",("2",)), ("IN",(2,4)), ("LT",(3,)), ("LE",(3,)),
    ("GT",(3,)), ("GE",(3,)), ("IS_NULL",()), ("IS_NOT_NULL",())])
def test_guard_truth_table_matches_duckdb(operator,values):
    from witnessgraph.ir import FieldRef
    from witnessgraph.verify.populations import Guard, Term
    a = FieldRef(id="a",owner="owner",ordinal=0,raw="a",name="a",dtype="INTEGER",
                 unit=None,nullable=True,lineage=())
    b = FieldRef(id="b",owner="owner",ordinal=1,raw="b",name="b",dtype="TEXT",
                 unit=None,nullable=True,lineage=())
    guard = Guard((Term(a,operator,values),Term(b,"IN",("O'Brien","a AND b"))))
    with duckdb.connect(config={"threads":1}) as con:
        for x in (None,2,3,4):
            for y in (None,"not present","O'Brien","a AND b"):
                expected, = con.execute("SELECT "+guard.sql(lambda f:f.name)+
                    " FROM (SELECT ?::INT a, ?::TEXT b)",[x,y]).fetchall()
                assert guard.evaluate({"a":x,"b":y}) is expected[0]


def test_guard_rejects_unsafe_operands_and_mixed_scopes():
    from dataclasses import replace
    from witnessgraph.ir import FieldRef
    from witnessgraph.verify.populations import Guard, Term
    a = FieldRef(id="a",owner="owner",ordinal=0,raw="x",name="x",dtype="INT",
                 unit=None,nullable=True,lineage=())
    for op,values in (("EQ",(None,)),("NE",("2 OR TRUE",)),("LIKE",("x",)),
                      ("IN",(2,"02")),("IN",tuple(range(17))),("LT",()),("IS_NULL",(1,))):
        with pytest.raises(ValueError):
            Term(a,op,values)
    one = Term(a,"GT",(3,))
    for terms in ((),(one,)*5,(one,Term(replace(a,owner="other"),"IS_NULL"))):
        with pytest.raises(ValueError):
            Guard(terms)


def test_discriminator_witness_requires_exact_membership(tmp_path):
    sql = """CREATE TABLE assets(id INT PRIMARY KEY,kind TEXT);
        CREATE TABLE vehicles(id INT PRIMARY KEY REFERENCES assets(id),seats INT);"""
    for label,child,expected in (("exact",2,"PK_INHERITANCE"),("swapped",3,"LOCAL")):
        r = model(tmp_path/label,sql=sql,assets="id,kind\n1,vehicle\n2,vehicle\n3,structure",
                  vehicles=f"id,seats\n1,2\n{child},4")
        key, = (k for k in r.pool.domains if k.endswith(":layout"))
        assert r.solver.assignment[key]==expected


def test_subtype_is_verified_on_readback_even_for_equal_sizes(tmp_path):
    from witnessgraph.compiler.ob import extension
    r = model(tmp_path/"source",sql="CREATE TABLE listing(id INT PRIMARY KEY,role ENUM('a','b'));",
              listing="id,role\n1,a\n2,b\n3,a\n4,b")
    compiler = compile_ob(r,OfficialOB(r.registry))
    plan = compiler.project(r.graph)
    path = tmp_path/"export"
    path.mkdir()
    mp = plan.documents["mapping"]
    ext = _eob(mp)
    a,b = ext["conditional_mappings"]
    a["when"],b["when"] = b["when"],a["when"]
    mp["custom_extensions"] = extension(**ext)
    compiler.serialize(plan,path)
    with pytest.raises(ValueError,match="conditional binding changed"):
        compiler.validate(path)


def test_burr_cannot_drop_a_guard_on_readback(tmp_path):
    from witnessgraph.build import compile_burr
    r = model(tmp_path/"source",sql="CREATE TABLE listing(id INT PRIMARY KEY,role ENUM('a','b'));",
              listing="id,role\n1,a\n2,b\n3,a\n4,b")
    compiler = compile_burr(r,None)
    plan = compiler.project(r.graph)
    child = next(c for c in plan.documents["classes"] if c.get("subClassOf"))
    del child["condition"]
    path = tmp_path/"mapping"
    path.mkdir()
    compiler.serialize(plan,path)
    with pytest.raises(ValueError,match="guarded class population changed"):
        compiler.validate(path)


def test_grounded_facets_have_separate_and_joint_extents(tmp_path):
    tables = {
        "alpha":"id,name,email,latitude,longitude\n1,A,a@ex,1,2\n2,B,b@ex,3,4",
        "beta":"id,title,phone,latitude,longitude\n3,C,123,1,2\n4,D,234,3,4",
        "gamma":"id,name,phone\n5,E,345\n6,F,456",
        "theta":"id,title,latitude,longitude\n7,G,1,2\n8,H,3,4"}
    doc = release(tmp_path,**tables).last_readback
    graph = {c["concept"]:set(c.get("extends",())) for c in doc["ontology"]["ontology"]}
    joint, = graph["alpha"]
    assert graph["beta"]=={joint}
    assert graph["gamma"]=={"ContactableParty"} and graph["theta"]=={"GeographicPlace"}
    assert graph[joint]==graph["gamma"]|graph["theta"]


@pytest.mark.parametrize("clause,fragment",[
    ("phase IS NOT NULL AND tier <> 'x'","IS NOT NULL"),
    ("tier IN ('y')","= 'y'"),
    ("phase IS NOT NULL OR tier = 'x'","role"),
    ("tier IN ('y') OR 1 = 1","role"),
    ("tier = 'y' AND tier = 'y' AND tier = 'y' AND tier = 'y' AND tier = 'y'","role")])
def test_only_whole_bounded_definitions_can_replace_discriminators(tmp_path,clause,fragment):
    sql = f"""CREATE TABLE logs(id INT PRIMARY KEY, role ENUM('a','b'),phase INT,tier TEXT,
              CHECK ((role = 'a') = ({clause})));"""
    ob = release(tmp_path,sql=sql,logs="id,role,phase,tier\n1,a,1,y\n2,a,3,y\n3,b,4,x\n4,b,5,x")
    ext = _eob(ob.last_readback["mapping"])
    a, = [c for c in ext["conditional_mappings"] if "'a'" in
          ext["guarded_populations"][c["target"]]["discriminator"]]
    assert fragment in a["when"]


def test_typed_aliases_cannot_define_disjoint_populations(tmp_path):
    r = model(tmp_path,sql="CREATE TABLE logs(id INT PRIMARY KEY,kind INT,extra TEXT);",
              logs="id,kind,extra\n1,1,x\n2,1,y\n3,01,\n4,01,")
    assert not any(getattr(o,"kind",None)=="GUARDED_SUBTYPE" for o in r.graph.objects)


def test_guard_size_limit_is_checked_before_materialization():
    from witnessgraph.ir import FieldRef
    from witnessgraph.verify.populations import Guard, Term
    f = FieldRef(id="a",owner="owner",ordinal=0,raw="x",name="x",dtype="INT",
                 unit=None,nullable=True,lineage=())
    with pytest.raises(ValueError,match="native AST limit"):
        Guard((Term(f,"IN",tuple(range(16))),))
