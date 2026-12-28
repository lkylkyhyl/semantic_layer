"""Independent field semantics with no reference artifacts."""
from dataclasses import replace
import json

import pytest
from jsonschema import Draft202012Validator

from witnessgraph.build import build, compile_ob
from witnessgraph.compiler.ob_checks import _eob
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.induction.schemas import schemas
from witnessgraph.induction.tasks import presentation
from witnessgraph.ir import ExposurePolicy
from wg_experiments.validation.cases.helpers import files
from wg_experiments.validation.official import OfficialOB


def choose(req):
    if req["task"]=="DocClauseToAST":
        return {"abstain":"UNSUPPORTED"}
    return {"pick":"o0","cite":["e0"],"alt":[]}


def run(tmp,inputs,client=choose):
    reg = files(tmp/"inputs",inputs)
    result = build(reg,mode="wg_27b_auto" if client else "l0_full",llm_client=client)
    compiler = compile_ob(result,OfficialOB(reg))
    result.release(tmp/"run",compiler)
    assert compiler.validation["passed"]
    if client:
        assert not any("fallback" in e for e in result.epoch_telemetry)
    sm = compiler.last_readback["semantic_model"]
    assert all("na_values" not in _eob(d)["parse"] for d in sm["datasets"])
    fields = {d["name"]+"."+f["name"]:_eob(f) for d in sm["datasets"] for f in d["fields"]}
    return result,fields,compiler


@pytest.mark.parametrize("extra,unit", [
    ({}, "kg"),
    ({"unit": "", "na_values": [], "value_labels": {}, "enum": [], "compare": None}, "kg"),
    ({"unit": "g"}, "g"),
])
def test_split_field_observations_survive_label_projection(tmp_path,extra,unit):
    reg = files(tmp_path,{"readings.csv":"id,mass\n10,1\n20,2\n30,1\n",
                          "guide.md":"mass: nonnegative.\n"})
    result = build(reg)
    rel, = result.pool.relations
    fid = rel.fields["mass"].id
    first = dict(unit="kg",na_values=["-999"],value_labels={"1":"Light","2":"Heavy"})
    second = dict(enum=["1","2"],compare=[">=","0"])
    facts = [rel.context.evidence("FIELD_SEMANTICS",dict(field=fid,items=items),anchors=anchors)
             for items,anchors in ((first,(fid,rel.fields["id"].id)),(second,(fid,)))]
    objects = {o.id:o for o in (*result.graph.objects,*facts)}
    batch, = (t for t in presentation(result.pool,objects) if t.attributes)
    item, = batch.attributes.values()
    assert item.facts==first|second
    assert json.loads(batch.registry.evidence[item.origin].claim)["values"]==second
    assert item.candidate_count==2
    assert set(batch.registry.evidence[item.origin].anchors)==set(facts[0].anchors)

    view, = (v for v in ProgramIndex(result.graph).views if v.kind=="entity")
    meta = dict(label="massLabel",description="Mass",**extra)
    objects["labels"] = replace(objects[dict(view.slots)["identity"]],id="labels",kind="annotation",
                                exposure=ExposurePolicy.CONDITIONAL,selected=json.dumps({"fields":{fid:meta}}))
    objects[view.id] = replace(view,evidence=(*view.evidence,*(o.id for o in facts)),slots=(*view.slots,("annotation0","labels")))
    graph = replace(result.graph,objects=tuple(objects.values()))
    assert ProgramIndex(graph).observed[fid]==first|second
    doc = compile_ob(result,OfficialOB(reg)).project(graph).documents
    field = doc["semantic_model"]["datasets"][0]["fields"][1]
    assert (field["label"],field["description"])==("massLabel","Mass")
    assert _eob(field)==first|{"unit":{"fixed":unit}}
    requires, = (c["requires"] for c in doc["ontology"]["ontology"] if "requires" in c)
    assert len(requires)==2 and " IN " in requires[0] and requires[1].endswith(">= 0")


@pytest.mark.parametrize("client",[None,choose])
def test_infers_numeric_cues_and_scoped_sibling_units_without_conflation(tmp_path,client):
    raw = ("id,weight (kg),distance_km,topic_kg,revenue,discount,voltage,amount,currency,note,price\n"
           "01,5.5,5,word,$4,8%,10,20,EUR,NA,8 USD\n"
           "02,5.2,9,more,$5,11%,15,31,USD,0,6 USD\n"
           "03,5.1,7,words,$2,13%,11,54,GBP,,3 USD\n")
    _,f,_ = run(tmp_path,{"samples.csv":raw},client)
    assert f["samples.weight_kg"]["unit"]=={"fixed":"kg"}
    assert f["samples.distance_km"]["unit"]=={"fixed":"km"}
    assert f["samples.discount"]["unit"]=={"fixed":"%"}
    assert f["samples.revenue"]["unit"]=={"fixed":"$"}
    assert f["samples.price"]["unit"]=={"fixed":"usd"}
    assert f["samples.amount"]["unit"]=={"from_column":"samples.currency"}
    assert f["samples.note"]["na_values"]==["NA"]
    for name in ("id","topic_kg","voltage","currency","note"):
        assert "unit" not in f["samples."+name]


