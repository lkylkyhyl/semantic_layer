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


@pytest.mark.parametrize("empty",["","   ","\t"])
def test_blank_observed_key_cannot_identify_a_guarded_population(tmp_path,empty):
    r = model(tmp_path,entries=f'entry_id,kind,a,b\n01,x,start,\n02,x,begin,\n03,y,,done\n"{empty}",y,,finish')
    rel, = r.pool.relations
    assert any(k.columns==("entry_id",) and k.valid for k in rel.keys)
    assert set(r.pool.domains[rel.id+":identity"])=={"UNRESOLVED"}
    assert not _eob(compile_ob(r,OfficialOB(r.registry)).project(r.graph).documents["mapping"]).get("guarded_populations")


def test_lexical_keys_including_na_and_padded_numbers_remain_distinct(tmp_path):
    ob = release(tmp_path,entries="entry_id,kind,a,b\n01,x,start,\n1,x,begin,\n03,y,,done\nNA,y,,finish")
    assert ob.validation["conditional_rows"]==[2,2]
    assert all(list(c["roles"].values())==["entries.entry_id"]
               for c in _eob(ob.last_readback["mapping"])["conditional_mappings"])


@pytest.mark.parametrize("case",["part","full","swapped","missing","duplicate","unrelated","orphan","wrong_key"])
def test_shared_identity_needs_independent_keyed_description(tmp_path,case):
    from witnessgraph.build import compile_burr
    from witnessgraph.ir import Completeness
    child = "invoices" if case=="unrelated" else "asset_details"
    col = "invoice_id" if case=="wrong_key" else "asset_id"
    desc = {"swapped":"B","missing":"","duplicate":"A"}.get(case,"C")
    first = "C" if case=="swapped" else "B"
    last = "9" if case=="orphan" else "3"
    more = "\n4,D,8" if case=="full" else ""
    r = model(tmp_path,level=Completeness.SAMPLE,sql=f"""
        CREATE TABLE assets(asset_id INT PRIMARY KEY,asset_name TEXT);
        CREATE TABLE {child}({col} INT PRIMARY KEY REFERENCES assets(asset_id),asset_name TEXT,weight INT);""",
        assets="asset_id,asset_name\n1,A\n2,B\n3,C\n4,D",
        **{child:f"{col},asset_name,weight\n1,A,5\n2,{first},6\n{last},{desc},7{more}"})
    key, = (k for k in r.pool.domains if k.endswith(":layout"))
    same = case in ("part","full")
    assert r.solver.assignment[key]==("SAME_CONCEPT" if same else "LOCAL")
    if same:
        assert r.solver.assignment[key+":explanation"]==(
            "VERTICAL_PARTITION" if case=="full" else "OPTIONAL_EXTENSION")
        assert any(e.test=="SHARED_DESCRIPTION" and e.state=="SUPPORTED" for e in r.pool.choices[key].evidence)
    assert any(getattr(o,"kind",None)=="relationship" for o in r.graph.objects)
    doc = compile_burr(r,None).project(r.graph).documents
    classes = {m["name"]:m for m in doc["classes"]}
    assert not any(m.get("subClassOf") for m in classes.values())
    assert (classes[child+"_map"]["class"]==classes["assets_map"]["class"]) is same
    assert bool(doc["object_properties"]) is not same


def test_strong_occurrence_retains_its_own_facet_with_secondary_evidence():
    from witnessgraph.candidates.types import lattice
    items = {"a":({"concept":"a"},None)}
    def roles(facets):
        return {"a":("physical",dict(facets=facets,strong=True,group=()))}
    single = lattice(items,roles(["timed occurrence"]))
    assert single and single==lattice(items,roles(["timed occurrence","quantitative observation"]))


