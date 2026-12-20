"""Section binding and rule satisfiability are invariant to table order and labels."""
from dataclasses import replace
import json

import pytest

from witnessgraph.build import build
from witnessgraph.compiler.dab import native_contract
from witnessgraph.induction.documents import Documents
from witnessgraph.induction.policies import POLICY_VERSION
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.catalog import WitnessGraphLayer

TAG = "RULE_TABLE_VACUOUS_EMPTY_WILDCARD_V2"


def inputs(tmp_path, *, column="shades", scalar="boxed", extra="", flag=None, unrelated=False,
           subject=True, negative=False):
    tmp_path.mkdir(exist_ok=True)
    rows = [{column: [], scalar: None, "zones": ["a"], "weight": 8},
            {column: ["v"], scalar: True, "zones": [], "weight": 3},
            {column: [], scalar: False, "zones": [], "weight": 6},
            {column: None, scalar: False, "zones": ["a"], "weight": 7},
            {scalar: True, "zones": ["b"], "weight": 8}]
    if flag:
        for row in rows:
            row.update(flag)
    (tmp_path/"matrix.json").write_text(json.dumps(rows))
    (tmp_path/"observations.json").write_text(json.dumps([{column:"v",scalar:True,"zones":"a"},
                                                           {column:"z",scalar:None,"zones":"b"}]))
    if unrelated:
        (tmp_path/"aux.json").write_text(json.dumps([{column:"f",scalar:True,"description":"x"}]))
    text = ("# Table of Contents\n1. "+column+"\n\n# Applicability rules\n\n"+
            ("Use the table matrix.json.\n\n" if subject else "")+
            "Each rule applies when all filter conditions match.\n\n"+
            f"- **{column}**: list type. A list of allowed values.\n"+
            f"- **{scalar}**: boolean. Filter for this rule.\n"+
            "- **zones**: array of allowed values.\n- **weight**: numeric output.\n\n"+
            ("If a field is null it applies to all possible values.\n" if not negative else "")+
            "\n"+extra)
    (tmp_path/"guide.md").write_text(text)
    (tmp_path/"readme.md").write_text("Documentation for observations.json\n\nDescription: Sample records.\n\n"
                                      f"- {column}: string type.\n- {scalar}: bool.\n")
    return SourceRegistry(tmp_path).scan()


def client(req):
    if req["task"] in ("DocClauseToAST","L2ConflictArbitration"):
        return {"abstain":"AMBIGUOUS"}
    return dict(pick="o0",cite=["e0"],alt=[])


def rules(doc):
    nodes = {n["id"]:n for n in doc["nodes"]}
    for n in nodes.values():
        if n.get("kind") in ("collection_rule","scalar_rule"):
            yield nodes[n["roles"]["field"]]["args"][1], n, nodes.get(n["roles"].get("predicate"))


@pytest.mark.parametrize("column,scalar", [("shades","boxed"), ("flavors","packed")])
@pytest.mark.parametrize("subject,unrelated",[(True,True),(False,True),(False,False)])
def test_section_subject_is_invariant(tmp_path,column,scalar,subject,unrelated):
    full = build(inputs(tmp_path,column=column,scalar=scalar,subject=subject,unrelated=unrelated))
    objects = {o.id:o for o in full.graph.objects}
    for order in (full.pool.relations,list(reversed(full.pool.relations))):
        docs = Documents(replace(full,pool=replace(full.pool,relations=order)),objects)
        for r,f in docs.fields:
            lines = [(c.relative_path,c.line_start) for c,e in docs.by_field[f.id]]
            if f.name in (column,scalar):
                if r.name=="matrix":
                    assert len(lines)==2 and all(file=="guide.md" for file,_ in lines)
                    assert f.id in docs.filters
                else:
                    assert not any(file=="guide.md" for file,_ in lines)
                    assert f.id not in docs.filters
            if f.name=="description":
                assert not lines
            if f.name=="weight":
                assert f.id not in docs.filters
        for t in docs.tasks():
            if t.document.relative_path=="guide.md" and t.document.concept in (column,scalar):
                assert {s[3] for s in t.registry.request()["symbols"] if s[1]=="SRC"}=={"matrix"}