def test_mixed_dimensions_abstain_and_sentinel_metrics_ignore_documented_tokens(tmp_path):
    raw = ("id,amount,total_kg,comment,unused,meter,meter_unit\n"
           "1,3,1 kg,Unknown,,5,mm\n2,0,2 lb,?,0,7,mm\n3,-999,3 kg,NA,-1,4,mm\n"
           "4,9,4 kg,N/A,0,7,mm\n5,1,5 lb,NULL,,8,mm\n")
    _,f,c = run(tmp_path,{"pieces.csv":raw,"readme.md":"amount: -999 denotes missing data.\n"})
    assert "unit" not in f["pieces.total_kg"]
    assert f["pieces.meter"]["unit"]=={"fixed":"mm"}
    assert f["pieces.amount"]["na_values"]==["-999"]
    assert c.validation["metrics"]["sum_pieces_amount"]==13
    assert set(f["pieces.comment"]["na_values"])=={"Unknown","?","NA","N/A","NULL"}
    assert "na_values" not in f["pieces.unused"]


@pytest.mark.parametrize("client",[None,choose])
def test_exact_lookup_dictionary_and_attested_subset_crossing_a_join(tmp_path,client):
    inputs = {"schema.sql":"CREATE TABLE colors(code text primary key,description text);"
              " CREATE TABLE stock(id int primary key,color_code text references colors(code));",
              "colors.csv":"code,description\nB,Blue\nG,Green\nR,Red\n",
              "stock.csv":"id,color_code\n1,B\n2,R\n3,B\n4,R\n"}
    r,f,_ = run(tmp_path,inputs,client)
    assert f["colors.code"]["value_labels"]=={"B":"Blue","G":"Green","R":"Red"}
    assert f["stock.color_code"]["value_labels"]=={"B":"Blue","R":"Red"}
    source = next(t for t in r.pool.relations if t.name=="stock")
    assert any(fact.test=="FIELD_SEMANTICS" and source.fields["color_code"].id in fact.anchors and
               len(fact.anchors)>=3 for fact in r.graph.objects if hasattr(fact,"test"))


@pytest.mark.parametrize("last",["Alpha","A","Code A","Unknown"])
def test_rejects_ambiguous_or_trivial_codebooks(tmp_path,last):
    raw = f"code,label\nA,Apple\nB,Banana\nA,{last}\n"
    _,f,_ = run(tmp_path,{"lookup.csv":raw})
    assert "value_labels" not in f["lookup.code"]


def test_docs_disambiguate_homonyms_and_inline_or_tabular_dictionaries(tmp_path):
    inputs = {"alpha.csv":"doc_id,mass,status,priority\n1,3,A,1\n2,4,I,2\n3,5,I,1\n",
              "beta.csv":"row_id,mass,status\n11,9,A\n12,6,I\n",
              "readme.md":"# Alpha\n\nmass: measured in kg.\n\nstatus: A = Active, I = Inactive.\n\n"
                          "| priority | Label |\n| --- | --- |\n| 1 | Urgent |\n| 2 | Routine |\n"}
    _,f,_ = run(tmp_path,inputs)
    assert f["alpha.mass"]["unit"]=={"fixed":"kg"}
    assert f["alpha.status"]["value_labels"]=={"A":"Active","I":"Inactive"}
    assert f["alpha.priority"]["value_labels"]=={"1":"Urgent","2":"Routine"}
    assert not f["beta.mass"] and not f["beta.status"]


def by_header(req):
    ids = {row[3]:row[0] for row in req["symbols"][1:]}
    facts = {json.loads(text)[0]:e for e,_,text in req["evidence"][1:]}
    return {name:(s,facts[s]) for name,s in ids.items() if s in facts}