@pytest.mark.parametrize("case",["control","duplicated_key","incoming","unrelated","conflict","crossed"])
def test_copied_labels_are_not_automatically_shared_identity(tmp_path,case):
    child = "asset_transactions" if case=="unrelated" else "asset_master_details"
    extra = f"CREATE TABLE incoming(entry_id TEXT PRIMARY KEY,ref TEXT REFERENCES {child}(asset_master_id));"
    files = {"incoming":"entry_id,ref\n1,X\n2,Z"} if case=="incoming" else {}
    labels = "XYZ" if case=="duplicated_key" else "ABC"
    name = "manager_name" if case=="crossed" else "asset_name"
    names = ",display_label TEXT" if case=="conflict" else ""
    def csv(detail):
        cols = ["asset_master_id",name if detail else "asset_name"]
        if names:
            cols.append("display_label")
        if detail:
            cols.append("depth")
        lines = [",".join(cols)]
        for i,(key,label) in enumerate(zip("XYZ",labels)):
            row = [key,label]
            if names:
                row.append("Other" if detail and i==1 else "Item"+label)
            if detail:
                row.append(str(i))
            lines.append(",".join(row))
        return "\n".join(lines)
    r = model(tmp_path,sql=f"""CREATE TABLE asset_master(asset_master_id TEXT PRIMARY KEY,asset_name TEXT{names});
        CREATE TABLE {child}(asset_master_id TEXT PRIMARY KEY REFERENCES asset_master(asset_master_id),
        {name} TEXT{names},depth INT);{extra if files else ""}""",asset_master=csv(False),**{child:csv(True)},**files)
    key, = (k for k in r.pool.domains if k.endswith(":layout"))
    assert r.solver.assignment[key]==("SAME_CONCEPT" if case=="control" else "LOCAL")
    assert any(e.test=="SHARED_DESCRIPTION" for e in r.pool.choices[key].evidence)==(case=="control")


def test_wide_guard_keeps_canonical_roles_and_detects_swapped_fields(tmp_path):
    import json
    from dataclasses import replace
    from witnessgraph.verify.populations import population
    headers = [f"detail{i}" for i in range(13)]
    rows = [",".join(["id","kind",*headers])]
    for i in range(4):
        cells = [f"item{j}" for j in range(len(headers))] if i<2 else [""]*len(headers)
        rows.append(",".join([str(i),"x" if i<2 else "y",*cells]))
    r = model(tmp_path/"lake",sql="CREATE TABLE entries(id INT PRIMARY KEY,kind TEXT,"+
              ",".join(name+" TEXT" for name in headers)+");",entries="\n".join(rows))
    compiler = compile_ob(r,OfficialOB(r.registry))
    r.release(tmp_path/"store",compiler)
    populations = _eob(compiler.last_readback["mapping"])["guarded_populations"]
    assert sorted(len(p["payload"]) for p in populations.values())==[0,len(headers)]
    view, = (o for o in r.graph.objects if getattr(o,"kind",None)=="GUARDED_SUBTYPE" and len(o.roles)>1)
    index = {o.id:o for o in r.graph.objects}
    ev, = (index[k] for k in view.evidence if index[k].test=="GUARD_POPULATION")
    claim = json.loads(ev.claim)
    assert claim["payload"]==[list(t) for t in view.roles if t[0]!="src"]
    a,b = claim["payload"][:2]
    a[1],b[1] = b[1],a[1]
    index[ev.id] = replace(ev,claim=json.dumps(claim))
    with pytest.raises(ValueError,match="guard population mismatch"):
        population(index,view)


def test_shared_description_cannot_be_rebound_to_different_fields(tmp_path):
    import json
    from dataclasses import replace
    from witnessgraph.runtime.gates import Gates
    r = model(tmp_path,sql="""CREATE TABLE products(product_id INT PRIMARY KEY,label TEXT);
        CREATE TABLE product_details(product_id INT PRIMARY KEY REFERENCES products(product_id),label TEXT,size INT);""",
        products="product_id,label\n1,A\n2,B\n3,C\n4,D",
        product_details="product_id,label,size\n1,A,9\n2,B,6\n3,C,8")
    g = Gates(r.graph,r.registry)
    g.native()
    proof, = (o for o in g.index.values() if getattr(o,"test",None)=="SHARED_DESCRIPTION")
    data = json.loads(proof.claim)
    data["labels"].reverse()
    g.index[proof.id] = replace(proof,claim=json.dumps(data))
    with pytest.raises(ValueError,match="unsupported shared identity"):
        g.G6()


