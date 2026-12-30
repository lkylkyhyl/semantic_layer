"""Protocol parity, counterexamples, policy invariants and isolated three-epoch integration."""
from copy import deepcopy
from dataclasses import replace, FrozenInstanceError
from hashlib import sha256
import json
from pathlib import Path

import pyarrow as pa
import pytest
from jsonschema import Draft202012Validator, ValidationError

from witnessgraph.build import build, compile_ob, compile_burr, compile_dab
from witnessgraph.canonical import canonical_json, digest
from witnessgraph.evidence.scopes import observation
from witnessgraph.induction.client import (MODEL, INVALID_PROPOSAL, QwenClient, NoRedirect,
                                           discover_endpoint, endpoints, extract_json)
from witnessgraph.induction.lowering import lower_doc
from witnessgraph.induction.policies import (Policy, CANONICAL_POLICY_JSON, POLICY_SHA256, apply_policies,
                                             preferred, decision)
from witnessgraph.induction.prompts import fits,render
from witnessgraph.induction.reconcile import (slice_clauses, classify, enum_drift, collection_drift,
                                             definition_conflicts, membership_sensitivity, counterfactual)
from witnessgraph.induction.schemas import CAPS, bind, schemas
from witnessgraph.induction.symbols import LocalSymbolRegistry
from witnessgraph.ir import (Atom, Backbone, Completeness, DecisionSlot, EvidenceState, Expr, FieldRef,
                             ObservationScope, SourceRef, View, make)
from witnessgraph.registry import SourceRegistry, file_hash
from witnessgraph.runtime.catalog import WitnessGraphLayer, size
from witnessgraph.runtime.gates import Gates
from witnessgraph.runtime.snapshot import SnapshotStore
from witnessgraph.solver.cegis import WitnessCEGIS, Status
from witnessgraph.solver.factors import ZERO, tabulate, score
from witnessgraph.verify.dispatch import AdaptiveWitnessVerify, Check, Verification
from wg_experiments.runners.eval_27b_dab import assert_not_frozen_task_path
from wg_experiments.runners.phase3 import ROOT, records, append
from wg_experiments.validation.official import OfficialOB, catalog
from wg_experiments.validation.burr_reader import burr_reader

REFERENCE = ROOT.parent/"witnessgraph_design_review_20261215/phase0"
DOC = "DocClauseToAST"
PICK = dict(pick="o0",cite=["e0"],alt=[])


def ast(*ops, policies=(), root=None, key=(), grain=(), guard=None):
    return dict(nodes=[[list(node),["e0"]] for node in ops],root=root or f"n{len(ops)-1}",
                key=list(key),grain=list(grain),policies=list(policies),guard=guard)


def request(task="EntityBundleLabeling"):
    kinds = CAPS[task][3].split()
    return dict(task=task,symbols=[["s0","SRC","REL","events","e0"],["s1","FIELD","INT","x","e0"]],
                evidence=[["e0","DOC","Events and their count"]],
                options=[["o0",kinds[0],["s0"],"One source"]] if kinds else [])


@pytest.mark.parametrize("task",CAPS)
def test_protocol_exact_match_and_binding(task):
    inp,out = schemas(task)
    Draft202012Validator.check_schema(inp)
    Draft202012Validator.check_schema(out)
    assert json.loads((REFERENCE/"schemas.json").read_text())[task]=={"input":inp,"output":out}
    req = request(task)
    assert fits(task,render(req))
    result = ast(("SCAN","s0"),("COL","n0","s1")) if task==DOC else PICK
    bind(req,result)
    for reason in ("AMBIGUOUS","NO_ANCHOR","CONFLICT","UNSUPPORTED"):
        bind(req,dict(abstain=reason))
    with pytest.raises(ValidationError):
        bind(req, result | {"explanation":"untrusted"})
    with pytest.raises(ValidationError):
        bind(req,{"abstain":"wrong"})
    bad = deepcopy(req)
    bad["symbols"][1][0] = "s0"
    with pytest.raises(ValueError,match="/symbols/1"):
        bind(bad,result)
    if task!=DOC:
        for bad in ({"cite":["e1"]},{"pick":"o1"},{"alt":["o0"]},{"alt":["o1"]}):
            with pytest.raises(ValueError):
                bind(req,PICK|bad)


@pytest.mark.parametrize("bad",[
    ast(("SCAN","s9")), ast(("SCAN","s0"),("COL","n1","s1")),
    ast(("SCAN","s0"),("PROJECT","n0",[["s1","n2"]])),
    ast(("SCAN","s0"),guard="n1"),ast(("SCAN","s0"),key=["n1"]),
    ast(("SCAN","s0"),grain=["n1"]),ast(("SCAN","s0"),root="n8"),
    ast(("SCAN","s0"),policies=[["n1","unit","s1","e0"]]),
    ast(("SCAN","s0"),policies=[["n0","unit","s1","e7"]]),
    ast(("SCAN","s0"),policies=[["n0","unit","s5","e0"]]),
    ast(("SCAN","s0"),policies=[["n0","unit","s1","e0"],["n0","unit","s0","e0"]]),
    ast(("SCAN","s0"),policies=[["n0","multi_match_reducer","n3","e0"]]),
])
def test_reject_nonlocal_refs(bad):
    with pytest.raises(ValueError):
        bind(request(DOC),bad)


@pytest.mark.parametrize("port",[18045,18100,8080])
def test_reject_port_before_transport(port):
    with pytest.raises(PermissionError,match="18045 is forbidden" if port==18045 else "unapproved"):
        QwenClient(f"http://127.0.0.1:{port}/v1",transport=lambda *a:pytest.fail("network"))


@pytest.mark.parametrize("bad",["http://outside.invalid:18188/v1","https://127.0.0.1:18166/v1",
                                 "http://user@127.0.0.1:18188/v1","http://localhost:18188/redir"])
def test_loopback_only(bad):
    with pytest.raises(PermissionError):
        endpoints(bad)
    with pytest.raises(PermissionError):
        NoRedirect().redirect_request(None)


def completion(content):
    return dict(choices=[dict(message=dict(content=content))],usage=dict(prompt_tokens=45,completion_tokens=9))


@pytest.mark.parametrize("mode,task,seconds,success",[
    ("ma",DOC,38,True), ("mb",DOC,38,True), ("none",DOC,38,False),
    ("ma",DOC,61,False), ("ma","EntityBundleLabeling",38,False),
])
def test_retry_keeps_one_deadline_for_buffered_generation(monkeypatch,mode,task,seconds,success):
    from witnessgraph.induction import client
    monkeypatch.setenv("WG_TRANSIENT_RETRY","1")
    monkeypatch.setenv("WG_V16_MODULES",mode)
    now,requests = [0.0],[]

    def advance(delay):
        now[0] += delay

    monkeypatch.setattr(client,"monotonic",lambda:now[0])
    monkeypatch.setattr(client,"sleep",advance)

    def send(url,body,timeout):
        if body is None:
            return dict(data=[dict(id=MODEL)])
        assert 0<timeout<=60-now[0]
        requests.append(body)
        now[0] += min(timeout,seconds)
        if seconds>timeout:
            raise TimeoutError("buffered completion not ready")
        return completion('{"abstain":"AMBIGUOUS"}')

    c = QwenClient(transport=send)
    result = c.propose(request(task))
    assert now[0]<=60
    assert c.usage["transport_errors"]==int(not success)
    if success:
        assert result=={"abstain":"AMBIGUOUS"} and len(requests)==1
    else:
        assert result==INVALID_PROPOSAL


