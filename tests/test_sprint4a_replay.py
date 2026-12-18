"""Differential tests over synthetic data for document replay and compressed sums."""
from decimal import Decimal

import duckdb
import pyarrow as pa
import pytest

from witnessgraph.build import build
from witnessgraph.induction.documents import Documents
from witnessgraph.induction.lowering import lower_doc
from witnessgraph.induction.replay import replay
from witnessgraph.registry import SourceRegistry
from witnessgraph.sql import bindings
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.replay import Replay
from witnessgraph.verify.signatures import SignatureSpec, group_facts


@pytest.mark.parametrize("force_rows", [True, False])
@pytest.mark.parametrize("amounts,coefficients", [
    ([10, None], [(2, 3)]),
    ([None, None], [(2, 3)]),
    ([10, None, 10], [(2, 3), (2, 3)]),
    ([-10, None, 3], [(2, 3), (-4, 7), (0, -2)]),
    ([Decimal("-7.59"), None, Decimal("0.01")], [(Decimal("1.1"), 3), (Decimal("-2.5"), -5)]),
])
def test_linear_contributors(amounts, coefficients, force_rows):
    facts = pa.table({"k": [1]*len(amounts), "x": amounts})
    a,b = zip(*coefficients)
    rules = pa.table({"k": [1]*len(a), "a": a, "b": b})
    with duckdb.connect() as con, ColumnarIndex(facts, con=con) as index:
        groups = group_facts(index, SignatureSpec(("k",), measures=("x",)), force_rows=force_rows)
        with Replay(con, groups, rules) as engine:
            matches = engine.match("x.k=y.k")
            got = groups.linear_sum(con, matches, rules, "x", "a", "b")
        with bindings(con, facts=facts, rules=rules) as (f,r):
            expected = con.sql(f"SELECT sum(a*x+b) FROM {f} JOIN {r} USING(k)").fetchall()[0][0]
        assert got == expected


def program_for(tmp_path, data, text, ops, *, grain=(), key=(), publish=False):
    for path, content in data.items():
        (tmp_path/path).write_text(content)
    (tmp_path/"guide.md").write_text(text)
    result = build(SourceRegistry(tmp_path).scan())
    index = {o.id: o for o in result.graph.objects}
    docs = Documents(result, index)
    reg = next(docs.tasks()).registry
    ids = {name: k for k,kind,_,name,_ in reg.request()["symbols"] if kind != "OUT"}
    ids["output"] = next(k for k,kind,*_ in reg.request()["symbols"] if kind == "OUT")
    def symbol(x):
        return [symbol(a) for a in x] if isinstance(x,(tuple,list)) else ids.get(x, x)
    request = dict(nodes=[[symbol(row), ["e0"]] for row in ops], root=f"n{len(ops)-1}",
                   grain=list(grain), key=list(key), guard=None, policies=[])
    if publish:
        def propose(req):
            if req["task"]=="DocClauseToAST":
                assert req==reg.request()
                return request
            return dict(pick="o0",cite=["e0"],alt=[])
        return build(SourceRegistry(tmp_path).scan(),mode="wg_27b_auto",llm_client=propose)
    program = lower_doc(reg,request,logical=docs.logical)
    return program, {r.context.root:r for r in result.pool.relations}, index


@pytest.mark.parametrize("limit,reverse,expected", [
    (1, False, Decimal("0.666666666667")), (4, False, 0), (4, True, None), (1, True, Decimal("1.5"))
])
def test_ratio_owns_each_input(tmp_path, limit, reverse, expected):
    ops = [("SCAN","things"), ("COL","n0","things.x"), ("LIT",str(limit)),
           ("GT","n1","n2"), ("FILTER","n0","n3"), ("COUNT_ROWS","n4"), ("COUNT_ROWS","n0"),
           ("RATIO",*(("n6","n5") if reverse else ("n5","n6")))]
    prog,rels,index = program_for(tmp_path, {"things.csv":"x\n1\n2\n3\n"},
                                  f"Ratio of rows with x greater than {limit} to all rows.", ops)
    result = replay(prog,rels,index)
    assert result.status=="OBSERVED" and result.values.to_pylist()==[expected]
    if reverse and limit==4:
        policy = (prog.result.id,"zero_denominator_policy")
        assert replay(prog, rels, index, {policy:"ZERO"}).values.to_pylist()==[0]
        with pytest.raises(ValueError):
            replay(prog, rels, index, {policy:"ERROR"})