@pytest.mark.parametrize("mode",["wg_27b_auto","wg_27b_strict"])
def test_rule_wildcard_is_a_default_not_a_fact(tmp_path,mode):
    assert POLICY_VERSION=="automatic-v2"
    result = build(inputs(tmp_path), mode=mode,llm_client=client)
    doc = native_contract(result.graph)
    exposed = {k:(n,p) for k,n,p in rules(doc)}
    assert set(exposed)=={"shades","zones","boxed"}, result.epoch_telemetry
    assert exposed["boxed"][0]["null_policy"]=="WILDCARD"
    assert exposed["boxed"][1]["op"]=="OR"
    root,pred = exposed["shades"]
    sat = root["drift"]["satisfiability"]
    assert sat["vacuous_rows"]==2 and sat["sole_empty_rows"]==1 and sat["vacuous_rule_rows"]==3
    assert root["drift"]["r_null"]==root["drift"]["r_missing"]==.2
    assert pred["null_policy"]=="WILDCARD"
    payload = WitnessGraphLayer(doc).resolve([root["id"]])
    if mode.endswith("auto"):
        assert pred["empty_collection_policy"]=="WILDCARD"
        slot = next(s for s in payload["assumptions"] if s["kind"]=="empty_collection_policy")
        assert (slot["assumption_tag"],slot["param"],slot["exposure"])==(TAG,"OVERRIDABLE","CONDITIONAL")
        assert slot["state"]=="UNDERDETERMINED" and payload["executable"]
    else:
        assert pred["empty_collection_policy"]=="UNRESOLVED"
        assert any(s["kind"]=="empty_collection_policy" and s["exposure"]=="CANDIDATE"
                   for s in payload["unresolved"])
        assert not payload["executable"]


@pytest.mark.parametrize("extra,flag,negative",[
    ("An empty allow-list denies all values.",None,False),
    ("An empty list matches nothing.",None,False),
    ("Empty lists match no input.",None,False),
    ("Shades OR zones may match.",None,False),
    ("Either filter suffices.",None,False),
    ("The value must not be in shades.",None,False),
    ("Apply exactly one matching rule.",None,False),
    ("Reserved rules are disabled.",None,False),
    ("",{"archived":True},False),("",{"active":False},False),("",{"state":"inactive"},False),
    ("",None,True)])
def test_contrary_rule_constraints_prevent_relaxation(tmp_path,extra,flag,negative):
    result = build(inputs(tmp_path,extra=extra,flag=flag,negative=negative),mode="wg_27b_auto",llm_client=client)
    doc = native_contract(result.graph)
    selected = [pred["empty_collection_policy"] for _,root,pred in rules(doc) if root["kind"]=="collection_rule"]
    assert selected==["EMPTY_SET","EMPTY_SET"]


def test_ordinary_entity_lists_retain_set_semantics(tmp_path):
    (tmp_path/"users.json").write_text('[{"tags":["m"],"hobbies":[]},{"tags":[],"hobbies":["v"]}]')
    (tmp_path/"guide.md").write_text("# Users\n\ntags: list of labels.\nhobbies: list of interests.\n\n"
                                     "If a field is null it applies to all possible values.")
    result = build(SourceRegistry(tmp_path).scan(),mode="wg_27b_auto",llm_client=client)
    assert [pred["empty_collection_policy"] for _,_,pred in rules(native_contract(result.graph))]==["EMPTY_SET"]*2


def test_compact_rule_declarations_are_scoped(tmp_path):
    inputs(tmp_path)
    (tmp_path/"guide.md").write_text("# Rules\nUse matrix.json. All filters must match.\n"
            "shades: list of allowed values.\nboxed: bool.\nzones: array of strings.\nNULL = WILDCARD.\n")
    result = build(SourceRegistry(tmp_path).scan(),mode="wg_27b_auto",llm_client=client)
    exposed = {k:(n,p) for k,n,p in rules(native_contract(result.graph))}
    assert exposed["boxed"][0]["null_policy"]=="WILDCARD"
    assert exposed["zones"][1]["empty_collection_policy"]=="WILDCARD"