@pytest.mark.parametrize("seconds,attempts",[(5,2),(38,1)])
def test_document_repair_requires_remaining_generation_time(monkeypatch,seconds,attempts):
    from witnessgraph.induction import client
    monkeypatch.setenv("WG_TRANSIENT_RETRY","1")
    monkeypatch.setenv("WG_V16_MODULES","ma")
    now = [0.0]
    monkeypatch.setattr(client,"monotonic",lambda:now[0])

    def send(url,body,timeout):
        if body is None:
            return dict(data=[dict(id=MODEL)])
        assert timeout>=seconds
        now[0] += seconds
        return completion("{")

    c = QwenClient(transport=send)
    assert c.propose(request(DOC))==INVALID_PROPOSAL
    assert c.usage["calls"]==attempts and c.usage["repairs"]==attempts-1
    assert c.usage["schema_invalid"]==1 and c.usage["transport_errors"]==0


def test_transient_error_still_retries_document_without_changing_request(monkeypatch):
    from witnessgraph.induction import client
    monkeypatch.setenv("WG_TRANSIENT_RETRY","1")
    monkeypatch.setenv("WG_V16_MODULES","ma")
    monkeypatch.setattr(client,"sleep",lambda _:None)
    requests = []

    def send(url,body,timeout):
        if body is None:
            return dict(data=[dict(id=MODEL)])
        requests.append(body)
        if len(requests)==1:
            raise ConnectionError("temporarily unavailable")
        assert timeout>25
        return completion('{"abstain":"NO_ANCHOR"}')

    c = QwenClient(transport=send)
    assert c.propose(request(DOC))=={"abstain":"NO_ANCHOR"}
    assert c.usage["calls"]==2 and not c.usage["transport_errors"]
    assert requests[0]==requests[1] and requests[0]["max_tokens"]==CAPS[DOC][1]


def test_transport_fails_over_ignores_small_model_and_repairs_once(monkeypatch):
    messages = []
    monkeypatch.setenv("HTTP_PROXY","http://invalid.invalid")
    def send(url,body,timeout):
        assert 0<timeout<=60
        if "18188" in url:
            assert body is None
            return dict(data=[dict(id="qwen3.5-4b")])
        if "18166" in url:
            raise TimeoutError
        assert url.startswith("http://127.0.0.1:18080/v1/")
        if body is None:
            return dict(data=[dict(id=MODEL)])
        assert body["model"]==MODEL and not body["chat_template_kwargs"]["enable_thinking"]
        assert body["temperature"]==0 and body["max_tokens"]==400
        messages.append(body["messages"])
        if len(messages)==1:
            return completion(json.dumps(PICK|dict(pick="o5")))
        assert "/pick" in messages[-1][-1]["content"]
        return completion("\x60\x60\x60json\n"+json.dumps(PICK)+"\n\x60\x60\x60")
    c = QwenClient(transport=send)
    assert c.propose(request())==PICK
    assert len(messages)==2
    assert c.usage["prompt_tokens"]==90 and c.usage["completion_tokens"]==18
    assert c.usage["repairs"]==1 and c.usage["invalid_proposals"]==0
    assert c.usage["endpoint_used"].endswith(":18080/v1")


@pytest.mark.parametrize("raw",["[","{}",'{"pick":"o0","pick":"o1"}','{"abstain":"UNKNOWN"}'])
def test_repair_budget(raw):
    def send(url,data,timeout):
        return completion(raw) if data else dict(data=[dict(id=MODEL)])
    c = QwenClient(transport=send)
    assert c(request())==INVALID_PROPOSAL
    assert c.usage["calls"]==2 and c.usage["invalid_proposals"]==1 and c.usage["repairs"]==1


def test_abstain_discovery_and_bad_models():
    def send(url,data,timeout):
        return completion('{"abstain":"CONFLICT"}') if data else dict(data=[dict(id=MODEL)])
    c = QwenClient(transport=send)
    assert "abstain" in c(request())
    assert c.usage["abstains"]==1 and c.usage["repairs"]==0
    assert discover_endpoint(transport=send).endswith("18188/v1")
    with pytest.raises(ConnectionError):
        discover_endpoint(transport=lambda *a:dict(data=[dict(id="different-27b")]))
    with pytest.raises(ValueError):
        extract_json('{"a":0,"a":1}')


@pytest.fixture
def bound(tmp_path):
    text = "# Rules\r\n## Scale\r\n\r\nTotal = x + y. Divide by 12.\r\n\r\n- Example: [A, B]\r\n"
    (tmp_path/"guide.txt").write_bytes(text.encode())
    (tmp_path/"events.csv").write_text("x,y,flag\n2,4,1\n3,6,0\n")
    reg = SourceRegistry(tmp_path).scan()
    clauses = list(slice_clauses(reg.sources["guide.txt"],text))
    ev = clauses[0].evidence(reg.sources["guide.txt"],"scope")
    src = reg.sources["events.csv"]
    fields = [make(FieldRef,owner=src.id,ordinal=i,raw=k,name=k,dtype="DECIMAL",unit=unit,
                   nullable=False,lineage=(src.id,)) for i,(k,unit) in enumerate(zip(("x","y","flag"),("kg","kg","s")))]
    local = LocalSymbolRegistry(DOC,[src,*fields,reg.sources["guide.txt"]])
    e = local.add_evidence(ev,"DOC",clauses[0].text)
    for obj in (src,*fields):
        local.add_symbol(obj,e)
    return local,clauses,text


def test_offsets_literals_and_trust(bound):
    reg,(first,second),text = bound
    assert first.heading_path==("Rules","Scale") and first.line_start==first.line_end==4
    assert text[first.char_start:first.char_end]==first.text
    assert first.excerpt_sha256==sha256(first.text.encode()).hexdigest()
    assert first.source_sha256==sha256(text.encode()).hexdigest()
    assert first.classification=="FORMULA" and second.classification=="EXAMPLE" and not second.exhaustive
    ref = reg.literal(12,"INT64","e0","DOC_LITERAL")
    assert json.loads(reg.resolve(ref,"LIT").value_json)==12
    for val,source in [(9,"DOC_LITERAL"),(4,"MODEL"),(20,"MATHEMATICAL_IDENTITY"),(12,"DDL_LITERAL")]:
        with pytest.raises(ValueError):
            reg.literal(val,"INT64","e0",source)
    with pytest.raises(ValueError):
        reg.add_symbol(make(Atom,kind="DOC_LITERAL",dtype="INT64",value_json="21",
                            anchors=(reg.evidence["e0"].id,)),"e0",kind="LIT")
    with pytest.raises(ValueError):
        reg.add_evidence(replace(reg.evidence["e0"],anchors=()),"DOC")


def test_units_and_typed_ast(bound):
    reg = bound[0]
    base = [("SCAN","s0"),("COL","n0","s1"),("COL","n0","s2")]
    assert lower_doc(reg,ast(*base,("ADD","n1","n2"))).result.unit=="kg"
    assert lower_doc(reg,ast(*base,("RATIO","n1","n2"))).result.unit=="1"
    assert lower_doc(reg,ast(*base[:2],("COUNT","n1"))).result.unit=="count"
    assert lower_doc(reg,ast(*base[:2],("SUM","n1"))).result.unit=="kg"
    with pytest.raises(ValueError,match="unit conflict"):
        lower_doc(reg,ast(*base[:2],("COL","n0","s3"),("ADD","n1","n2")))
    with pytest.raises(ValueError,match="wrong symbol"):
        lower_doc(reg,ast(("LIT","s1")))
    with pytest.raises(ValueError,match="policy target"):
        lower_doc(reg,ast(*base[:2],policies=[["n1","interval_boundary","CO","e0"]]))
    one = reg.literal(1,"INT64","e0","MATHEMATICAL_IDENTITY")
    with pytest.raises(ValueError,match="unjustified"):
        lower_doc(reg,ast(*base[:2],("LIT",one),("DIV","n1","n2")))


@pytest.mark.parametrize("clause,expected",[
    ("A term means a concept","DEFINITION"), ("Cost = x / y","FORMULA"), ("One of A, B","ENUMERATION"),
    ("For example, x","EXAMPLE"), ("Except on weekends","EXCEPTION"), ("Monthly totals","SCOPE"),
    ("Measured in meters","UNIT"), ("Round to 2 decimal places","ROUNDING"), ("Optional input","PARTICIPATION")])