def test_column_local_proposals_allow_rejection_on_one_field_and_evidence_check_on_another(tmp_path):
    calls = []
    def response(req):
        if req["task"]!="AttrSemanticsExtraction":
            return choose(req)
        calls.append(req)
        refs = by_header(req)
        a,ea = refs["amount_usd"]
        b,eb = refs["status"]
        c,ec = refs["distance_km"]
        d,ed = refs["torque (Nm)"]
        return {"items":[[a,"unit",ea],[a,"na_values",ea,["","0","?"]],
                         [b,"value_labels",eb,[["A","Active"],["I","Inactive"]]],
                         [c,"unit",ea],[c,"enum",ec],[d,"unit",ed,"Nm"]]}
    raw = "amount_usd,status,distance_km,torque (Nm)\n5,A,12,5\n?,I,?,4\n0,I,23,3\n6,A,7,9\n"
    # The units have independent document support. Both missing tokens are
    # already known, so a proposal with a valid field ID cannot reassert them.
    r,f,c = run(tmp_path,{"lines.csv":raw,
        "guide.md":"amount_usd: measured in usd.\n\ndistance_km: measured in km.\n\nstatus: A = Active, I = Inactive.\n",
        "schema.sql":"CREATE TABLE lines(amount_usd TEXT,status TEXT,distance_km TEXT "
                     "CHECK(distance_km IN ('12','?','23','7')),\"torque (Nm)\" TEXT);"},response)
    assert len(calls)==1
    assert c.validation["requires"]==1 and "na_values" not in json.dumps(calls[0]["evidence"])
    rel, = r.pool.relations
    props = ProgramIndex(r.graph).properties
    assert "na_values" not in props[rel.fields["amount_usd"].id]
    assert "unit" not in props[rel.fields["distance_km"].id]
    assert f["lines.amount_usd"]=={"unit":{"fixed":"usd"},"na_values":["?"]}
    assert f["lines.status"]["value_labels"]=={"A":"Active","I":"Inactive"}
    assert f["lines.distance_km"]=={"unit":{"fixed":"km"},"na_values":["?"]}
    assert f["lines.torque_nm"]["unit"]=={"fixed":"Nm"}
    info = r.epoch_telemetry[1]["attribute_items"]
    assert (info["accepted"],info["rejected"])==(4,2)
    assert sum("annotation:properties:" in k for k in r.pool.domains)==5


@pytest.mark.parametrize("labels",[
    [["A","Active"],["X","Xylophone"]],[["A","A"],["I","Inactive"]],
    [["A","Unknown"],["I","Inactive"]],[["A","Code A"],["I","Inactive"]],
    [["A","Active"],["A","Archived"]],[["A","Active"],["I","Active"]]])
def test_code_decoding_rejects_placeholder_echo_wrong_domain_and_collisions(tmp_path,labels):
    def respond(req):
        if req["task"]!="AttrSemanticsExtraction":
            return choose(req)
        refs = by_header(req)
        a,e = refs["status"]
        assert "weight_kg" not in refs
        return {"items":[[a,"value_labels",e,labels]]}
    r,f,_ = run(tmp_path,{"info.csv":"status,weight_kg\nA,5\nI,4\nA,3\nI,5\n"},respond)
    assert not f["info.status"] and f["info.weight_kg"]=={"unit":{"fixed":"kg"}}
    assert r.epoch_telemetry[1]["attribute_items"]["rejected"]==1


def test_bad_constraint_learns_a_single_cut_and_retains_independent_items(tmp_path):
    inputs = {"schema.sql":"CREATE TABLE costs(id int primary key,amount_usd int CHECK (amount_usd >= 0),"
              " kind VARCHAR(5) CHECK (kind IN ('a','b')));",
              "costs.csv":"id,amount_usd,kind\n1,-1,b\n2,7,b\n3,0,a\n"}
    r,f,c = run(tmp_path,inputs)
    assert c.validation["requires"]==1
    assert f["costs.amount_usd"]["unit"]=={"fixed":"usd"}
    rel, = r.pool.relations
    idx = ProgramIndex(r.graph)
    assert "compare" not in idx.properties[rel.fields["amount_usd"].id]
    assert idx.properties[rel.fields["kind"].id]["enum"]==["a","b"]
    assert r.solver.cuts and r.epoch_telemetry[1]["attribute_items"]["rejected"]==1


def test_extended_protocol_has_a_separate_closed_schema():
    for schema in schemas("AttrSemanticsExtraction",per_item=True):
        Draft202012Validator.check_schema(schema)
    with pytest.raises(ValueError):
        schemas("RelationTopologyChoice",per_item=True)


