"""No VC data or model service. Only synthetic fixtures and local WG gates."""
import json
import socket
from uuid import uuid4

import pytest

from wg_experiments.vc_eval import build as runner
from wg_experiments.vc_eval.common import ARMS, build_revision, units, verify


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("unexpected socket")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setenv("WG_NEURAL", "0")
    monkeypatch.setenv("WG_DECISION", "0")


def test_inventory(tmp_path):
    for name in ("0001.csv", "0108.csv", "metadata.txt"):
        (tmp_path / name).touch()
    assert units(tmp_path, expected=2) == ["0001", "0108"]
    with pytest.raises(ValueError):
        units(tmp_path)
    with pytest.raises(ValueError):
        units(tmp_path, ["../0001"], expected=2)
    (tmp_path / "0002.csv").symlink_to(tmp_path / "0108.csv")
    with pytest.raises(ValueError):
        units(tmp_path, expected=3)


@pytest.mark.parametrize("arm", ARMS)
def test_offline_release_and_corruption(tmp_path, arm):
    from witnessgraph.induction.client import reset_neural_stats
    reset_neural_stats()
    (tmp_path / "0001.csv").write_text("item_id,color,qty\n1,red,3\n2,green,4\n3,blue,1\n")
    (tmp_path / "0002.csv").write_text("other\n2\n")
    reg = runner.registry_for(tmp_path, "0001")
    assert list(reg.sources) == ["0001.csv"]
    source = reg.sources["0001.csv"]
    assert source.completeness == "SAMPLE"
    revision = build_revision()
    info = dict(arm=arm, unit="0001", sha256=source.sha256, revision=revision,
                options=runner.options(arm, "auto"), attempt=uuid4().hex, manifest=reg.manifest_hash)

    def abstain(req):
        return {"abstain": "UNSUPPORTED"}

    runner.produce(reg, info, tmp_path / "runs" / info["attempt"], abstain)
    assert len(info["snapshots"]) == (1 if arm == ARMS[0] else 3)
    patch = verify(tmp_path, info, arm, "0001", source.sha256, revision)
    graph = json.loads(patch.read_bytes())
    assert graph["roots"]
    with pytest.raises(ValueError):
        verify(tmp_path, info, arm, "0001", "new", revision)
    with pytest.raises(ValueError, match="degraded"):
        verify(tmp_path, {**info, "degraded": True}, arm, "0001", source.sha256, revision)
    patch.write_text("{}")
    with pytest.raises(ValueError):
        verify(tmp_path, info, arm, "0001", source.sha256, revision)


def test_reference_format_and_conservative_binding(tmp_path):
    from wg_experiments.vc_eval.reference import load_reference
    for folder in ("rawdata_csv_samples", "semantic_models", "mappings", "csv_json_mappings", "ignored_attributes"):
        (tmp_path / folder).mkdir()
    (tmp_path / "rawdata_csv_samples/0001.csv").write_text("\ufeffA;B;C;D;E;F;G;H;H\n")
    (tmp_path / "semantic_models/0001.ttl").write_text("""
@prefix plasma: <urn:p:> .
@prefix vcslam: <urn:v:> .
vcslam:X(1) a plasma:Thing ; vcslam:originalLabel "x" .
vcslam:Y a plasma:Thing ; vcslam:originalLabel "y" .
vcslam:Z a plasma:Thing ; vcslam:originalLabel "z" .
vcslam:M a plasma:Group ; plasma:r vcslam:X(1) ; plasma:r vcslam:Y ; plasma:s vcslam:Y .
vcslam:N a plasma:Group ; plasma:r vcslam:Unknown .
""")
    m = [dict(concept="urn:v:X(1)", originalLabel="x"),
         dict(concept="urn:v:Y", originalLabel="y", path=["nested"]),
         dict(concept="urn:v:Z", originalLabel="z", path=["src"]),
         dict(concept="urn:v:Z", originalLabel="z", path=["dst"]),
         dict(concept="urn:v:Y", originalLabel="wrong")]
    (tmp_path / "mappings/0001_mapped_attributes.json").write_text(json.dumps(m + [m[0]]))
    (tmp_path / "csv_json_mappings/0001.json").write_text(json.dumps(
        dict(A="x", B="y", C="z", D=None, E="ignore", F="wrong", G="missing", H="duplicate")))
    (tmp_path / "ignored_attributes/0001_unmapped_attributes.json").write_text('["ignore"]')
    gold = load_reference(tmp_path, "0001")
    assert gold["anchors"] == {"urn:v:X(1)": {"A"}, "urn:v:Y": {"B"}}
    assert gold["implicit"] == {"urn:v:M", "urn:v:N"}
    c = gold["counts"]
    assert c["excluded_ambiguous_role_or_path"] == c["excluded_ignored"] == c["excluded_ttl_disagreement"] == 1
    assert c["excluded_blank_or_duplicate_header"] == 2
    assert c["typed_pairs"] == 2 and c["untyped_pairs"] == 1 and c["reference_relations"] == 4
    assert c["escaped_parentheses"] == 4 and c["distinct_mappings"] == 5