@pytest.mark.parametrize("fields,rows,expected",[
    ("sku_id,sku_name,country_code,country_name,brand", "a,pear,x,east,f\nb,damson,y,west,g",{"catalog item"}),
    ("plan_id,plan_name,manager_name,manager_email,city,state", "p1,foo,A,a@ex,a,a\np2,bar,B,b@ex,b,b",set()),
    ("person_id,person_name,email,city,country","1,A,a@ex,a,b\n2,B,b@ex,c,d",{"contactable party"}),
    ("city_code,city_name,country_code","a,a,x\nb,b,y",{"geographic place"}),
    ("id,name,latitude,longitude","a,N,45,12\nb,S,50,40",{"geographic place"}),
])
def test_facets_describe_the_identified_subject(tmp_path,fields,rows,expected):
    import json
    r = model(tmp_path,inventory=fields+"\n"+rows)
    index = {o.id:o for o in r.graph.objects}
    entity, = (v for v in index.values() if getattr(v,"kind",None)=="entity")
    facets = {f for i in entity.evidence if index[i].test=="ENTITY_SIGNATURE"
              for f in json.loads(index[i].claim)["facets"]}
    assert facets==expected


@pytest.mark.parametrize("kind,metric,observation",[("purchases","quantity",False),("readings","value",True)])
def test_observation_requires_an_independent_measurement_cue(tmp_path,kind,metric,observation):
    import json
    data = f"id,device_id,observed_date,{metric}\n"+"".join(
        f"{i},unit{i%3},2021-05-{i+1:02d},{i*17}\n" for i in range(20))
    r = model(tmp_path,**{kind:data})
    sig, = (o for o in r.graph.objects if getattr(o,"test",None)=="ENTITY_SIGNATURE")
    facets = json.loads(sig.claim)["facets"]
    assert "timed occurrence" in facets
    assert ("quantitative observation" in facets) is observation


@pytest.mark.parametrize("field,values,short",[
    ("type",("pilot","mechanic"),True),("role",("pilot","mechanic"),True),
    ("kind",("B02","C01"),False),("status",("pending","active"),False),
    ("item_type",("green","yellow"),False)])
def test_only_grounded_lexical_subtypes_use_the_role_itself(tmp_path,field,values,short):
    from witnessgraph.build import compile_burr
    a,b = values
    r = model(tmp_path,sql=f"CREATE TABLE staff(id INT PRIMARY KEY,{field} TEXT,x TEXT,y TEXT);",
              staff=f"id,{field},x,y\n1,{a},a,\n2,{a},b,\n3,{b},,c\n4,{b},,d")
    doc = compile_burr(r,None).project(r.graph).documents
    classes = {c["class"].casefold() for c in doc["classes"] if c.get("condition")}
    assert len(classes)==2
    assert (classes=={a.casefold(),b.casefold()}) is short


@pytest.mark.parametrize("case",["complete","business","missing","unrelated","natural","sample"])
def test_association_key_roles_are_resolved_against_their_targets(tmp_path,case):
    from witnessgraph.build import compile_burr
    from witnessgraph.ir import Completeness
    col = {"business":"zone_number","unrelated":"rid"}.get(case,"zid")
    typ = "TEXT" if case=="natural" else "INT"
    ref = "9" if case=="missing" else "2"
    r = model(tmp_path,level=Completeness.SAMPLE if case=="sample" else Completeness.COMPLETE,
              sql=f"""CREATE TABLE depots(id INT PRIMARY KEY);
              CREATE TABLE zones(id {typ} PRIMARY KEY);
              CREATE TABLE assignments(did INT REFERENCES depots(id),{col} {typ} REFERENCES zones(id),
              note TEXT,PRIMARY KEY(did,{col}));""",depots="id\n1\n2",zones="id\n1\n2",
              assignments=f"did,{col},note\n1,1,x\n1,{ref},y\n2,1,z")
    doc = compile_burr(r,None).project(r.graph).documents
    hub, = (c for c in doc["classes"] if c["name"]=="assignments_map")
    assert hub["id"]==f"/@@assignments.did@@/@@assignments.{col}@@"
    refs = {j for e in doc["object_properties"] if e["belongsToClassMap"]=="assignments_map"
            for j in e.get("join",())}
    assert refs=={"assignments.did = depots.id",f"assignments.{col} = zones.id"}
    props = {p["column"] for p in doc["data_properties"] if p["belongsToClassMap"]=="assignments_map"}
    assert "assignments.note" in props
    assert ("assignments."+col in props)==(case not in ("complete","sample"))