@pytest.mark.parametrize("client",[None,choose])
def test_sampled_lookup_does_not_certify_complete_source_or_other_field(tmp_path,client):
    from witnessgraph.ir import Completeness,EvidenceState
    inputs = {"schema.sql":"CREATE TABLE colors(code text primary key,description text);"
              " CREATE TABLE stock(id int primary key,color_code text references colors(code),mass_kg int);",
              "colors.csv":"code,description\nB,Blue\nG,Green\nR,Red\n",
              "stock.csv":"id,color_code,mass_kg\n1,B,5\n2,R,6\n3,B,7\n4,R,4\n"}
    reg = files(tmp_path/"inputs",inputs)
    reg.register("colors.csv",completeness=Completeness.SAMPLE)
    r = build(reg,mode="wg_27b_auto" if client else "l0_full",llm_client=client)
    compiler = compile_ob(r,OfficialOB(reg))
    r.release(tmp_path/"run",compiler)
    assert compiler.validation["passed"]
    assert all("fallback" not in e for e in r.epoch_telemetry)
    rel = next(x for x in r.pool.relations if x.name=="stock")
    entries = [e for e in r.graph.objects if getattr(e,"test",None) in ("FIELD_SEMANTICS","COLUMN_ITEMS")]
    for name,level in (("color_code",EvidenceState.SUPPORTED),("mass_kg",EvidenceState.VERIFIED_INSTANCE)):
        ev = [e for e in entries if json.loads(e.claim)["field"]==rel.fields[name].id]
        assert [e.test for e in ev]==["FIELD_SEMANTICS"]
        assert {e.state for e in ev}=={level}
    actual = {d["name"]+"."+f["name"]:_eob(f) for d in compiler.last_readback["semantic_model"]["datasets"]
              for f in d["fields"]}
    assert actual["stock.color_code"]["value_labels"]=={"B":"Blue","R":"Red"}
    assert "value_labels" not in actual["colors.description"]


def test_malformed_item_cannot_discard_valid_siblings_or_escape_the_envelope(tmp_path):
    from witnessgraph.induction.schemas import bind
    from jsonschema import ValidationError
    requests = []
    def propose(req):
        if req["task"]!="AttrSemanticsExtraction":
            return choose(req)
        requests.append(req)
        refs = by_header(req)
        a,ea = refs["amount_usd"]
        b,eb = refs["mass_kg"]
        s,es = refs["status"]
        return {"items":[[a,"unit",ea],[b,"unit",eb,{"not":"a unit"}],["made-up"],
                         [s,"value_labels",es,[["A","Active"],["I","Inactive"]]]]}
    r,fields,_ = run(tmp_path,{"charges.csv":"amount_usd,mass_kg,status\n4,5,A\n?,3,I\n8,4,A\n",
        "guide.md":"amount_usd: measured in usd.\n\nmass_kg: measured in kg.\n\nstatus: A = Active, I = Inactive.\n"},propose)
    assert fields["charges.amount_usd"]=={"unit":{"fixed":"usd"},"na_values":["?"]}
    assert fields["charges.status"]["value_labels"]=={"A":"Active","I":"Inactive"}
    rel, = r.pool.relations
    assert "unit" not in ProgramIndex(r.graph).properties[rel.fields["mass_kg"].id]
    assert fields["charges.mass_kg"]=={"unit":{"fixed":"kg"}}
    assert r.epoch_telemetry[1]["attribute_items"]==dict(candidates=3,proposed=4,accepted=2,rejected=2)
    req, = requests
    with pytest.raises(ValidationError):
        bind(req,{"items":[["s1","unit","e1"]],"sql":"opaque"})
    with pytest.raises(ValidationError):
        bind(req,{"items":[["s1","unit","e1"]]*97})


def test_no_attribute_call_for_a_label_only_batch(tmp_path):
    def propose(req):
        assert req["task"]!="AttrSemanticsExtraction"
        return choose(req)
    result,_,compiler = run(tmp_path,{"reviews.csv":"ID,Sale_ID,FreeText\n1,20,Apples\n2,30,Berries\n"},propose)
    assert result.epoch_telemetry[1]["label_only_batches"]==1
    assert not result.epoch_telemetry[1]["tasks"].get("AttrSemanticsExtraction")
    assert not result.epoch_telemetry[1]["errors"]
    assert all("label" in f for f in compiler.last_readback["semantic_model"]["datasets"][0]["fields"])


def test_published_field_facts_need_no_confirmation(tmp_path):
    requests = []
    def propose(req):
        requests.append(req["task"])
        return choose(req)
    raw = ("row_id,amount_usd,status_code,status_label\n"
           "1,4,A,First category\n2,?,B,Second category\n3,8,A,First category\n")
    result,attrs,_ = run(tmp_path,{"entries.csv":raw},propose)
    assert "AttrSemanticsExtraction" not in requests
    assert result.epoch_telemetry[1]["label_only_batches"]==1
    assert result.epoch_telemetry[1]["attribute_items"]==dict(candidates=0,proposed=0,accepted=0,rejected=0)
    assert attrs["entries.amount_usd"]=={"unit":{"fixed":"usd"},"na_values":["?"]}
    assert attrs["entries.status_code"]=={"value_labels":{"A":"First category","B":"Second category"}}
    assert ProgramIndex(result.graph).observed==ProgramIndex(result.epochs[0].graph).observed