@pytest.mark.parametrize("op",["DIV","RATIO"])
def test_decimal_does_not_transit_double(tmp_path,op):
    example = program_for(tmp_path,{"things.csv":"x,y\n9007199254740993.00,1.00\n"},
                          "Ratio between x and y.", [("SCAN","things"),("COL","n0","things.x"),
                                                      ("COL","n0","things.y"),(op,"n1","n2")])
    result = replay(*example)
    assert result.status == "OBSERVED" and pa.types.is_decimal(result.values.type)
    assert result.values.to_pylist()==[Decimal("9007199254740993.00")]


@pytest.mark.parametrize("driver",["n0","n4"])
def test_sum_counts_own_predicates_at_shared_grain(tmp_path,driver):
    ops = [("SCAN","things"), ("COL","n0","things.x"), ("LIT","1"),
           ("GT","n1","n2"), ("FILTER","n0","n3"), ("COL","n4","things.x"), ("SUM","n5"),
           ("SUM","n1"), ("RATIO","n6","n7"), ("COL","n0","things.kind"),
           ("GROUP_BY",driver,["n9"],[["output","n8"]])]
    example = program_for(tmp_path,{"things.csv":"kind,x\na,1\na,3\nb,2\nb,2\n"},
                          "Ratio of sum of x above 1 to sum of x by kind.",ops,grain=["n9"])
    obs = replay(*example)
    assert obs.status=="OBSERVED" and obs.values.to_pylist()==[Decimal("0.75"),1]


def test_distinct_aggregate_bags_and_unaligned_keys(tmp_path):
    data = {"things.csv":"kind,x\na,1\nb,2\n","bits.csv":"other,y\na,1\nb,2\nb,4\n"}
    ops = [("SCAN","things"),("SCAN","bits"),("COUNT_ROWS","n0"),("COUNT_ROWS","n1"),("RATIO","n2","n3")]
    ex = program_for(tmp_path,data,"Ratio of x rows to y rows grouped by kind and other.",ops)
    assert replay(*ex).values.to_pylist()==[Decimal("0.666666666667")]
    ops = ops[:-1]+[("COL","n0","things.kind"),("COL","n1","bits.other"),ops[-1]]
    ex = program_for(tmp_path,data,"Ratio of x rows to y rows grouped by kind and other.",ops,grain=["n4","n5"])
    assert replay(*ex).status=="UNOBSERVABLE"


@pytest.mark.parametrize("op,policy", [("EQ","null_policy"), ("MEMBER_OF","null_policy"),
                                        ("MEMBER_OF","empty_collection_policy")])
def test_error_policy_never_silently_becomes_false(tmp_path,op,policy):
    data = {"facts.json":'[{"code":1,"choice":1,"options":[1]},'
                         '{"code":2,"choice":null,"options":[]},{"code":1,"choice":2,"options":null}]'}
    target = "facts.choice" if op=="EQ" else "facts.options"
    ops = [("SCAN","facts"),("COL","n0","facts.code"),("COL","n0",target),(op,"n1","n2")]
    ex = program_for(tmp_path,data,"Result = code matches choice in options.",ops)
    assert replay(*ex).status=="OBSERVED"
    with pytest.raises(ValueError, match="verification failed"):
        replay(*ex,{(ex[0].result.id,policy):"ERROR"})


