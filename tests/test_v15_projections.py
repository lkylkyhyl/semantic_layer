"""Projection ownership and endpoint binding on invented, repeated row grains."""
from dataclasses import replace
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from witnessgraph.build import build, compile_burr, compile_ob
from witnessgraph.canonical import semantic_id
from witnessgraph.candidates.bundles import Bundle
from witnessgraph.candidates.joins import measure
from witnessgraph.compiler.base import Loss
from witnessgraph.compiler.ob_checks import _eob
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.induction.tasks import structural
from witnessgraph.ir import Backbone, Completeness as C, View
from witnessgraph.registry import SourceRegistry
from witnessgraph.verify.structural import fd, NON_NULL_SUPPORT
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.cases.helpers import model, views
from wg_experiments.validation.official import OfficialOB


def release(result,path):
    ob = compile_ob(result,OfficialOB(result.registry))
    burr = compile_burr(result,burr_reader)
    snap = result.release(path/"run",ob,burr)
    assert [gate for gate,_ in snap.gates]==[f"G{i}" for i in range(10)]
    assert ob.validation["passed"] and ob.validation["wg_duckdb_validation"]=="PASSED"
    assert burr.validation["passed"] and burr.validation["rdf_triples"]
    return ob,burr


def entities(doc):
    return {c["concept"]:c for c in doc["ontology"]["ontology"] if c["type"]=="EntityType"}


def references(doc,subject):
    mapping, = (m for m in doc["mapping"]["concept_mappings"] if m["concept"]==subject)
    result = {}
    for link in mapping.get("link_mappings",()):
        assert link["object_mapping"]==mapping["object_mappings"][0]
        for child in link["children"]:
            obj = child["object_mapping"]
            if "referent_mappings" in obj:
                result[obj["concept"]] = [(r["relationship"],r["expression"]) for r in obj["referent_mappings"]]
    return result


def orders(path,*,wide=False,level=C.COMPLETE,exceptions=False,inverse=False):
    rows = ["order_id,customer_id,customer_name,region_id,qty"+(",product_id,product_name" if wide else "")]
    for i in range(240):
        customer,product = i%12,i//12%5
        name = customer if inverse else customer//2
        if exceptions and i==0:
            name = 99
        rows.append(f"{i},{customer},client{name},{customer%3},{i//12%7}"+
                    (f",{product},part{product%3}" if wide else ""))
    sql = ("CREATE TABLE customers(id int primary key); CREATE TABLE regions(id int primary key);"
           "CREATE TABLE orders(order_id int primary key,customer_id int references customers(id),"
           "customer_name text,region_id int references regions(id),qty int"+
           (",product_id int,product_name text" if wide else "")+");")
    return model(path/"source",sql=sql,level=level,customers="id\n"+"\n".join(map(str,range(12))),
                 regions="id\n0\n1\n2",orders="\n".join(rows))


def test_orthogonal_projections_share_a_choice_and_keep_their_own_evidence(tmp_path):
    r = orders(tmp_path,wide=True)
    index = ProgramIndex(r.graph)
    projections = views(r,"ENTITY_PROJECTION")
    assert len(projections)==2
    assert len({dict(v.slots)["entity_bundle"] for v in projections})==1
    for v in projections:
        k, = v.k
        assert {json.loads(index.objects[e].claim)[0] for e in v.evidence}=={index.column(k).name}
    tasks = [t for t in structural(r.pool,r.solver,index.objects) if t.target.endswith(":bundle")]
    task, = tasks
    assert any("customer_id" in o[3] and "product_id" in o[3] and o[3].count("ENTITY_PROJECTION")==2
               for o in task.registry.request()["options"])

    ob,burr = release(r,tmp_path)
    doc = ob.last_readback
    subjects = entities(doc)
    projected = {tuple(c["identify_by"]):name for name,c in subjects.items() if name!="orders"}
    customer,product = projected[("by_customer_id",)],projected[("by_product_id",)]
    assert customer!=product
    assert {role["name"] for role in subjects["orders"]["relationships"]} >= {"customer_id","product_id","qty"}
    assert not {"customer_name","product_name","region_id"} & {
        role["name"] for role in subjects["orders"]["relationships"]}
    assert references(doc,"orders")=={
        customer:[("by_customer_id","orders.customer_id")],product:[("by_product_id","orders.product_id")],
        "customers":[("by_id","orders.customer_id")]}
    assert references(doc,customer)=={"regions":[("by_id","orders.region_id")]}
    assert sorted(ob.validation["matches"].values())==[240,240]
    ds, = (d for d in doc["semantic_model"]["datasets"] if d["name"]=="orders")
    assert ds["primary_key"]==["order_id"] and "unique_keys" not in ds

    doc = burr.last_readback
    maps = {c["id"]:c["name"] for c in doc["classes"]}
    customer,product = maps["/@@orders.customer_id@@"],maps["/@@orders.product_id@@"]
    assert {p["column"]:p["belongsToClassMap"] for p in doc["data_properties"]}=={
        "orders.customer_name":customer,"orders.product_name":product,
        "orders.product_id":"orders_map","orders.qty":"orders_map"}
    declared = {tuple(e["join"]):(e["belongsToClassMap"],e["refersToClassMap"])
                for e in doc["object_properties"] if "join" in e}
    assert declared=={("orders.customer_id = customers.id",):("orders_map","customers_map"),
                      ("orders.region_id = regions.id",):(customer,"regions_map")}
    assert {(e["belongsToClassMap"],e["refersToClassMap"]) for e in doc["object_properties"]
            if "join" not in e}=={("orders_map",customer),("orders_map",product)}