def test_clause_kinds(clause,expected):
    assert classify(clause)==expected


def test_enum_and_multiclause_drift():
    assert enum_drift("AB","AC")==dict(extra=["C"],unobserved=["B"],status="DOC_EXAMPLE_DRIFT")
    assert enum_drift("AB","A",exhaustive=True)["status"]=="MATCH"
    assert enum_drift("AB","ABC",exhaustive=True)["status"]=="ENUM_CONFLICT"
    assert enum_drift("AB","ABC",dictionary=True)["status"]=="DICTIONARY_GAP"
    rules = [("risk","a/b","x","row"),("Risk","a/b","y","row")]
    assert not definition_conflicts(rules)
    assert len(definition_conflicts([*rules,("risk","b/a","z","row")])["risk"])==2


def test_exact_empty_missing_null_and_counterfactuals():
    values = pa.array([None,None,[],[1],[2],[2],[1],[2],[1],[1]])
    profile = collection_drift(values, pa.array([True]+[False]*9))
    assert profile["r_null"]==profile["r_missing"]==profile["r_empty"]==.1
    assert profile["status"]=="HIGH_IMPACT_AMBIGUITY"
    result = membership_sensitivity(pa.array([1,1,2]),values)
    assert result["Sens_match"]==1 and result["observations"]==3
    assert collection_drift([[1]],sens_match=.01)["status"]=="HIGH_IMPACT_AMBIGUITY"
    assert collection_drift([[1]],sens_match=.009)["status"]=="OBSERVED"
    assert counterfactual([1,3],lambda x:x,lambda x:2*x,numeric=True)["Sens_value"]==1
    zero = counterfactual([1,2],lambda x:0,lambda x:x,numeric=True)
    assert zero["undefined_relative_change"] and zero["Sens_value"] is None and zero["absolute_difference"]==3
    with pytest.raises(ValueError):
        counterfactual([1],lambda x:x,lambda x:x,numeric=True,units=("s","kg"))
def test_registered_conditions_are_not_domain_frequencies(bound):
    reg = bound[0]
    assert POLICY_SHA256==sha256(CANONICAL_POLICY_JSON.encode()).hexdigest()
    empty = Policy("empty_collection_policy")
    assert preferred(empty)==("EMPTY_SET","EMPTY_SET_V1")
    def declaration(text):
        return replace(reg.evidence["e0"],claim=text)
    optional, any_value = declaration("This filter is optional."),declaration("Omitted filters are unrestricted.")
    assert preferred(replace(empty,evidence=(optional,)))[0]=="EMPTY_SET"
    assert preferred(replace(empty,evidence=(any_value,)))[0]=="EMPTY_SET"
    assert preferred(replace(empty,evidence=(optional,replace(any_value,state=EvidenceState.SUPPORTED))))[0]=="EMPTY_SET"
    assert preferred(replace(empty,evidence=(optional,any_value)))==("WILDCARD","OPTIONAL_FILTER_EMPTY_ANY_V1")
    reduce = Policy("multi_match_reducer",scalar=True)
    assert preferred(reduce)==(None,"REDUCER_REQUIRED_V1")
    assert preferred(replace(reduce,additive=True,same_unit=False,sum_node="x"))[0] is None
    assert preferred(replace(reduce,additive=True,same_unit=True,sum_node="x"))==("x","ADDITIVE_SUM_ALL_V1")
    assert preferred(Policy("interval_boundary")) is None
    assert preferred(Policy("ratio_denominator")) is None
    assert preferred(Policy("rounding"))==("EXACT","NO_IMPLICIT_ROUND_V1")


@pytest.mark.parametrize("incompatible",[False,True])
def test_joint_pin_backbone_and_replay(incompatible):
    domains = {"n":("SQL3VL","ERROR"),"r":("CC","CO"),"fixed":("ERROR","NULL")}
    factors = [tabulate(domains,["fixed"],lambda v:score(d=int(v=="ERROR")))]
    if incompatible:
        factors.append(tabulate(domains,["n","r"],lambda n,r:None if (n,r)==("SQL3VL","CO") else ZERO))
    seen = []
    def verify(h):
        seen.append((h["n"],h["r"]))
        return Verification("PASS","P8")
    engine = AdaptiveWitnessVerify([Check("hard",("n","r"),("scope","P8"),verify)])
    solver = WitnessCEGIS(domains,factors,engine)
    best = solver.solve()
    policies = {"n":Policy("null_policy"),"r":Policy("interval_boundary",continuous=True),
                "fixed":Policy("zero_denominator_policy")}
    assert best.backbone["fixed"]==Backbone.DETERMINED
    assert best.backbone["r"]==best.backbone["n"]==Backbone.UNDERDETERMINED
    strict = apply_policies(solver,best,policies,"strict")
    s = decision("n",domains["n"],policies["n"],strict)
    assert s.param=="REQUIRED" and s.exposure=="CANDIDATE" and not s.assumption_tag
    seen.clear()
    joint = apply_policies(solver,best,policies,"auto")
    assert joint.solution.backbone==best.backbone and joint.solution.score[:4]==best.score[:4]
    assert joint.solution.assignment["fixed"]=="ERROR" and "fixed" not in joint.tags
    if incompatible:
        assert not joint.compatible and not joint.tags and joint.solution is best
    else:
        assert joint.compatible and ("SQL3VL","CO") in seen
        s = decision("r",domains["r"],policies["r"],joint)
        assert s.selected=="CO" and s.assumption_tag=="INTERVAL_CO_V1"
        assert s.state==s.backbone=="UNDERDETERMINED"
        assert s.param=="OVERRIDABLE" and s.exposure=="CONDITIONAL"


def test_joint_default_losing_tier_one_is_rejected():
    domains = {"n":("SQL3VL","ERROR"),"r":("CC","CO")}
    factor = tabulate(domains,["n","r"],lambda n,r:score(i=int((n,r)!=("SQL3VL","CO"))))
    solver = WitnessCEGIS(domains,[factor])
    best = solver.solve()
    joint = apply_policies(solver,best,{"n":Policy("null_policy"),"r":Policy("interval_boundary",continuous=True)},"auto")
    assert not joint.compatible and joint.solution is best


def _lake(path):
    path.mkdir()
    (path/"entries.csv").write_text("id,cost,kind\n1,3,a\n2,4,b\n3,2,b\n")
    (path/"schema.sql").write_text(
        "CREATE TABLE entries (id integer PRIMARY KEY, cost integer CHECK (cost >= 0), "
        "kind varchar(12) CHECK (kind IN ('a','b')));")
    (path/"guide.md").write_text("# Rules\n\nTotal = sum of cost.\n")
    return SourceRegistry(path).scan()


def _choose(req):
    if req["task"]==DOC:
        c = next(row[0] for row in req["symbols"] if row[1]=="FIELD" and row[3].endswith(".cost"))
        return ast(("SCAN","s0"),("COL","n0",c),("SUM","n1"))
    if req["task"]=="ConditionalRoleJudgment":
        return dict(pick=next(row[0] for row in req["options"] if row[1]=="SUBTYPE"),cite=["e0"],alt=[])
    return dict(PICK)