@pytest.mark.parametrize("per_item",[True,False])
def test_mixed_declared_constraints_skip_only_the_observed_units(tmp_path,per_item):
    calls = []
    def confirm(req):
        if req["task"]!="AttrSemanticsExtraction":
            return choose(req)
        calls.append(req)
        if not per_item:
            return choose(req)
        refs = by_header(req)
        a,ea = refs["amount_usd"]
        b,eb = refs["weight_kg"]
        # Citing a constraint does not authorize an unoffered unit.
        return {"items":[[a,"enum",ea],[b,"compare",eb],[a,"unit",ea]]}
    sql = ("CREATE TABLE records(entry_id INT PRIMARY KEY,amount_usd INT CHECK (amount_usd IN ('2','4')),"
           "weight_kg INT CHECK (weight_kg >= 0));")
    r,attrs,c = run(tmp_path,{"schema.sql":sql,
        "records.csv":"entry_id,amount_usd,weight_kg\n1,2,2\n2,4,3\n"},confirm)
    req, = calls
    assert [json.loads(e[2])[1] for e in req["evidence"][1:]]==[{"enum":["2","4"]},{"compare":[">=","0"]}]
    assert c.validation["requires"]==2 and r.epoch_telemetry[1]["attribute_items"]==dict(
        candidates=2,proposed=2+int(per_item),accepted=2,rejected=int(per_item))
    assert attrs["records.amount_usd"]=={"unit":{"fixed":"usd"}}
    assert attrs["records.weight_kg"]=={"unit":{"fixed":"kg"}}
    assert all("unit" not in p for p in ProgramIndex(r.graph).properties.values())


def test_document_evidence_and_code_and_symbol_candidates_are_retained(tmp_path):
    data = ("entry_id,amount,status_code,torque (Nm),mass_kg\n"
            "1,4,A,3,7\n2,8,I,?,9\n3,4,?,7,8\n")
    calls = []
    def confirm(req):
        if req["task"]=="AttrSemanticsExtraction":
            calls.append(req)
        return choose(req)
    r,attrs,c = run(tmp_path,{"items.csv":data,
        "guide.md":"amount: 4 = Low, 8 = High.\n\nmass_kg: measured in kg.\n"},confirm)
    req, = calls
    assert [(kind,json.loads(text)[1]) for _,kind,text in req["evidence"][1:]]==[
        ("DOC",{"value_labels":{"4":"Low","8":"High"}}),("STAT",{"codes":["A","I"]}),
        ("STAT",{"unit_symbol":"Nm"}),("DOC",{"unit":"kg"})]
    assert attrs["items.status_code"]==attrs["items.torque_nm"]=={"na_values":["?"]}
    assert attrs["items.amount"]=={"value_labels":{"4":"Low","8":"High"}}
    assert c.validation["metrics"]=={"avg_items_mass_kg":8}
    assert r.epoch_telemetry[1]["attribute_items"]["candidates"]==4


def test_unobserved_and_conflicting_units_remain_candidates(tmp_path):
    result = build(files(tmp_path,{"entries.csv":"id,mass_kg\n1,2\n2,3\n"}))
    rel, = result.pool.relations
    fid = rel.fields["mass_kg"].id
    objects = {o.id:o for o in result.graph.objects if getattr(o,"test",None)!="FIELD_SEMANTICS"}
    for unit in (None,"g","kg"):
        if unit:
            ev = rel.context.evidence("FIELD_SEMANTICS",dict(field=fid,items={"unit":unit}),anchors=(fid,))
            objects[ev.id] = ev
        batch, = (t for t in presentation(result.pool,objects) if t.attributes)
        assert json.loads(batch.registry.request()["evidence"][1][2])[1]=={"unit":"kg"}


@pytest.mark.parametrize("client",[None,choose])
def test_verified_codebook_takes_precedence_over_a_sentinel_spelling(tmp_path,client):
    inputs = {"schema.sql":"CREATE TABLE regions(code text primary key,label text);"
              "CREATE TABLE people(id int primary key,region_code text references regions(code));",
              "regions.csv":"code,label\nNA,North America\nEU,Europe\n",
              "people.csv":"id,region_code\n11,NA\n12,EU\n13,NA\n"}
    _,attrs,_ = run(tmp_path,inputs,client)
    for col in ("regions.code","people.region_code"):
        assert attrs[col]=={"value_labels":{"NA":"North America","EU":"Europe"}}