def test_alias_collision_and_absent_nested_field():
    from wg_experiments.vc_eval.reference import bind
    a, c = bind(["one", "two", "parent"], {"one": "child", "two": "child", "parent": "obj"},
                [dict(concept="c", originalLabel="child", path=["obj"])], set(), {"c": {"child"}}, {"c"})
    assert not a and c["excluded_alias_collision"] == 2 and c["excluded_no_mapping"] == 1


def test_ties_direction_implicit_and_empty_denominators():
    from wg_experiments.vc_eval.metrics import align, compare, Prediction, prf, summarize
    assert align({"p": {"a", "b"}}, {"s": {"a"}, "t": {"b"}}) == {}
    assert align({"p": {"a"}, "q": {"a"}}, {"s": {"a"}}) == {}
    assert align({"p": {"a", "b", "c"}}, {"s": {"a"}}) == {}
    assert prf(0, 0, 0)["f1"] is None and prf(0, 0, 1)["f1"] == 0
    gold = dict(headers=set("abcd"), anchors={"s": {"a", "b"}, "t": {"c"}, "z": {"d"}},
                edges={("s", "t"), ("s", "i"), ("i", "t"), ("j", "t"), ("s", "u")},
                implicit={"i", "j"}, counts={})
    pred = Prediction(set("abc"), {"p": {"a", "b"}, "q": {"c"}}, {"p": {"a", "b"}},
                      {("q", "p")}, {})
    rev = compare(pred, gold)
    assert rev["metrics"]["directed"]["f1"] == 0
    assert rev["metrics"]["same_uri"]["f1"] == 1
    assert rev["metrics"]["implicit_projection_overlap"]["tp"] == 1
    assert rev["counts"]["fields_multiple_neighbours"] == 1
    assert rev["counts"]["gold_edges_both_visible"] == 1
    pred.edges = {("p", "q"), ("p", "?")}
    fwd = compare(pred, gold)
    assert fwd["metrics"]["directed"]["precision"] == 0.5
    assert fwd["metrics"]["directed_aligned_only"]["f1"] == 1
    assert summarize([rev, fwd])["metrics"]["directed"]["micro"]["f1"] == 0.4


def test_native_roles_are_not_directed_edges():
    from wg_experiments.vc_eval.metrics import project
    graph = dict(objects=[
        dict(id="Expr:S", op="SCAN", args=["src"]),
        dict(id="FieldRef:a", owner="src", name="name1", raw="A"),
        dict(id="FieldRef:b", owner="src", name="name2", raw="B"),
        dict(id="FieldRef:c", owner="src", name="name3", raw="C"),
        dict(id="FieldRef:x", owner="View:e", name="logical", raw="X"),
        dict(id="View:p", kind="physical", q="Expr:S"),
        dict(id="View:e", kind="entity", q="Expr:S"),
        dict(id="View:r", kind="SAME_ROW_RELATION", q="Expr:S"),
        dict(id="Expr:P", op="PROJECT", args=["Expr:S", "plan"]),
        dict(id="plan", value_json='["name1","name2"]'),
        dict(id="slot", exposure="CONDITIONAL"),
        dict(id="View:b", kind="ENTITY_PROJECTION", q="Expr:P", slots=[["entity_bundle", "slot"]]),
        dict(id="View:j", kind="relationship", q="Expr:S", slots=[["join_key", "slot"]],
             roles=[["src", "View:p"], ["dst", "View:b"]])],
        roots=["View:p", "View:e", "View:b", "View:r", "View:j"])
    p = project(graph)
    assert p.fields == set("ABC")
    assert p.groups == {"View:b": set("AB"), "View:e": {"C"}}
    assert p.edges == {("View:e", "View:b")}
    assert p.diagnostics["undirected_or_nonentity_roles"] == 1
    graph["objects"][-3]["exposure"] = "CANDIDATE"
    p = project(graph)
    assert not p.edges and not p.projections