@pytest.mark.parametrize("mode",["wg_27b_strict","wg_27b_auto"])
def test_released_three_epoch_programs(tmp_path,mode):
    r = _lake(tmp_path/"lake")
    l0 = build(r)
    result = build(r,mode=mode,llm_client=_choose)
    assert len(result.epochs)==3 and result.epochs[0].graph==l0.graph
    assert result.epoch_telemetry[0]["llm_usage"]["calls"]==0
    assert result.epoch_telemetry[1]["accepted_documents"]==1
    assert result.epoch_telemetry[1]["invalid_proposals"]==0
    assert result.epoch_telemetry[1]["replays"]=={"OBSERVED":1}
    assert not result.epoch_telemetry[2]["tasks"]
    assert result.solver.status==Status.OPTIMAL_VERIFIED
    for e in result.epochs:
        Gates(e.graph,r).native()
    with pytest.raises(FrozenInstanceError):
        result.epochs[0].graph.roots = ()
    assert result.recovered["entries.csv"].tables[0].data is not None
    before = [digest(e.graph) for e in result.epochs]
    directory = tmp_path/"store"
    ob,burr,dab = compile_ob(result,OfficialOB(r)),compile_burr(result,burr_reader),compile_dab(result,catalog)
    snap = result.release(directory,ob,burr,dab)
    assert result.recovered["entries.csv"].tables[0].data is None
    assert [s.native_hash for s in result.snapshots]==before
    assert [s.parent for s in result.snapshots]==[None,*(s.id for s in result.snapshots[:2])]
    for s in result.snapshots:
        assert s.stage=="RELEASED" and len(s.gates)==10
        root = directory/"snapshots"/s.id
        assert file_hash(root/"patch.json")==s.native_hash
        assert all((root/name).is_file() for name in ("ob/model.ontology.yaml","burr/projection.ttl","dab/contract.json"))
    assert SnapshotStore(directory).load()["snapshot"]["id"]==snap.id
    assert ob.validation["requires"]==2 and ob.validation["passed"]
    concepts = ob.last_readback["ontology"]["ontology"]
    assert any(c["concept"]=="Entry" and c.get("description") for c in concepts)
    assert not any(c.get("extends")==["Entry"] for c in concepts)
    assert any(c.get("requires")==["value IN ('a','b')"] for c in concepts)
    assert burr.validation["passed"] and burr.validation["rdf_triples"]
    assert not any(c.get("subClassOf") for c in burr.last_readback["classes"])
    assert any(p["column"]=="entries.kind" for p in burr.last_readback["data_properties"])
    assert dab.validation["truncation"]==0 and dab.validation["p95"]<=16000
    artifact = dab.last_readback
    root = next(n for n in artifact["nodes"] if n.get("kind")=="document_contract")
    layer = WitnessGraphLayer(artifact)
    payload = layer.resolve([root["id"]])
    assert payload["complete"] and any(n["op"]=="SUM" for n in payload["nodes"])
    term = layer.resolve(["entries.csv.cost"])
    assert root["id"] in term["roots"] and term["complete"] and size(term)<=8000
    assert root["provenance"][0]["relative_path"]=="guide.md"
    param = next(p for p in payload["params"] if p.get("name")=="rounding")
    if mode.endswith("auto"):
        assert param["policy"]=="OVERRIDABLE" and payload["executable"]
        assert any(row["assumption_tag"]=="NO_IMPLICIT_ROUND_V1" for row in payload["assumptions"])
    else:
        assert param["policy"]=="REQUIRED" and not payload["executable"]
        supplied = layer.resolve([root["id"]],{"params":{param["id"]:"EXACT"}})
        assert supplied["executable"] and not supplied["unresolved"]
        support = {s["id"] for s in supplied["assumptions"]}
        assert param["slot"] in support
        assert all(set(n.get("assumptions",()))<=support and not n.get("unresolved") for n in supplied["nodes"])
        assert layer.resolve([root["id"]])==payload
    with pytest.raises(ValueError):
        layer.resolve([root["id"]],{"params":{param["id"]:"made up"}})


@pytest.mark.parametrize("client",[lambda req:INVALID_PROPOSAL,lambda req:{"pick":"o20","cite":["e0"],"alt":[]},
                                  lambda req:(_ for _ in ()).throw(TimeoutError())])
def test_bad_client_falls_back_without_changing_l0(tmp_path,client):
    reg = _lake(tmp_path/"lake")
    pure = build(reg)
    result = build(reg,mode="wg_27b_auto",llm_client=client)
    assert result.epoch_telemetry[1]["invalid_proposals"] and result.graph==pure.graph
    result.release(tmp_path/"store",compile_dab(result,catalog))
    assert len(set(s.id for s in result.snapshots))==3
    assert len(set(s.native_hash for s in result.snapshots))==1


def test_no_network_in_l0(tmp_path,monkeypatch):
    monkeypatch.setattr(QwenClient,"propose",lambda *args:pytest.fail("network on L0"))
    for mode in ("l0_dm","l0_full"):
        result = build(_lake(tmp_path/mode),mode=mode,llm_client=QwenClient())
        assert not result.epochs and not result.llm_usage


@pytest.mark.parametrize("name",["heLDOut/anything","some-fRoZeN-file","unexpected.jsonl","../bad.txt"])
def test_task_paths_blocked_before_filesystem(monkeypatch,name):
    for method in ("stat","is_symlink","resolve","open","exists","iterdir"):
        monkeypatch.setattr(Path,method,lambda *a:pytest.fail("I/O before lexical guard"))
    with pytest.raises(PermissionError):
        assert_not_frozen_task_path(name)


def test_records_recover_torn_append_only(tmp_path):
    log = tmp_path/"records.jsonl"
    append(log,{"unit":"1"})
    with log.open("ab") as f:
        f.write(b'{"uni')
    assert records(log)==[{"unit":"1"}] and log.read_bytes().endswith(b"\n")
    with log.open("ab") as f:
        f.write(b'bad\n')
    with pytest.raises(ValueError):
        records(log)
def _doc_lake(tmp_path,text):
    root = tmp_path/"data"
    root.mkdir()
    (root/"spec.md").write_text("# Limits\n\n"+text)
    (root/"samples.csv").write_text("x,y\n3,1\n4,2\n5,3\n")
    return SourceRegistry(root).scan()


def _formula(req):
    if req["task"]!=DOC:
        return PICK
    x,y = (next(r[0] for r in req["symbols"] if r[3]=="samples."+n) for n in ("x","y"))
    text = req["evidence"][0][2]
    base = (("SCAN","s0"),("COL","n0",x),("COL","n0",y))
    if " / " in text:
        return ast(*base,("DIV","n1","n2"),("RATIO","n1","n3"))
    return ast(*base,("SUB" if " - " in text else "ADD","n1","n2"))


@pytest.mark.parametrize("conflict",[True,False])
def test_document_definitions_and_l2_triggers(tmp_path,conflict):
    source = _doc_lake(tmp_path,"Total = x + y.\n\nTotal = x "+("-" if conflict else "+")+" y.\n")
    result = build(source,mode="wg_27b_auto",llm_client=_formula)
    assert result.epoch_telemetry[1]["accepted_documents"]==2
    assert result.epoch_telemetry[2]["tasks"].get("L2ConflictArbitration",0)==int(conflict)
    if conflict:
        assert result.epoch_telemetry[1]["sensitivity"][0]["Sens_value"]>0
        decision_slot = next(o for o in result.graph.objects if isinstance(o,DecisionSlot) and o.kind=="definition")
        assert decision_slot.state=="UNDERDETERMINED" and decision_slot.param=="REQUIRED"
    else:
        assert not result.epoch_telemetry[1]["new_conflicts"]
    c = compile_dab(result,catalog)
    result.release(tmp_path/"run",c)
    layer = WitnessGraphLayer(c.last_readback)
    payloads = [layer.resolve([n["id"]]) for n in c.last_readback["nodes"] if n.get("kind")=="document_contract"]
    assert len(payloads)==2 and all(p["complete"] and p["executable"]!=conflict for p in payloads)
    if conflict:
        first,second = payloads
        active = next(n for n in first["nodes"] if n["id"]==first["roots"][0])
        param = next(p for p in first["params"] if p["name"]=="definition")
        chosen = {"params":{param["id"]:active["definition_choice"]}}
        assert layer.resolve(first["roots"],chosen)["executable"]
        assert not layer.resolve(second["roots"],chosen)["executable"]
        assert not layer.resolve(first["roots"])["executable"]