def two_hops(tmp_path,publish=False):
    data = {"rows.csv":"uid,group_key,x\n1,a,4\n2,a,2\n3,b,5\n",
            "links.csv":"ref,tag\n1,U\n1,U\n2,V\n3,V\n", "tags.csv":"code,weight\nU,2\nV,1\n"}
    ops = [("SCAN","rows"),("SCAN","links"),("SCAN","tags"),
           ("COL","n0","rows.uid"),("COL","n1","links.ref"),("EQ","n3","n4"),
           ("JOIN","INNER","n0","n1","n5"),("COL","n1","links.tag"),("COL","n2","tags.code"),
           ("EQ","n7","n8"),("JOIN","INNER","n6","n2","n9"),
           ("COL","n10","rows.x"),("COL","n10","tags.weight"),("MUL","n11","n12"),
           ("SUM","n13"),("SUM","n12"),("RATIO","n14","n15"),("COL","n0","rows.group_key"),
           ("GROUP_BY","n10",["n17"],[["output","n16"]])]
    return program_for(tmp_path,data,
                       "Ratio of sum of x times weight to sum of weight per group_key via uid ref and tag code.",
                       ops,grain=["n17"],publish=publish)


def test_two_hops_grouped_weighted_ratio_keeps_multiplicity(tmp_path):
    obs = replay(*two_hops(tmp_path))
    assert obs.status=="OBSERVED", obs.reason
    assert obs.values.to_pylist()==[Decimal("3.6"),5]


def test_verified_grouped_ratio_can_execute_on_release(tmp_path):
    from witnessgraph.build import compile_dab
    from witnessgraph.runtime.catalog import WitnessGraphLayer
    root = tmp_path/"lake"
    root.mkdir()
    result = two_hops(root,True)
    compiler = compile_dab(result,lambda layer:layer)
    result.release(tmp_path/"store",compiler)
    doc = compiler.last_readback
    node, = [n for n in doc["nodes"] if n.get("kind")=="document_contract"]
    p = WitnessGraphLayer(doc,"readable_indexed").resolve([node["id"]])
    assert node["rowwise_verified"] and p["executable"], (p["unresolved"],p["checks"])
    assert sum(n["op"]=="JOIN" for n in p["nodes"])==2
    assert "GROUP BY" in p["summary"]["expression"]


@pytest.mark.parametrize("method",["verify","verify_pairs"])
def test_composition_fails_if_independent_result_disagrees(tmp_path,monkeypatch,method):
    from witnessgraph.induction.rowwise import RowReplay
    example = two_hops(tmp_path)
    monkeypatch.setattr(RowReplay,method,lambda *a:False)
    with pytest.raises(ValueError,match="row-wise"):
        replay(*example)


def test_different_bases_align_only_on_shared_source_grain(tmp_path):
    data = {"things.csv":"category,uid\na,1\na,2\nb,3\n","more.csv":"ref\n1\n1\n2\n3\n"}
    ops = [("SCAN","things"),("SCAN","more"),("COL","n0","things.uid"),("COL","n1","more.ref"),
           ("EQ","n2","n3"),("JOIN","INNER","n0","n1","n4"),("COUNT_ROWS","n5"),("COUNT_ROWS","n0"),
           ("COL","n0","things.category"),("RATIO","n6","n7")]
    example = program_for(tmp_path,data,"Ratio of joined rows by category linking uid to ref.",ops,grain=["n8"])
    obs = replay(*example)
    assert obs.rowwise_verified and obs.values.to_pylist()==[Decimal("1.5"),1]
    data["more.csv"]="ref\n1\n1\n2\n"
    example = program_for(tmp_path,data,"Ratio of joined rows by category linking uid to ref.",ops,grain=["n8"])
    assert replay(*example).status=="UNOBSERVABLE"


def test_previously_compressed_unknown_reduction_restores_occurrences():
    facts = {"key":[0,0],"v":[10,None]}
    rules = pa.table({"key":[0,0],"a":[2,3],"b":[3,-1]})
    with duckdb.connect() as con, ColumnarIndex(facts,con=con) as index:
        groups = group_facts(index,SignatureSpec(("key",),measures=("v",),reductions=("MIXED_SCOPE",)))
        assert "__sum_v" not in groups.table.column_names
        with Replay(con,groups,rules) as engine:
            assert groups.linear_sum(con,engine.match("x.key=y.key"),rules,"v","a","b")==52