@pytest.mark.parametrize("fields",["name,billing_latitude,shipping_longitude","name,lat_lon,index",
                                    "name,latitude,longitude","manager_name,manager_email,email"])
def test_misaligned_coordinates_and_contacts_are_not_subject_facets(tmp_path,fields):
    import json
    data = "asset_id,"+fields+"\n1,A,1,2\n2,B,3,4"
    if fields=="name,latitude,longitude":
        data = data.replace("A,1,2","A,north,west")
    r = model(tmp_path,assets=data)
    for o in r.graph.objects:
        if getattr(o,"test",None)=="ENTITY_SIGNATURE":
            assert {"geographic place","contactable party"}.isdisjoint(json.loads(o.claim)["facets"])


def test_repeated_subtype_names_cannot_alias_an_independent_subject(tmp_path):
    from witnessgraph.build import compile_burr
    r = model(tmp_path,sql="""CREATE TABLE fleet(id INT PRIMARY KEY,role TEXT,x TEXT,y TEXT);
              CREATE TABLE "Pilot"(id INT PRIMARY KEY);""",
              fleet="id,role,x,y\n1,pilot,a,\n2,pilot,b,\n3,driver,,c\n4,driver,,d",
              Pilot="id\n5\n6")
    doc = compile_burr(r,None).project(r.graph).documents
    pilot, = (c for c in doc["classes"] if c["id"]=="/@@Pilot.id@@")
    child, = (c for c in doc["classes"] if c.get("condition")==["fleet.role = 'pilot'"])
    assert child["class"]=="Pilot_2" and pilot["class"]=="Pilot" and child["subClassOf"]==["fleet"]


def test_incomplete_association_cannot_consume_other_key_literals(tmp_path):
    from witnessgraph.build import compile_burr
    r = model(tmp_path,sql="""CREATE TABLE zones(id INT PRIMARY KEY);
              CREATE TABLE entries(zid INT REFERENCES zones(id),seq INT,note TEXT,PRIMARY KEY(zid,seq));""",
              zones="id\n1\n2",entries="zid,seq,note\n1,1,a\n2,1,b\n2,2,c")
    doc = compile_burr(r,None).project(r.graph).documents
    assert {"entries.zid","entries.seq"}<={p["column"] for p in doc["data_properties"]}


def test_coordinate_qualifiers_must_match_even_when_both_describe_the_table(tmp_path):
    import json
    r = model(tmp_path,billing_shipping="id,name,billing_latitude,shipping_longitude\n1,A,11,33\n2,B,22,44")
    assert all("geographic place" not in json.loads(o.claim)["facets"] for o in r.graph.objects
               if getattr(o,"test",None)=="ENTITY_SIGNATURE")


def test_independent_unique_constraint_protects_participant_literal(tmp_path):
    from witnessgraph.build import compile_burr
    r = model(tmp_path,sql="""CREATE TABLE zones(id INT PRIMARY KEY);
              CREATE TABLE depots(id INT PRIMARY KEY);
              CREATE TABLE entries(zid INT UNIQUE REFERENCES zones(id),did INT REFERENCES depots(id),
              note TEXT,PRIMARY KEY(did,zid));""",zones="id\n1\n2",depots="id\n1\n2",
              entries="zid,did,note\n1,1,a\n2,1,b")
    doc = compile_burr(r,None).project(r.graph).documents
    assert "entries.zid" in {p["column"] for p in doc["data_properties"]}