def test_nested_ratio_has_one_denominator_after_joint_policy(tmp_path):
    result = build(_doc_lake(tmp_path,"Total = x / (x / y)."),mode="wg_27b_auto",llm_client=_formula)
    assert result.epoch_telemetry[1]["accepted_documents"]==1
    compiler = compile_dab(result,catalog)
    result.release(tmp_path/"run",compiler)
    graph = {o.id:o for o in result.graph.objects}
    root = next(n for n in compiler.last_readback["nodes"] if n.get("kind")=="document_contract")
    payload = WitnessGraphLayer(compiler.last_readback).resolve([root["id"]])
    ratio = next(n for n in payload["nodes"] if n["op"]=="RATIO")
    assert ratio["ratio_denominator"]==ratio["args"][1]
    assert ratio["zero_denominator_policy"]=="NULL" and ratio["undefined_on_zero"]
    override = {n["id"]:"ERROR" for n in payload["params"] if n["name"]=="zero_denominator_policy"}
    changed = WitnessGraphLayer(compiler.last_readback).resolve([root["id"]],{"params":override})
    assert all(n["zero_denominator_policy"]=="ERROR" and not n["undefined_on_zero"]
               for n in changed["nodes"] if n["op"] in ("DIV","RATIO"))
    assert all(a["selected"]=="ERROR" and a["supplied"] for a in changed["assumptions"]
               if a["kind"]=="zero_denominator_policy")
    assert next(n for n in payload["nodes"] if n["op"]=="DIV")["zero_denominator_policy"]=="NULL"


def test_high_impact_collection_l2_cannot_prove_wildcard(tmp_path):
    source = tmp_path/"data"
    source.mkdir()
    (source/"left.json").write_text('[{"code":1},{"code":2}]')
    (source/"right.json").write_text('[{"code":[1]},{"code":[]},{"code":null},{}]')
    def wildcard(req):
        if req["task"]=="L2ConflictArbitration":
            return PICK | dict(pick="o1")
        return PICK
    result = build(SourceRegistry(source).scan(),mode="wg_27b_auto",llm_client=wildcard)
    assert result.epoch_telemetry[2]["tasks"]=={"L2ConflictArbitration":1}
    c = compile_dab(result,catalog)
    result.release(tmp_path/"store",c)
    doc = c.last_readback
    assert next(n for n in doc["nodes"] if n["op"]=="MEMBER_OF")["empty_collection_policy"]=="EMPTY_SET"
    root = next(n for n in doc["nodes"] if n.get("kind")=="collection_rule")
    payload = WitnessGraphLayer(doc).resolve([root["id"]])
    assert root["drift"]["r_missing"]==root["drift"]["r_empty"]==root["drift"]["r_null"]==.25
    assert payload["complete"] and payload["executable"]
    assert any(a["assumption_tag"]=="EMPTY_SET_V1" for a in payload["assumptions"])
def test_semantic_foreign_key_inheritance_and_atomic_bridges(tmp_path):
    path = tmp_path/"physical"
    path.mkdir()
    (path/"schema.sql").write_text("""
        CREATE TABLE parties(id integer PRIMARY KEY, title text);
        CREATE TABLE owners(id integer PRIMARY KEY REFERENCES parties(id), parent integer REFERENCES owners(id));
        CREATE TABLE items(id integer PRIMARY KEY, title text);
        CREATE TABLE assignments(owner integer REFERENCES owners(id), item integer REFERENCES items(id),
                                 PRIMARY KEY(owner,item));
    """)
    for name,text in (("parties","id,title\n1,a\n2,b\n3,c\n"),("owners","id,parent\n1,1\n2,1\n3,1\n"),
                      ("items","id,title\n4,x\n5,y\n"),("assignments","owner,item\n1,4\n2,4\n3,5\n")):
        (path/(name+".csv")).write_text(text)
    reg = SourceRegistry(path).scan()
    def choose(req):
        for row in req["options"]:
            if row[1] in ("INHERIT","COLLAPSE"):
                return PICK|dict(pick=row[0])
        return PICK
    result = build(reg,mode="wg_27b_auto",llm_client=choose)
    ob,burr = compile_ob(result,OfficialOB(reg)),compile_burr(result,burr_reader)
    result.release(tmp_path/"store",ob,burr)
    maps = {c["name"]:c for c in burr.last_readback["classes"]}
    assert maps["owners_map"]["subClassOf"]==["Party"]
    assert "assignments_map" not in maps
    rels = burr.last_readback["object_properties"]
    assert all(r["belongsToClassMap"]!="assignments_map" for r in rels+burr.last_readback["data_properties"])
    assert not any("owners.id = parties.id" in r.get("join",()) for r in rels)
    assert any(r["belongsToClassMap"]==r["refersToClassMap"]=="owners_map" and r["property"]=="parent"
               and r["join"]==["owners.parent = owners.id"] for r in rels)
    assert any(len(r.get("join",[]))==2 and r["property"]=="assignments" for r in rels)
    assert ob.validation["native_match_checks"] and burr.validation["passed"]
    assert any(c.get("extends")==["Party"] for c in ob.last_readback["ontology"]["ontology"])
    assert all(not r["name"].startswith("link_") for r in ob.last_readback["semantic_model"]["relationships"])

    # A separate incoming role still needs the physical association subject.
    from witnessgraph.compiler.burr import bridge,direct_mapping,normalize
    from witnessgraph.compiler.semantic import burr_views
    incoming,coverage,reasons = direct_mapping(result.schema)
    incoming["object_properties"].append(bridge("owner_assignments","assignments","owners_map","assignments_map",
                                                [("owners.id","assignments.owner")]))
    burr_views(result.graph,incoming,coverage,reasons)
    assert "assignments_map" in {c["name"] for c in normalize(incoming)["classes"]}

    def merge(req):
        return next((PICK|dict(pick=row[0]) for row in req["options"] if row[1]=="SAME_CONCEPT"),PICK)
    merged = build(reg,mode="wg_27b_auto",llm_client=merge)
    model = compile_burr(merged,burr_reader).project(merged.graph).documents
    assert {c["class"] for c in model["classes"] if c["name"] in ("owners_map","parties_map")}=={"Party"}
    assert not any("owners.id = parties.id" in r.get("join",()) for r in model["object_properties"])
    assert burr_reader(model,tmp_path)["passed"]


@pytest.mark.parametrize("modules",["none","all"])
def test_ob_unkeyed_entity_before_links_and_observed_fields(tmp_path,monkeypatch,modules):
    monkeypatch.setenv("WG_V16_MODULES",modules)
    from witnessgraph.compiler.ob_checks import _eob
    lake = tmp_path/"lake"
    lake.mkdir()
    (lake/"teams.csv").write_text("team_id,title\n1,A\n2,B\n3,C\n")
    rows = [f"{i%3+1},{['Open','Closed'][i%2]},{i+.5},{['NA','?',''][i//3%3] if i%2 else f'pending{i}'}"
            for i in range(30)]
    (lake/"visits.csv").write_text("team_id,kind,amount_usd,note\n"+"\n".join(rows*2)+"\n")
    reg = SourceRegistry(lake).scan()
    result = build(reg,mode="wg_27b_auto",llm_client=_choose)
    compiler = compile_ob(result,OfficialOB(reg))
    l0 = result.epochs[0].graph
    reversed_doc = compiler.project(replace(l0,objects=tuple(reversed(l0.objects)))).documents
    result.release(tmp_path/"store",compiler)
    for doc in (reversed_doc,compiler.last_readback):
        concepts = doc["ontology"]["ontology"]
        base = [c for c in concepts if c["type"]=="EntityType" and not c.get("extends")]
        if modules=="none":
            src, = [c for c in base if "identify_by" not in c]
            dst, = [c for c in base if "identify_by" in c]
            assert len(src["relationships"])==5
            assert all(m["concept"]!=src["concept"] for m in doc["mapping"]["concept_mappings"])
        else:
            src, = [c for c in base if c["identify_by"]==["by_wg_occurrence"]]
            dst, = [c for c in base if c is not src]
            assert len(src["relationships"])==6
            mapping, = [m for m in doc["mapping"]["concept_mappings"] if m["concept"]==src["concept"]]
            assert mapping["object_mappings"]==[{"referent_mappings":[
                {"relationship":"by_wg_occurrence","expression":"visits.wg_occurrence"}]}]
        assert any(r["roles"][0]["concept"]==dst["concept"] and r["verbalizes"] for r in src["relationships"])
        assert sum(c.get("extends")==[src["concept"]] for c in concepts)==2
    assert compiler.validation["requires"]==1 and compiler.validation["native_match_checks"]==1
    assert any(c.get("requires")==["value IN ('Closed','Open')"] for c in concepts)
    ds = next(d for d in doc["semantic_model"]["datasets"] if d["name"]=="visits")
    fields = {f["name"]:_eob(f) for f in ds["fields"]}
    assert fields["amount_usd"]["unit"]=={"fixed":"usd"} and fields["note"]["na_values"]==["?","NA"]
    assert compiler.validation["metrics"]=={"sum_visits_amount_usd":900}