def test_repeated_projection_identity_is_independent_of_verified_metric_grain(tmp_path):
    rows = ["item_id,item_name,year,region,quantity"]
    rows.extend(f"K{i%12},item{i%12},{2000+i//12},R{i%4},{i%7+1}" for i in range(240))
    r = model(tmp_path/"lake",sql="CREATE TABLE logs(item_id TEXT,item_name TEXT,year INT,region TEXT,quantity INT);",
              logs="\n".join(rows))
    index = ProgramIndex(r.graph)
    base, = views(r,"entity")
    projection, = views(r,"ENTITY_PROJECTION")
    assert index.fact(base,"LOGICAL_ID") and projection.k==base.k
    ob,burr = release(r,tmp_path)
    doc = ob.last_readback
    ds, = doc["semantic_model"]["datasets"]
    metric, = doc["semantic_model"]["metrics"]
    grain = _eob(ds)["grain"]
    assert set(grain)=={"item_id","year"} and ob.validation["verified_grains"]=={"logs":grain}
    assert "primary_key" not in ds and "unique_keys" not in ds
    assert _eob(metric)==dict(inferred=True,input_dataset="logs",input_grain=grain)
    assert ob.validation["metrics"]=={metric["name"]:sum(i%7+1 for i in range(240))}
    subject, = entities(doc).values()
    assert subject["identify_by"]==["by_item_id"]
    owner, = burr.last_readback["classes"]
    assert owner["id"]=="/@@logs.item_id@@"


def test_target_uses_projected_identity_even_if_join_precedes_its_view(tmp_path,monkeypatch):
    # Select a measured many-match equality without asserting a physical FK or UCC.
    def joins(relations):
        tables = {r.name:r for r in relations}
        return [measure(tables["requests"],tables["lines"],(("requested","part_id"),),reference=False)]
    monkeypatch.setattr("witnessgraph.build.discover_joins",joins)
    r = model(tmp_path/"source",sql="CREATE TABLE lines(line_id int primary key,part_id int,shade text,qty int);"
              "CREATE TABLE requests(request_id int primary key,requested int);",
              lines="line_id,part_id,shade,qty\n"+"\n".join(f"{i},{i%12},s{i%4},{i%7}" for i in range(240)),
              requests="request_id,requested\n1,1\n2,2\n3,3")
    r.graph = replace(r.graph,objects=tuple(sorted(r.graph.objects,
                      key=lambda v:isinstance(v,View) and v.kind=="ENTITY_PROJECTION")))
    ob,burr = release(r,tmp_path)
    doc = ob.last_readback
    target, = (n for n,c in entities(doc).items() if c["identify_by"]==["by_part_id"])
    assert references(doc,"requests")=={target:[("by_part_id","requests.requested")]}
    assert list(ob.validation["matches"].values())==[60]
    doc = burr.last_readback
    edge, = (e for e in doc["object_properties"] if "join" in e)
    assert edge["join"]==["requests.requested = lines.part_id"]
    assert next(c["id"] for c in doc["classes"] if c["name"]==edge["refersToClassMap"])=="/@@lines.part_id@@"