def test_anchored_plan_is_separate_from_executable_programs(tmp_path):
    from witnessgraph.build import compile_dab
    from witnessgraph.runtime.catalog import wire_bytes
    root = tmp_path/"synthetic"
    root.mkdir()
    (root/"rules.json").write_text(json.dumps([
        {"region":[],"urgent":False,"share":"1.2%-4.0%","band":"20k-3m","result":2},
        {"region":["b"],"urgent":None,"share":">4.0%","band":"<20k","result":5}]))
    (root/"events.json").write_text(json.dumps([
        {"region":"a","urgent":True,"cycle":2024,"ordinal":366,"quantity":20,"damaged":False},
        {"region":"b","urgent":False,"cycle":2024,"ordinal":50,"quantity":10,"damaged":True}]))
    (root/"rules.md").write_text("# Rules\n\nUse rules.json. All filters must match.\n\n"
        "region: array of allowed locations.\nurgent: bool. Filter for urgent orders.\n"
        "share: string type. Monthly ratio between total and damaged volume.\n"
        "band: string type. Monthly volume.\nresult: numeric output.\n\n"
        "Charge = result * quantity.\n\nIf a field is null it applies to all possible values.\n\n"
        "# Damage\n\nDamage is defined as the ratio of damaged volume over total volume.\n")
    (root/"events.md").write_text("Data from events.json.\n\ncycle: calendar year.\nordinal: day of the year.\n"
                                   "quantity: amount in kilograms.\ndamaged: boolean.\n")
    result = build(SourceRegistry(root).scan(),mode="wg_27b_auto",llm_client=client)
    compiler = compile_dab(result,lambda layer:layer)
    result.release(tmp_path/"store",compiler)
    doc = compiler.last_readback
    layer = WitnessGraphLayer(doc,"readable_indexed")
    node, = [n for n in doc["nodes"] if n.get("kind")=="computation_steps"]
    plan = node["dependency_plan"]
    assert not plan["executable"] and plan["calendar"]["ordinal"]=="ordinal"
    assert plan["intervals"]["share"]["scale"]=={"%":"1/100"}
    assert plan["intervals"]["band"]["scale"]=={"k":1000,"m":1000000}
    assert plan["active_policies"]["empty_collection_policy"][0]["assumption_tag"]==TAG
    assert plan["multi_match_policy"]["multi_match_reducer"]["selected"]=="KEEP_BAG"
    assert plan["multi_match_policy"]["multiplicity"]["selected"]=="ALL_MATCHES"
    assert "rules.md:11" in plan["citations"] and "rules.md:17" in plan["citations"]
    actions = [s["action"] for s in plan["computation_steps"]]
    assert "before rule joins" in actions[1] and "FILTER (WHERE damaged)" in actions[1]
    assert "Charge = result * quantity" in actions
    for token in ("charge","monthly","damage","boundary"):
        assert node["id"] in {r["id"] for r in layer.browse(token)["items"]}
    compact = layer.resolve([node["id"]])
    assert wire_bytes(compact)<=3072 and compact["complete"] and not compact["executable"]
    assert compact["needs_replay"] and "computation_steps" in compact["summary"]
    assert "excerpt_sha256" in str(layer.resolve([node["id"]],{"verbose":True}))


def test_encoding_inspection_is_value_driven():
    from witnessgraph.induction.blueprints import calendar_encoding,interval_encoding
    assert calendar_encoding([2020,2021],[366,365])
    assert not calendar_encoding([2021],[366]) and not calendar_encoding([2024],[0])
    assert not calendar_encoding(["x"],["y"])
    assert not interval_encoding(["open","closed","1"])
    assert interval_encoding(["[2,5)","≥5"])["boundary"]=="AS_WRITTEN"
    assert interval_encoding(["manual","<2",">3"])["literals"]==["manual"]