def test_ob_repeated_projection_is_the_table_subject(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    rows = [f"{i%8},Name{i%8},Group{i%4},{i%5}" for i in range(160)]
    (lake/"people.csv").write_text("person_id,title,section,visit\n"+"\n".join(rows)+"\n")
    def bundle(req):
        return next((PICK|dict(pick=r[0]) for r in req["options"]
                     if r[1]=="BUNDLE" and "on ('person_id',)" in r[3]),PICK)
    reg = SourceRegistry(lake).scan()
    result = build(reg,mode="wg_27b_auto",llm_client=bundle)
    assert any(isinstance(v,View) and v.kind=="ENTITY_PROJECTION" for v in result.graph.objects)
    compiler = compile_ob(result,OfficialOB(reg))
    result.release(tmp_path/"run",compiler)
    doc = compiler.last_readback
    entity, = [c for c in doc["ontology"]["ontology"] if c["type"]=="EntityType"]
    assert entity["concept"]=="People" and entity["identify_by"]==["by_person_id"]
    assert len(entity["relationships"])==4
    assert "unique_keys" not in doc["semantic_model"]["datasets"][0]
    mapping, = [m for m in doc["mapping"]["concept_mappings"] if m["concept"]=="People"]
    assert len(mapping["link_mappings"][0]["children"])==3


def test_ob_nullable_row_count_and_bounded_numeric_metrics(tmp_path):
    import pyarrow.parquet as parquet
    lake = tmp_path/"lake"
    lake.mkdir()
    table = pa.table(dict(note=[None,"ok",None],item_id=[1,2,3],mass_kg=[2.,None,6.],
                          age=[2,4,5],volume=[3,4,6],distance_km=[8,9,10]))
    parquet.write_table(table,lake/"readings.parquet")
    reg = SourceRegistry(lake).scan()
    result = build(reg)
    compiler = compile_ob(result,OfficialOB(reg))
    result.release(tmp_path/"store",compiler)
    metrics = compiler.validation["metrics"]
    assert metrics=={"avg_readings_mass_kg":4,"avg_readings_age":pytest.approx(11/3),
                     "sum_readings_volume":13,"sum_readings_distance_km":27}


def test_ob_observed_domain_boundaries_and_numeric_suffixes(tmp_path):
    from witnessgraph.induction.tasks import _properties
    rows = [f"{i%2},{i if i else 'N/A'},word{i%2},can't{i%2},{i%5}" for i in range(20)]
    (tmp_path/"items.csv").write_text("ref,delay_ms,topic_kg,quoted,category\n"+"\n".join(rows)+"\n")
    result = build(SourceRegistry(tmp_path).scan())
    rel, = result.pool.relations
    meta = _properties(rel,rel.fields.values(),{})
    fields = {c:meta[f.id] for c,f in rel.fields.items()}
    assert fields["delay_ms"]["unit"]=="ms" and fields["delay_ms"]["na_values"]==["N/A"]
    assert "unit" not in fields["topic_kg"] and fields["topic_kg"]["enum"]==["word0","word1"]
    assert all("enum" not in fields[c] for c in ("ref","quoted","category"))
    assert "delay_ms" in rel.members[0].tags["numeric_measures"]


def test_guarded_burr_literals_and_cited_structural_choices(tmp_path):
    from witnessgraph.evidence.ddl import parse_ddl
    lake = tmp_path/"lake"
    lake.mkdir()
    rows = [dict(id=i,role=["Author","Reviewer"][i%2],status=["Ready","On Hold"][i%2],
                 has_access=bool(i%2)) for i in range(6)]
    (lake/"members.json").write_text(json.dumps(rows))
    schema = parse_ddl("CREATE TABLE members(id int primary key, role ENUM('Author','Reviewer'), "
                       "status text, has_access boolean);")
    schema.bind({"members":list(rows[0])})
    def choose(req):
        if req["task"]=="ConditionalRoleJudgment":
            kind = "SUBTYPE" if req["symbols"][1][3]=="role" else "GUARD"
            return PICK|dict(pick=next(r[0] for r in req["options"] if r[1]==kind))
        return PICK
    result = build(SourceRegistry(lake).scan(),mode="wg_27b_auto",llm_client=choose,schema=schema)
    before = [s for s in result.epochs[0].graph.objects if isinstance(s,DecisionSlot) and s.kind=="guard"]
    assert any(s.selected=="TRUE" and s.backbone==Backbone.UNDERDETERMINED for s in before)
    assert result.epoch_telemetry[1]["resolved_slots"]==0
    assert result.solver.backbone["r0:guard:has_access"]==Backbone.UNDERDETERMINED
    assert result.solver.assignment["r0:guard:has_access"]=="GUARDED_CONSTANT"
    compiler = compile_burr(result,burr_reader)
    l0 = compiler.project(result.epochs[0].graph).documents
    assert any(p["column"]=="members.has_access" for p in l0["data_properties"])
    assert not l0["object_properties"]
    snap = result.release(tmp_path/"run",compiler)
    model = compiler.last_readback
    assert {p["column"] for p in model["data_properties"]}=={"members.status"}
    assert next(c for c in model["classes"] if c["name"]=="members_map")["id"]=="/@@members.id@@"
    predicates = {c for entry in model["classes"]+model["object_properties"] for c in entry.get("condition",())}
    assert predicates=={"members.role = 'Author'","members.role = 'Reviewer'","members.has_access = 'true'"}
    ttl = (tmp_path/"run"/"snapshots"/snap.id/"burr"/"projection.ttl").read_text()
    assert compiler.validation["passed"] and all(c in ttl for c in predicates)


def test_catalog_qualified_terms_and_bounded_related_constraints(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    (lake/"facts.json").write_text('[{"codes":1,"band":0},{"codes":2,"band":1}]')
    (lake/"filters.json").write_text('[{"codes":[1]},{"codes":[]},{"codes":null}]')
    (lake/"guide.md").write_text("* **codes**: one of [1, 2].\n\n- **Total** = sum of codes.\n\n"
                                 "Example: codes.\n\n* **band**: computed from codes for the total.\n")
    def choose(req):
        if req["task"]!=DOC:
            return PICK
        src,col = (next(s[0] for s in req["symbols"] if s[3]==k) for k in ("facts","facts.codes"))
        ops = [("SCAN",src),("COL","n0",col)]
        if "Total" in req["evidence"][0][2]:
            ops.append(("SUM","n1"))
        return ast(*ops)
    result = build(SourceRegistry(lake).scan(),mode="wg_27b_auto",llm_client=choose)
    compiler = compile_dab(result,catalog)
    result.release(tmp_path/"run",compiler)
    doc,v = compiler.last_readback,compiler.validation
    assert v["complete"]==v["roots"] and v["truncation"]==0 and v["p50"]<=8000 and v["p95"]<=16000
    layer = WitnessGraphLayer(doc)
    terms = {r["name"]:r["id"] for r in layer.browse("codes","term")["items"]}
    assert set(terms)=={"facts.json.codes","filters.json.codes"}
    assert [r["name"] for r in layer.browse("total")["items"]]==[
        "Total = sum of codes.","band: computed from codes for the total."]
    assert any(n.get("kind")=="document_contract" for n in layer.resolve(["facts.json.band"])["nodes"])
    assert not any(r["name"].startswith(("*","-")) for r in doc["catalog"])
    for name,key in terms.items():
        payload = layer.resolve([key])
        assert payload["complete"] and not payload["missing"] and size(payload)<=8000
        assert any(n.get("kind")=="collection_rule" for n in payload["nodes"])
        assert any(n.get("empty_collection_policy")=="EMPTY_SET" for n in payload["nodes"])
    fact = layer.resolve(["facts.json.codes"])
    assert any(n.get("kind")=="domain_review" for n in fact["nodes"])
    assert any(n.get("kind")=="document_contract" for n in fact["nodes"])
    assert any(r.get("priority")==0 and r["name"].startswith("Example") for r in doc["catalog"])


def test_bounded_expansion_skips_missing_and_oversized_roots():
    doc = dict(catalog=[dict(id="f",name="source.x",kind="term",related=["bad","large","small"]),
                        *(dict(id=k,name=k,kind="constraint") for k in ("bad","large","small"))],
               nodes=[dict(id="f",op="LIT",args=[1]),dict(id="large",op="LIT",args=["a"*8000]),
                      dict(id="bad",op="REF",args=["missing"]),dict(id="small",op="REF",args=["f"])])
    payload = WitnessGraphLayer(doc).resolve(["f"])
    assert payload["roots"]==["f","small"] and payload["complete"] and size(payload)<=8000


def test_wide_attribute_batches_fit_the_frozen_protocol(tmp_path):
    from witnessgraph.induction.tasks import context, presentation
    names = [f"current_{i}_amount_invoiced_foreign_currency_usd" for i in range(49)]
    (tmp_path/"wide.csv").write_text(",".join(names)+"\n"+(",".join(["10"]*49)+"\n")*3)
    result = build(SourceRegistry(tmp_path).scan())
    objects = {o.id:o for o in result.graph.objects}
    reg = LocalSymbolRegistry("AttrSemanticsExtraction",objects)
    assert len(context(reg,result.pool.relations[0],names))==31
    requests = [t.registry.request() for t in presentation(result.pool,objects) if t.key.startswith("properties:")]
    assert [len(r["symbols"])-1 for r in requests]==[24,24,1]
    assert all(fits(r["task"],render(r)) for r in requests)
    assert [s[3] for r in requests for s in r["symbols"][1:]]==names


def test_windows_sync_skips_directories_and_opens_writable_files(tmp_path,monkeypatch):
    from unittest.mock import Mock
    from witnessgraph.runtime import snapshot
    windows = Mock(name="windows",O_RDWR=2)
    windows.name = "nt"
    monkeypatch.setattr(snapshot,"os",windows)
    snapshot._sync(tmp_path)
    windows.open.assert_not_called()
    snapshot._sync(tmp_path/"file")
    windows.open.assert_called_once_with(tmp_path/"file",windows.O_RDWR)
    windows.fsync.assert_called_once_with(windows.open.return_value)
    windows.close.assert_called_once_with(windows.open.return_value)


def test_burr_reader_exit_has_a_bounded_fallback(monkeypatch):
    from subprocess import TimeoutExpired
    from unittest.mock import Mock
    from wg_experiments.validation import burr_reader as reader
    worker,cwd = Mock(),Mock()
    worker.wait.side_effect = [TimeoutExpired("reader",3),0]
    monkeypatch.setattr(reader,"_worker",worker)
    monkeypatch.setattr(reader,"_cwd",cwd)
    reader._close()
    worker.terminate.assert_called_once()
    worker.stdout.close.assert_called_once()
    cwd.cleanup.assert_called_once()
    assert reader._worker is reader._cwd is None


def test_genuine_contradiction_learns_cut(tmp_path):
    reg = _lake(tmp_path/"lake")
    (reg.root/"entries.csv").write_text("id,cost,kind\n1,3,a\n2,-1,b\n3,2,b\n")
    result = build(SourceRegistry(reg.root).scan(),mode="wg_27b_auto",llm_client=_choose)
    assert result.solver.rejected and result.solver.cuts
    assert any("rejected" in msg for key,msg in result.epoch_telemetry[1]["errors"] if "properties" in key)
    ob = compile_ob(result,OfficialOB(result.registry))
    result.release(tmp_path/"release",ob)
    assert ob.validation["requires"]==1
    assert [c["requires"] for c in ob.last_readback["ontology"]["ontology"] if c.get("requires")]==[
        ["value IN ('a','b')"]]
@pytest.mark.parametrize("shared",[True,False])
def test_auto_only_closes_verified_shared_boundaries(tmp_path,shared):
    data = tmp_path/"interval"
    data.mkdir()
    (data/"terms.md").write_text("# Semantics\n\nValid: x between lower and upper.\n")
    (data/"ranges.csv").write_text("x,lower,upper\n1.0,0.0,1.0\n1.5,"+("1.0" if shared else "1.2")+",2.0\n")
    def interval(req):
        if req["task"]!=DOC:
            return PICK
        fields = {s[3].split(".")[-1]:s[0] for s in req["symbols"] if s[1]=="FIELD"}
        return ast(("SCAN","s0"),*(("COL","n0",fields[k]) for k in ("x","lower","upper")),
                   ("RANGE_CONTAINS","n1","n2","n3"))
    r = build(SourceRegistry(data).scan(),mode="wg_27b_auto",llm_client=interval)
    assert r.epoch_telemetry[1]["sensitivity"][0]["Sens_match"]==.5
    assert r.epoch_telemetry[2]["tasks"].get("L2ConflictArbitration")==1
    c = compile_dab(r,catalog)
    r.release(tmp_path/"out",c)
    root = next(n for n in c.last_readback["nodes"] if n.get("kind")=="document_contract")
    p = WitnessGraphLayer(c.last_readback).resolve([root["id"]])
    pred = next(n for n in p["nodes"] if n["op"]=="RANGE_CONTAINS")
    assert pred["interval_boundary"]==("CO" if shared else "UNRESOLVED")
    assert p["executable"]==shared
    assert any(a["assumption_tag"]=="INTERVAL_CO_V1" for a in p["assumptions"])==shared


def test_null_declaration_never_implies_empty_wildcard(tmp_path):
    path = tmp_path/"inputs"
    path.mkdir()
    (path/"guide.md").write_text("# Terms\n\nCodes: A list of valid codes.\n\n"
                                 "If any field is null it applies to all possible values of the field.\n")
    (path/"rules.json").write_text('[{"codes":["a"]},{"codes":[]},{"codes":null}]')
    def choose(r):
        return dict(abstain="AMBIGUOUS") if r["task"]==DOC else PICK
    r = build(SourceRegistry(path).scan(),mode="wg_27b_auto",llm_client=choose)
    c = compile_dab(r,catalog)
    r.release(tmp_path/"out",c)
    pred = next(n for n in c.last_readback["nodes"] if n["op"]=="MEMBER_OF")
    assert pred["null_policy"]=="WILDCARD" and pred["empty_collection_policy"]=="EMPTY_SET"
    assert any(s["kind"]=="null_policy" and not s["assumption_tag"] and s["state"]=="DECLARED"
               for s in c.last_readback["assumptions"])


@pytest.mark.parametrize("ties",[True,False])
def test_argument_extreme_requires_unambiguous_order(tmp_path,ties):
    path = tmp_path/"inputs"
    path.mkdir()
    (path/"guide.txt").write_text("Winner = x at the smallest y value.\n")
    (path/"events.csv").write_text("x,y\n1,2\n3,"+("2" if ties else "4")+"\n")
    def extreme(req):
        if req["task"]!=DOC:
            return PICK
        x,y = (next(s[0] for s in req["symbols"] if s[3].endswith("."+n)) for n in ("x","y"))
        return ast(("SCAN","s0"),("COL","n0",x),("COL","n0",y),("ARG_MIN","n1","n2"))
    r = build(SourceRegistry(path).scan(),mode="wg_27b_strict",llm_client=extreme)
    assert r.epoch_telemetry[1]["accepted_documents"]==int(not ties)
    if ties:
        assert any("tie policy" in reason for _,reason in r.epoch_telemetry[1]["errors"])
@pytest.mark.parametrize("op,expected",[("COUNT_ROWS",[2]),("GROUP_BY",[4,5]),("WINDOW",[4,5])])
def test_filter_preserved_inside_scope(tmp_path,op,expected):
    from witnessgraph.induction.documents import Documents
    from witnessgraph.induction.replay import replay
    r = build(_doc_lake(tmp_path,"Result = sum of x per period where y is greater than 1."))
    objects = {o.id:o for o in r.graph.objects}
    docs = Documents(r,objects)
    reg = next(docs.tasks()).registry
    s = reg.request()["symbols"]
    x,y = (next(k for k,_,_,n,_ in s if n=="samples."+name) for name in ("x","y"))
    out,lit,order = (next(k for k,t,_,_,_ in s if t==kind) for kind in ("OUT","LIT","ORDER"))
    ops = [("SCAN","s0"),("COL","n0",y),("LIT",lit),("GT","n1","n2"),("FILTER","n0","n3")]
    if op=="COUNT_ROWS":
        ops += [(op,"n4")]
    else:
        ops += [("COL","n4",x),("SUM","n5"),(op,"n4",["n1"],*([order] if op=="WINDOW" else []),[[out,"n6"]])]
    program = lower_doc(reg,ast(*ops),logical=docs.logical)
    obs = replay(program,{rel.context.root:rel for rel in r.pool.relations},objects)
    assert obs.status=="OBSERVED" and sorted(obs.values.to_pylist())==expected


@pytest.mark.parametrize("additive,unit",[(True,True),(True,False),(False,True)])
def test_join_reduction_requires_normative_semantics_and_compatible_unit(tmp_path,additive,unit):
    root = tmp_path/"inputs"
    root.mkdir()
    (root/"items.csv").write_text("item_code\n1\n2\n")
    (root/"pieces.csv").write_text("link_code,amount\n1,10\n1,20\n2,30\n")
    text = "amount: "+("measured in kg. " if unit else "")+("Sum of" if additive else "Single value of")
    (root/"guide.md").write_text(text+" amount grouped by item_code where item_code equals link_code.\n")
    def choose(req):
        if req["task"]!=DOC:
            return PICK
        ids = {s[3].split(" (")[0]:s[0] for s in req["symbols"]}
        out = next(s[0] for s in req["symbols"] if s[1]=="OUT")
        return ast(("SCAN",ids["items"]),("SCAN",ids["pieces"]),("COL","n0",ids["items.item_code"]),
                   ("COL","n1",ids["pieces.link_code"]),("EQ","n2","n3"),("JOIN","INNER","n0","n1","n4"),
                   ("COL","n5",ids["pieces.amount"]),("SUM","n6"),("GROUP_BY","n5",["n2"],[[out,"n7"]]),
                   key=["n2"],grain=["n2"])
    r = build(SourceRegistry(root).scan(),mode="wg_27b_auto",llm_client=choose)
    assert r.epoch_telemetry[1]["replays"]=={"OBSERVED":1},r.epoch_telemetry[1]["errors"]
    c = compile_dab(r,catalog)
    r.release(tmp_path/"release",c)
    doc = c.last_readback
    root = next(n for n in doc["nodes"] if n.get("kind")=="document_contract")
    payload = WitnessGraphLayer(doc).resolve([root["id"]])
    assert payload["complete"]
    assert next(n for n in payload["nodes"] if n["op"]=="JOIN")["multi_match_reducer"]=="KEEP_BAG"
    reduced = next(n for n in payload["nodes"] if n["op"]=="GROUP_BY")
    if additive and unit:
        assert payload["executable"]
        assert reduced["multi_match_reducer"]==next(n["id"] for n in payload["nodes"] if n["op"]=="SUM")
        assert any(a["assumption_tag"]=="ADDITIVE_SUM_ALL_V1" for a in payload["assumptions"])
        from witnessgraph.compiler.dab import native_contract
        strict = native_contract(r.epochs[1].graph)
        expr = next(n for n in strict["nodes"] if n["op"]=="GROUP_BY" and "multi_match_reducer" in n)
        param = next(p for p in strict["params"] if p.get("slot")==expr["policies"]["multi_match_reducer"])
        assert any(n["op"]=="SUM" and n["id"] in param["domain"] for n in strict["nodes"])
    else:
        assert not payload["executable"] and reduced["multi_match_reducer"]=="UNRESOLVED"
        assert any(a["assumption_tag"]=="REDUCER_REQUIRED_V1" for a in payload["unresolved"])


def test_identity_inherits_unit_only_in_additive_context(bound):
    reg = bound[0]
    zero = reg.literal(0,"DECIMAL","e0","MATHEMATICAL_IDENTITY")
    expr = ast(("SCAN","s0"),("COL","n0","s1"),("COL","n0","s2"),("GT","n1","n2"),
               ("LIT",zero),("CASE","n3","n1","n4"),("SUM","n5"))
    assert lower_doc(reg,expr).result.unit=="kg"
def test_separate_normative_rules_and_examples_without_rewriting(tmp_path):
    from witnessgraph.induction.policies import wildcard
    text = "# Rules\r\n\r\nIf a field is null it applies to all possible values.\r\nE.g. empty matches all.\r\n"
    (tmp_path/"terms.md").write_bytes(text.encode())
    src = SourceRegistry(tmp_path).scan().sources["terms.md"]
    first,second = slice_clauses(src,text)
    assert first.line_start==first.line_end==3 and second.line_start==second.line_end==4
    assert second.classification=="EXAMPLE" and first.classification!="EXAMPLE"
    for c in (first,second):
        assert text[c.char_start:c.char_end]==c.text
    evidence = [c.evidence(src,"scope") for c in (first,second)]
    assert wildcard(evidence,"null_policy")
    assert not wildcard(evidence,"empty_collection_policy")
    assert not wildcard([replace(evidence[0],claim="NULL is never a wildcard")],"null_policy")


def test_resume_requires_real_ancestor_chain_and_recorded_gates(tmp_path):
    from wg_experiments.runners.phase3 import _verify
    result = build(_lake(tmp_path/"data"),mode="wg_27b_auto",llm_client=_choose)
    path = tmp_path/"store"
    c = compile_dab(result,catalog)
    snap = result.release(path,c)
    info = dict(arm=result.mode,target="dab",snapshot_id=snap.id,native_hash=snap.native_hash,
                validation=c.validation,manifest=result.registry.manifest_hash,snapshots=[s.id for s in result.snapshots])
    assert (_verify(path,info)/"contract.json").is_file()
    with pytest.raises(ValueError,match="cached validation"):
        _verify(path,info|dict(validation=c.validation|dict(roots=-1)))
    old = list(info["snapshots"])
    with pytest.raises(ValueError,match="chain"):
        _verify(path,info|dict(snapshots=[old[1],old[0],old[2]]))
    assert snap.id==SnapshotStore(path).load()["snapshot"]["id"]
@pytest.mark.parametrize("last", [("DIV","n2","n1"),("MUL","n1","n2"),("RATIO","n1","n2")])
def test_explicit_equations_outrank_typed_guesses(tmp_path,last):
    def propose(req):
        if req["task"]!=DOC:
            return PICK
        x,y = (next(r[0] for r in req["symbols"] if r[3]=="samples."+n) for n in ("x","y"))
        return ast(("SCAN","s0"),("COL","n0",x),("COL","n0",y),last)
    result = build(_doc_lake(tmp_path,"Factor = x / y."),mode="wg_27b_auto",llm_client=propose)
    info = result.epoch_telemetry[1]
    assert info["accepted_documents"]==int(last[0]=="RATIO")
    if not info["accepted_documents"]:
        assert any("explicit equation" in e for _,e in info["errors"])
    assert result.solver.status==Status.OPTIMAL_VERIFIED