def test_document_codebook_only_displaces_the_decoded_sentinel(tmp_path):
    def decode(req):
        if req["task"]!="AttrSemanticsExtraction":
            return choose(req)
        symbol,origin = by_header(req)["status"]
        return {"items":[[symbol,"value_labels",origin]]}
    inputs = {"regions.csv":"id,status\n1,NA\n2,EU\n3,NA\n4,?\n",
              "guide.md":"# Regions\n\nstatus: NA = North America, EU = Europe.\n"}
    _,attrs,_ = run(tmp_path,inputs,decode)
    assert attrs["regions.status"]=={"value_labels":{"NA":"North America","EU":"Europe"},"na_values":["?"]}


def test_sparse_measures_can_supply_uniform_unit_after_missing_prefix(tmp_path):
    data = "".join(f"{i},\n" for i in range(60))+"60,12 kg\n61,13 kg\n"
    _,attrs,_ = run(tmp_path,{"records.csv":"id,mass\n"+data})
    assert attrs["records.mass"]=={"unit":{"fixed":"kg"}}


def test_declining_metadata_does_not_change_verified_arithmetic(tmp_path):
    seen = []
    def decline(req):
        if req["task"]=="AttrSemanticsExtraction":
            seen.append(by_header(req))
            return {"items":[]}
        return choose(req)
    data = "row_id,amount,total,volume,status\n1,25,25%,-999,A\n2,-999,5%,-999,I\n3,0,0%,-999,A\n"
    r,attrs,compiler = run(tmp_path,{"observations.csv":data,
        "readme.md":"amount: -999 means missing.\nvolume: missing values are coded as -999.\n\n"
                    "status: A = Active, I = Inactive.\n"},decline)
    assert [set(items) for items in seen]==[{"status"}]
    assert "value_labels" not in attrs["observations.status"]
    assert all(p.keys()=={"label","description"} for p in ProgramIndex(r.graph).properties.values())
    assert attrs["observations.amount"]=={"na_values":["-999"]}
    assert attrs["observations.total"]=={"unit":{"fixed":"%"}}
    assert compiler.validation["metrics"]=={"sum_observations_amount":25,"avg_observations_total":10}


def test_value_units_exclude_alphanumeric_identifiers_and_plain_title_case(tmp_path):
    seen = []
    def propose(req):
        if req["task"]=="AttrSemanticsExtraction":
            seen.append(by_header(req))
        return choose(req)
    data = ("ProductID,CustomerID2,Operator_Code,Tag,Price_Total,Output_Label,Mass,Value\n"
            "G100,M211,1kg,W200,15,7,3kg,USD12\nG101,M212,2kg,W201,18,6,4kg,USD18\n")
    _,fields,_ = run(tmp_path,{"catalog.csv":data},propose)
    assert fields["catalog.mass"]["unit"]=={"fixed":"kg"}
    assert fields["catalog.value"]["unit"]=={"fixed":"usd"}
    assert all("unit" not in f for k,f in fields.items() if k not in ("catalog.mass","catalog.value"))
    assert all("Price_Total" not in req and "Output_Label" not in req for req in seen)


def test_large_int64_sentinel_detection_does_not_overflow(tmp_path):
    data = "id,huge_val\n1,-9824821297572060\n2,9824821297572061\n3,-999\n"
    result, attrs, _ = run(tmp_path, {"big.csv": data})
    assert result.pool.relations[0].attributes["huge_val"].suspect_missing == ("-999",)
    assert "na_values" not in attrs["big.huge_val"]


@pytest.mark.parametrize("client",[None,choose])
def test_signed_measure_preserves_negative_nines_without_evidence(tmp_path,client):
    raw = "id,amount\n1,-999\n2,-9999\n3,-99999\n4,4\n"
    _,attrs,c = run(tmp_path,{"ledger.csv":raw},client)
    assert "na_values" not in attrs["ledger.amount"]
    assert "NULLIF" not in json.dumps(c.last_readback["semantic_model"]["metrics"])
    assert c.validation["metrics"]["sum_ledger_amount"] == -110993


@pytest.mark.parametrize("client",[None,choose])
def test_declared_numeric_sentinel_is_excluded(tmp_path,client):
    data = "id,amount\n1,-999\n2,-9999\n3,12\n"
    _,attrs,c = run(tmp_path,{"charges.csv":data,"credits.csv":data.replace("12","13").replace("id,","entry_id,"),
        "readme.md":"# Charges\n\namount: -999 = missing.\n\n# Credits\n\namount: -999 is a valid number.\n"},client)
    assert attrs["charges.amount"]["na_values"] == ["-999"]
    assert "na_values" not in attrs["credits.amount"]
    assert c.validation["metrics"] == {"sum_charges_amount":-9987,"sum_credits_amount":-10985}