def test_composite_fd_deduplicates_by_set_but_references_require_order(tmp_path,monkeypatch):
    def bundles(rel):
        if rel.name!="lines":
            return ()
        keys = ("dept","part")
        stat = fd(rel.index,keys,"shade")[NON_NULL_SUPPORT]
        ev = rel.context.evidence("APPROX_FD",(keys,"shade",stat.policy,stat.errors),
                                  support=(stat.rows-stat.errors,stat.rows))
        return (Bundle("ENTITY_PROJECTION",keys,("shade",),1,("APPROX_FD",),evidence=(ev,)),)
    def joins(relations):
        tables = {r.name:r for r in relations}
        return [measure(tables["requests"],tables["lines"],pairs,reference=False) for pairs in (
            (("a","dept"),("b","part")),(("y","part"),("x","dept")),(("z","part"),))]
    monkeypatch.setattr("witnessgraph.build.discover_bundles",bundles)
    monkeypatch.setattr("witnessgraph.build.discover_joins",joins)
    r = model(tmp_path/"source",sql="CREATE TABLE lines(line_id int primary key,dept int,part int,shade text,qty int);"
              "CREATE TABLE requests(request_id int primary key,a int,b int,x int,y int,z int);",
              lines="line_id,dept,part,shade,qty\n"+"\n".join(f"{i},{i%3},{i%5},s{i%15},{i%7}" for i in range(240)),
              requests="request_id,a,b,x,y,z\n1,1,1,1,1,1\n2,2,2,2,2,2\n3,0,3,0,3,3")
    v, = views(r,"ENTITY_PROJECTION")
    other = replace(v,k=v.k[::-1])
    other = replace(other,id=semantic_id("View",other))
    r.graph = replace(r.graph,objects=(*r.graph.objects,other),roots=(*r.graph.roots,other.id))
    ob,burr = release(r,tmp_path)
    doc = ob.last_readback
    target, = set(entities(doc))-{"lines","requests"}
    assert entities(doc)[target]["identify_by"]==["by_dept","by_part"]
    assert references(doc,"requests")=={target:[("by_dept","requests.a"),("by_part","requests.b")]}
    assert references(doc,"lines")=={target:[("by_dept","lines.dept"),("by_part","lines.part")]}
    doc = burr.last_readback
    projected, = (c for c in doc["classes"] if c["name"] not in ("lines_map","requests_map"))
    assert projected["id"]=="/@@lines.dept@@/@@lines.part@@"
    assert {e["join"][0]:e["refersToClassMap"] for e in doc["object_properties"] if "join" in e}=={
        "requests.a = lines.dept":projected["name"],"requests.y = lines.part":"lines_map",
        "requests.z = lines.part":"lines_map"}


@pytest.mark.parametrize("modules",["none","ma"])
def test_keyless_base_with_two_projected_subjects(tmp_path,monkeypatch,modules):
    monkeypatch.setenv("WG_V16_MODULES",modules)
    r = model(tmp_path/"source",sql="CREATE TABLE clients(id int primary key); CREATE TABLE parts(id int primary key);"
        "CREATE TABLE lines(client_id int references clients(id),category text,"
        "part_id int references parts(id),shade text,qty int);",
        lines="client_id,category,part_id,shade,qty\n"+"\n".join(
            f"{i%12},c{i%6},{i//12%5},s{i//12%5%3},{i//60%2}" for i in range(480)),
        clients="id\n"+"\n".join(map(str,range(12))),parts="id\n0\n1\n2\n3\n4")
    first,second = views(r,"ENTITY_PROJECTION")
    assert not next(v for v in views(r,"entity") if v.sources==first.sources).k
    index = ProgramIndex(r.graph)
    keys = [["by_"+index.column(v.k[0]).name] for v in (first,second)]
    ob = compile_ob(r,OfficialOB(r.registry))
    r.release(tmp_path/"run",ob)
    doc = ob.last_readback
    subjects = entities(doc)
    assert [c["identify_by"] for c in subjects.values() if c["identify_by"] in keys]==keys
    if modules=="none":
        assert subjects["lines"]["identify_by"]==keys[0]
        assert set(references(doc,"lines"))=={"clients","parts"}
    else:
        assert subjects["lines"]["identify_by"]==["by_wg_occurrence"]
        projected = {n for n,c in subjects.items() if c["identify_by"] in keys}
        assert set(references(doc,"lines"))=={"clients","parts"}|projected
        assert ob.validation["rows"]["lines"]==480
        attrs = {r["name"] for r in subjects["lines"]["relationships"]}
        assert "qty" in attrs and attrs.isdisjoint({"category","shade"})
    ds, = (d for d in doc["semantic_model"]["datasets"] if d["name"]=="lines")
    assert "primary_key" not in ds and "unique_keys" not in ds