@pytest.mark.parametrize("participant",[False,True])
def test_time_dimension_cannot_also_witness_a_participant(tmp_path,participant):
    import json
    schema = """CREATE TABLE dates(recorded_date DATE PRIMARY KEY);
                CREATE TABLE series(recorded_date DATE REFERENCES dates(recorded_date),rate DECIMAL"""
    extra = {}
    if participant:
        schema += ",source_id INT REFERENCES devices(id),PRIMARY KEY(recorded_date,source_id)); CREATE TABLE devices(id INT PRIMARY KEY);"
        extra["devices"] = "id\n1\n2"
    else:
        schema += ",PRIMARY KEY(recorded_date));"
    days = [f"2021-01-{i:02d}" for i in range(1,11)]
    header = "recorded_date,rate"+(",source_id" if participant else "")
    rows = [f"{day},{i}.7"+(f",{1+i%2}" if participant else "") for i,day in enumerate(days)]
    r = model(tmp_path,sql=schema,dates="recorded_date\n"+"\n".join(days),
              series="\n".join([header,*rows]),**extra)
    obj = {o.id:o for o in r.graph.objects}
    links = [v for v in obj.values() if getattr(v,"kind",None)=="relationship"]
    assert len(links)==1+participant
    facts = [json.loads(o.claim) for o in obj.values() if getattr(o,"test",None)=="ENTITY_SIGNATURE"]
    assert any("timed occurrence" in f["facets"] for f in facts) is participant
    assert not any(f["strong"] for f in facts)


@pytest.mark.parametrize("sample",[True,False])
@pytest.mark.parametrize("column",["phase","category"])
def test_partial_empirical_guard_preserves_unclassified_literals(tmp_path,sample,column):
    from witnessgraph.build import compile_burr
    from witnessgraph.compiler.base import Loss
    from witnessgraph.ir import Completeness
    from wg_experiments.validation.burr_reader import burr_reader
    from wg_experiments.validation.cases.helpers import views
    # Two repeated branches contrast exactly. A legitimate third state occurs once.
    rows = [f"{i},cold," for i in range(1,10)]+[f"{i},warm,{i}" for i in range(10,20)]
    rows.append("20,pending,")
    r = model(tmp_path/"lake",level=Completeness.SAMPLE if sample else Completeness.COMPLETE,
              sql=f"CREATE TABLE batches(id INTEGER PRIMARY KEY,{column} TEXT,reading INTEGER);",
              batches=f"id,{column},reading\n"+"\n".join(rows))
    branches = views(r,"GUARDED_SUBTYPE")
    assert len(branches)==2
    compiler = compile_burr(r,burr_reader)
    plan = compiler.project(r.graph)
    parent = next(m["name"] for m in plan.documents["classes"] if not m.get("condition"))
    props = {p["column"]:p["belongsToClassMap"] for p in plan.documents["data_properties"]}
    assert props["batches."+column]==parent
    if sample:
        assert not any(c.get("condition") for c in plan.documents["classes"])
        assert props["batches.reading"]==parent
        for v in branches:
            assert plan.coverage[v.id]==Loss.STRUCTURAL_LOSS and "partial" in plan.reasons[v.id]
    else:
        assert len([c for c in plan.documents["classes"] if c.get("condition")])==2
    r.release(tmp_path/"out",compiler)
    assert compiler.validation["passed"] and compiler.validation["rdf_triples"]
    assert compiler.last_readback==plan.documents


def test_unrepresentable_sample_branch_cannot_partially_reassign_payload(tmp_path):
    from witnessgraph.build import compile_burr
    from witnessgraph.ir import Completeness
    from wg_experiments.validation.cases.helpers import views
    r = model(tmp_path,level=Completeness.SAMPLE,
              sql="CREATE TABLE materials(id INTEGER PRIMARY KEY,kind TEXT,spec TEXT);",
              materials='id,kind,spec\n1,soft,a\n2,soft,b\n3,"a""b",\n4,"a""b",')
    assert len(views(r,"GUARDED_SUBTYPE"))==2
    doc = compile_burr(r,None).project(r.graph).documents
    assert len(doc["classes"])==1
    assert {p["column"] for p in doc["data_properties"]}=={"materials.kind","materials.spec"}
    assert all(p["belongsToClassMap"]==doc["classes"][0]["name"] for p in doc["data_properties"])


def test_sample_partition_with_all_values_supported_still_compiles(tmp_path):
    from witnessgraph.build import compile_burr
    from witnessgraph.ir import Completeness
    r = model(tmp_path,level=Completeness.SAMPLE,
              sql="CREATE TABLE batches(id INTEGER PRIMARY KEY,category TEXT,reading INTEGER);",
              batches="id,category,reading\n1,cold,\n2,cold,\n3,warm,3\n4,warm,4")
    doc = compile_burr(r,None).project(r.graph).documents
    assert {tuple(c["condition"]) for c in doc["classes"] if c.get("condition")}=={
        ("batches.category = 'cold'",),("batches.category = 'warm'",)}
    prop, = doc["data_properties"]
    assert prop["column"]=="batches.reading"
    assert prop["belongsToClassMap"]==next(c["name"] for c in doc["classes"]
                                          if c.get("condition")==["batches.category = 'warm'"])