def test_text_and_numeric_sentinel_policy_agrees(tmp_path):
    raw = "id,amount,quantity\n1,-999.00,-999\n2,NA,7\n3,4.2,8\n"
    _,attrs,c = run(tmp_path,{"observations.csv":raw,"readme.md":"amount: -999 means missing.\n"
        "quantity: -999 indicates missing.\n"})
    assert set(attrs["observations.amount"]["na_values"]) == {"NA","-999.00"}
    assert attrs["observations.quantity"]["na_values"] == ["-999"]
    assert c.validation["metrics"] == {"sum_observations_amount":4.2,"sum_observations_quantity":15}


@pytest.mark.parametrize("client",[None,choose])
def test_declared_codebook_overrides_sentinel_pattern(tmp_path,client):
    raw = "id,amount\n1,-999\n2,2\n3,-999\n4,2\n"
    _,attrs,c = run(tmp_path,{"codes.csv":raw,"readme.md":"amount: -999 = Reversal, 2 = Standard.\n"},client)
    assert attrs["codes.amount"] == {"value_labels":{"-999":"Reversal","2":"Standard"}}
    assert not c.validation["metrics"]


def test_currency_prefix_header_unit_and_non_unit_prepositions():
    from types import SimpleNamespace
    from witnessgraph.candidates.attributes import header_unit
    from witnessgraph.induction.documents import _unit_text
    assert header_unit("eur_amount") == "eur"
    assert header_unit("usd_price") == "usd"
    assert _unit_text(SimpleNamespace(classification="DEFINITION", text="categorization given in this document")) is None
    assert _unit_text(SimpleNamespace(classification="UNIT", text="Fixed amount of the fee in euros per transaction.")) == "eur"
    assert _unit_text(SimpleNamespace(classification="UNIT", text="In this table, values are specified in USD.")) == "usd"


def test_untyped_param_dimensional_unification_preserves_strict_unit_conflicts():
    from types import SimpleNamespace
    from witnessgraph.ir import Atom, Evidence, EvidenceState, FieldRef, ObservationScope, SourceRef, make
    from witnessgraph.induction.lowering import lower_doc
    from witnessgraph.induction.symbols import LocalSymbolRegistry

    src = make(SourceRef, path="fees.json", kind="json", sha256="0"*64, locator="{}", completeness="COMPLETE")
    f_fixed = make(FieldRef, owner=src.id, name="fixed_amount", raw="fixed_amount", ordinal=0, dtype="DECIMAL", nullable=False, unit="eur", lineage=(src.id,))
    f_rate = make(FieldRef, owner=src.id, name="rate", raw="rate", ordinal=1, dtype="INT64", nullable=False, unit=None, lineage=(src.id,))
    f_other = make(FieldRef, owner=src.id, name="other", raw="other", ordinal=2, dtype="INT64", nullable=False, unit=None, lineage=(src.id,))
    ev = make(Evidence, claim='{"text":"fee = fixed_amount + rate * transaction_value / 10000"}', root=src.id, anchors=(src.id,), test="DOCUMENT_CLAUSE", scope=ObservationScope.DOCUMENT, completeness="COMPLETE", scope_hash="0"*64, state=EvidenceState.DECLARED, support=None)

    reg = LocalSymbolRegistry("DocClauseToAST", {o.id: o for o in (src, f_fixed, f_rate, f_other)})
    reg.add_evidence(ev, "DOC")
    s_src = reg.add_symbol(src, "e0", kind="SRC")
    s_fixed = reg.add_symbol(f_fixed, "e0", kind="FIELD")
    s_rate = reg.add_symbol(f_rate, "e0", kind="FIELD")
    s_other = reg.add_symbol(f_other, "e0", kind="FIELD")
    s_param = reg.literal("transaction_value", "DECIMAL", "e0", "TYPED_QUERY_PARAMETER")
    s_lit = reg.literal(10000, "INT64", "e0", "DOC_LITERAL")
    s_out = reg.plan("OUT", "fee", "e0")

    # 1. fee = fixed_amount (eur) + rate * PARAM(transaction_value) / 10000 -> succeeds with unit='eur'
    resp_ok = {
        "nodes": [
            [["SCAN", s_src], ["e0"]],
            [["COL", "n0", s_fixed], ["e0"]],
            [["COL", "n0", s_rate], ["e0"]],
            [["PARAM", s_param], ["e0"]],
            [["LIT", s_lit], ["e0"]],
            [["MUL", "n2", "n3"], ["e0"]],
            [["DIV", "n5", "n4"], ["e0"]],
            [["ADD", "n1", "n6"], ["e0"]],
            [["PROJECT", "n0", [[s_out, "n7"]]], ["e0"]],
        ],
        "root": "n8", "key": [], "grain": [], "guard": None, "policies": [],
    }
    prog = lower_doc(reg, resp_ok, name="fee")
    add_expr = [o for o in prog.objects if getattr(o, "op", None) == "ADD"][0]
    assert add_expr.unit == "eur"

    # 2. fixed_amount (eur) + other_col (None, no PARAM) -> still rejected as unit conflict!
    resp_bad = {
        "nodes": [
            [["SCAN", s_src], ["e0"]],
            [["COL", "n0", s_fixed], ["e0"]],
            [["COL", "n0", s_other], ["e0"]],
            [["ADD", "n1", "n2"], ["e0"]],
        ],
        "root": "n3", "key": [], "grain": [], "guard": None, "policies": [],
    }
    with pytest.raises(ValueError, match="unit conflict"):
        lower_doc(reg, resp_bad, name="bad_fee")