def test_worker_resume_and_retry(tmp_path, monkeypatch):
    # Exercise the real worker on a synthetic L0 job only, replacing filesystem
    # boundaries for the fixture and leaving pytest's own process unsandboxed.
    source = tmp_path / "csv"
    source.mkdir()
    (source / "0001.csv").write_text("id,category\n1,a\n2,b\n")
    monkeypatch.setattr(runner, "CSV", source)
    monkeypatch.setattr(runner, "OUT", tmp_path)
    monkeypatch.setattr(runner, "units", lambda f: units(f, expected=1))
    monkeypatch.setattr(runner, "configure", lambda ports: None)
    job = (ARMS[0], "0001", "auto")
    runner.worker(job)
    base = tmp_path / ARMS[0] / "0001"
    first = json.loads((base / "build.json").read_bytes())
    runner.worker(job)
    assert json.loads((base / "status.json").read_bytes()) == dict(status="resumed", attempt=first["attempt"])
    (source / "0001.csv").write_text("id,category\n1,a\n2,z\n")
    with monkeypatch.context() as mp:
        def fail(*args):
            raise RuntimeError("synthetic failure")
        mp.setattr(runner, "produce", fail)
        with pytest.raises(RuntimeError):
            runner.worker(job)
    assert json.loads((base / "status.json").read_bytes())["status"] == "failed"
    assert len(list((base / "failures").glob("*.json"))) == 1
    runner.worker(job)
    assert json.loads((base / "build.json").read_bytes())["attempt"] != first["attempt"]


def test_offline_score_cli_only_pairs_valid_units(tmp_path, monkeypatch):
    from wg_experiments.vc_eval import score
    source = tmp_path / "rawdata_csv_samples"
    for folder in ("rawdata_csv_samples", "semantic_models", "mappings", "csv_json_mappings", "ignored_attributes"):
        (tmp_path / folder).mkdir()
    (source / "0099.csv").write_text("id,category\n1,a\n2,b\n")
    (tmp_path / "semantic_models/0099.ttl").write_text("""
@prefix plasma: <urn:p:> .
@prefix vcslam: <urn:v:> .
vcslam:A a plasma:ID ; vcslam:originalLabel "id" .
vcslam:B a plasma:Type ; vcslam:originalLabel "category" .
vcslam:M a plasma:Group ; plasma:r vcslam:A ; plasma:s vcslam:B .
""")
    (tmp_path / "mappings/0099_mapped_attributes.json").write_text(json.dumps([
        dict(concept="urn:v:A", originalLabel="id"), dict(concept="urn:v:B", originalLabel="category")]))
    (tmp_path / "csv_json_mappings/0099.json").write_text('{"id":"id","category":"category"}')
    (tmp_path / "ignored_attributes/0099_unmapped_attributes.json").write_text('[]')
    for module in (runner, score):
        monkeypatch.setattr(module, "CSV", source)
        monkeypatch.setattr(module, "OUT", tmp_path)
        monkeypatch.setattr(module, "units", lambda f, subset=None: units(f, subset, expected=1))
        monkeypatch.setattr(module, "configure", lambda ports=(): None)
    monkeypatch.setattr(score, "DATA", tmp_path)
    monkeypatch.setattr("sys.argv", ["score"])
    runner.worker((ARMS[0], "0099", "auto"))
    assert score.main() == 1
    summary = json.loads((tmp_path / "score/summary.json").read_bytes())
    assert summary["paired_units"] == []
    assert ARMS[1] + "/0099" in summary["failures"]
    monkeypatch.setattr("sys.argv", ["score", "--arms", ARMS[0]])
    assert score.main() == 0
    report = json.loads((tmp_path / "subset_score/summary.json").read_bytes())
    data = report["arms"][ARMS[0]]["paired"]
    assert data["coverage"]["physical_exact/csv_columns"] == 1
    assert data["metrics"]["same_uri"]["micro"]["recall"] is None
    assert data["metrics"]["same_implicit_neighbour"]["micro"]["tp"] == 1
    assert data["metrics"]["same_implicit_neighbour_projection_only"]["micro"]["tp"] == 0
    assert "NA" in (tmp_path / "subset_score/report.md").read_text()