def test_partial_sample_constants_do_not_consume_the_full_column(tmp_path):
    from witnessgraph.build import build,compile_burr
    from witnessgraph.ir import Completeness
    from wg_experiments.validation.cases.helpers import files,views

    def choose(request):
        if request["task"]=="ConditionalRoleJudgment":
            key, = (o[0] for o in request["options"] if o[1]=="GUARD")
            return dict(pick=key,cite=["e0"],alt=[])
        return dict(abstain="NO_ANCHOR")

    rows = [f"{i},ice,ready" for i in range(1,11)]+[f"{i},snow," for i in range(11,21)]
    reg = files(tmp_path,{"schema.sql":"CREATE TABLE forms(id INT PRIMARY KEY,kind TEXT,note TEXT);",
                           "forms.csv":"id,kind,note\n"+"\n".join(rows)+"\n21,sleet,\n"},Completeness.SAMPLE)
    r = build(reg,mode="wg_27b_auto",llm_client=choose)
    assert len(views(r,"GUARDED_CONSTANT"))==2
    doc = compile_burr(r,None).project(r.graph).documents
    assert not doc["object_properties"]
    assert {p["column"] for p in doc["data_properties"]}=={"forms.kind","forms.note"}


def test_incomplete_declared_roles_keep_supported_children_and_raw_literals(tmp_path):
    from witnessgraph.build import compile_burr
    from witnessgraph.ir import Completeness
    r = model(tmp_path,level=Completeness.SAMPLE,
              sql="CREATE TABLE staff(id INT PRIMARY KEY,role ENUM('a','b'),badge TEXT);",
              staff="id,role,badge\n1,a,aa\n2,a,ab\n3,b,\n4,b,\n5,,")
    doc = compile_burr(r,None).project(r.graph).documents
    assert len([c for c in doc["classes"] if c.get("condition")])==2
    assert any(p["column"]=="staff.role" and p["belongsToClassMap"]=="staff_map" for p in doc["data_properties"])


def test_named_boolean_guard_does_not_require_a_positive_role_for_false(tmp_path):
    from witnessgraph.build import compile_burr
    from witnessgraph.ir import Completeness
    r = model(tmp_path,level=Completeness.SAMPLE,
              sql="CREATE TABLE items(id INT PRIMARY KEY,has_stamp BOOLEAN,ink TEXT);",
              items="id,has_stamp,ink\n1,true,a\n2,false,\n3,true,b\n4,false,")
    doc = compile_burr(r,None).project(r.graph).documents
    edge, = doc["object_properties"]
    assert edge["constantValue"] and edge["condition"]==["items.has_stamp = 'true'"]


def test_partial_sample_guard_cannot_block_a_separate_partition(tmp_path):
    from witnessgraph.build import compile_burr
    from witnessgraph.ir import Completeness
    rows = ["id,category,kind,quantity,material"]
    for i in range(21):
        category = "later" if i==20 else "early" if i<10 else "open"
        kind,material = ("alpha","wood") if i%2 else ("beta","")
        rows.append(f"{i},{category},{kind},{i if i<10 else ''},{material}")
    r = model(tmp_path,level=Completeness.SAMPLE,
              sql="CREATE TABLE batches(id INT PRIMARY KEY,category TEXT,kind TEXT,quantity INT,material TEXT);",
              batches="\n".join(rows))
    doc = compile_burr(r,None).project(r.graph).documents
    children = {c["condition"][0]:c["name"] for c in doc["classes"] if c.get("condition")}
    assert set(children)=={"batches.kind = 'alpha'","batches.kind = 'beta'"}
    props = {p["column"]:p["belongsToClassMap"] for p in doc["data_properties"]}
    assert props=={"batches.category":"batches_map","batches.quantity":"batches_map",
                   "batches.material":children["batches.kind = 'alpha'"]}