@pytest.mark.parametrize("settings",[dict(level=C.SAMPLE),dict(level=C.PARTIAL),dict(exceptions=True),dict(inverse=True)])
def test_uncertain_projection_keeps_attributes_and_declared_edges_at_row_grain(tmp_path,settings):
    r = orders(tmp_path,**settings)
    v, = views(r,"ENTITY_PROJECTION")
    index = ProgramIndex(r.graph)
    if settings.get("inverse"):
        assert index.objects[dict(v.slots)["entity_bundle"]].backbone==Backbone.UNDERDETERMINED
    if settings.get("exceptions"):
        assert any(index.objects[k].support==(239,240) for k in v.evidence)
    ob,burr = release(r,tmp_path)
    doc = ob.last_readback
    assert set(references(doc,"orders"))=={"customers","regions"}
    assert "customer_name" in {a["name"] for a in entities(doc)["orders"]["relationships"]}
    doc = burr.last_readback
    assert len(doc["classes"])==3 and len(doc["object_properties"])==2
    assert all(e["belongsToClassMap"]=="orders_map" and e["mapping_id"].startswith("fk_")
               for e in doc["object_properties"])
    assert {p["column"] for p in doc["data_properties"]}=={"orders.customer_name","orders.qty"}
    plan = burr.project(r.graph)
    assert plan.coverage[v.id]==Loss.STRUCTURAL_LOSS and plan.reasons[v.id]


def test_zero_fd_errors_on_a_nonnull_subset_do_not_transfer_ownership(tmp_path):
    data = pa.table(dict(row_id=range(240),site_id=[i%12 for i in range(240)],
                         shade=[f"c{i%3}" if i else None for i in range(240)],qty=[i%7 for i in range(240)]))
    pq.write_table(data,tmp_path/"sites.parquet")
    r = build(SourceRegistry(tmp_path).scan())
    v, = views(r,"ENTITY_PROJECTION")
    ev, = v.evidence
    assert ProgramIndex(r.graph).objects[ev].support==(239,239)
    ob = compile_ob(r,OfficialOB(r.registry))
    r.release(tmp_path/"run",ob)
    doc = ob.last_readback
    assert "shade" in {a["name"] for a in entities(doc)["sites"]["relationships"]}
    assert "sites_projection" not in references(doc,"sites")


def test_partial_fk_blocks_dependent_split_but_allows_projection_key_fk(tmp_path, monkeypatch):
    import witnessgraph.build as wg_build
    from witnessgraph.candidates.joins import measure

    def run_case(dep_col, target_n):
        def fake_joins(relations):
            by = {r.name: r for r in relations}
            return [measure(by["lines"], by["areas"], ((dep_col, "id"),))]
        monkeypatch.setattr(wg_build, "discover_joins", fake_joins)
        r = model(
            tmp_path / dep_col,
            sql="CREATE TABLE lines(line_id int primary key,account_id int,area_id int,segment text,units int); "
                "CREATE TABLE areas(id int primary key);",
            lines="line_id,account_id,area_id,segment,units\n"
                  + "\n".join(f"{i},{i%24},{i%12},s{i%8},{i%7}" for i in range(480)),
            areas="id\n" + "\n".join(map(str, range(target_n))),
        )
        ob, burr = release(r, tmp_path / (dep_col + "_out"))
        return r, ob.last_readback, burr.last_readback

    # Dependent attr (area_id) has partial/unresolved FK (11/12 match) -> do not transfer ownership away from main entity
    r_dep, ob_dep, burr_dep = run_case("area_id", 11)
    assert ProgramIndex(r_dep.graph).unresolved
    ents_dep = entities(ob_dep)
    dep_attrs = {a["name"] for a in ents_dep["lines"]["relationships"]}
    assert {"area_id", "segment"} <= dep_attrs
    assert "lines_projection" not in references(ob_dep, "lines")
    assert {c["name"] for c in burr_dep["classes"]} == {"lines_map", "areas_map"}
    assert {p["belongsToClassMap"] for p in burr_dep["data_properties"]} == {"lines_map"}
    assert any(e["belongsToClassMap"] == "lines_map" and e["refersToClassMap"] == "areas_map"
               for e in burr_dep["object_properties"])

    # Projection key (account_id) itself has partial/unresolved FK (23/24 match), while dependent attrs do not -> projection split still applies
    r_key, ob_key, burr_key = run_case("account_id", 23)
    ents_key = entities(ob_key)
    key_attrs = {a["name"] for a in ents_key["lines"]["relationships"]}
    assert "area_id" not in key_attrs and "segment" not in key_attrs
    assert "lines_projection" in references(ob_key, "lines")
    assert {"area_id", "segment"} <= {a["name"] for a in ents_key["lines_projection"]["relationships"]}
    proj_cls = [c["name"] for c in burr_key["classes"] if c["name"] not in ("lines_map", "areas_map")]
    assert len(proj_cls) == 1
    assert {p["column"]: p["belongsToClassMap"] for p in burr_key["data_properties"]}["lines.area_id"] == proj_cls[0]