@pytest.mark.parametrize("client",[None, choose])
def test_conflicting_or_illustrative_missing_codes_do_not_delete_data(tmp_path,client):
    data = "id,amount,quantity\n1,-999,-9999\n2,9,1\n"
    doc = ("amount: -999 denotes missing.\n\namount: -999 means Reversal.\n"
           "# Examples\n\nquantity: -9999 means missing.\n")
    _,attrs,c = run(tmp_path,{"events.csv":data,"readme.md":doc},client)
    assert not any("na_values" in items for items in attrs.values())
    assert c.validation["metrics"] == {"sum_events_amount":-990,"sum_events_quantity":-9998}


@pytest.mark.parametrize("client",[None, choose])
def test_tabular_missing_code_applies_only_to_its_documented_field(tmp_path,client):
    data = "id,quantity,amount\n1,-999,-999\n2,9,1\n"
    book = "| quantity | meaning |\n| --- | --- |\n| -999 | Missing value |\n"
    _,attrs,c = run(tmp_path,{"items.csv":data,"readme.md":book},client)
    assert attrs["items.quantity"]["na_values"] == ["-999"] and "na_values" not in attrs["items.amount"]
    assert c.validation["metrics"] == {"sum_items_amount":-998,"sum_items_quantity":9}


def test_int64_physical_array_is_never_coerced_to_float_for_detection(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as parquet
    from witnessgraph.registry import SourceRegistry

    values = [-(2**63), 2**63-1, -999, -99999]
    parquet.write_table(pa.table({"row_id":range(4),"amount":pa.array(values,type=pa.int64())}),tmp_path/"data.parquet")
    (tmp_path/"readme.md").write_text("amount: missing value sentinel: -999.\n")
    reg = SourceRegistry(tmp_path).scan()
    result = build(reg)
    facts = result.pool.relations[0].attributes["amount"]
    assert set(facts.suspect_missing) == {"-999", "-99999"}
    assert facts.confirmed_items()["na_values"] == ["-999"] and facts.anchors["na_values"]
    model = compile_ob(result,OfficialOB(reg)).project(result.graph).documents["semantic_model"]
    metric, = model["metrics"]
    sql = metric["expression"]["dialects"][0]["expression"]
    assert "NULLIF" in sql and "-99999" not in sql


def test_unbound_document_does_not_apply_to_homonyms(tmp_path):
    raw = "entry_id,amount\n1,-999\n2,2\n3,2\n"
    _,attrs,c = run(tmp_path,{"debits.csv":raw,"credits.csv":raw.replace("entry_id,","event_id,"),
                             "readme.md":"amount: -999 means missing.\n"},None)
    assert "na_values" not in attrs["debits.amount"] and "na_values" not in attrs["credits.amount"]
    assert c.validation["metrics"] == {"sum_debits_amount":-995,"sum_credits_amount":-995}


@pytest.mark.parametrize("client",[None,choose])
@pytest.mark.parametrize("last,doc,confirmed",[
    ("Missing","",True),
    ("Valid","",False),
    ("Missing","amount: -999 denotes an ordinary reversal.\n",False),
])
def test_physical_missing_code_requires_consistent_field_bound_meaning(tmp_path,client,last,doc,confirmed):
    data = ("row_id,amount,amount_label\n1,-999,Missing\n2,3,Recorded\n3,8,Recorded\n"
            f"4,-999,{last}\n5,3,Recorded\n")
    inputs = {"transactions.csv":data}
    if doc:
        inputs["readme.md"] = doc
    _,attrs,c = run(tmp_path,inputs,client)
    assert attrs["transactions.amount"].get("na_values",[]) == (["-999"] if confirmed else [])
    assert c.validation["metrics"] == {"sum_transactions_amount":14 if confirmed else -1984}
