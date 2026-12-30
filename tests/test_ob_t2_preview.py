"""Synthetic two-arm renderer checks, independent of downstream questions."""
import re

import pytest
import yaml

from wg_experiments.runners.eval_27b_ob_t2 import _ontology_preview
from witnessgraph.compiler.ob import expression, extension


def preview(tmp_path, datasets, relationships=(), *, metrics=(), context=None, concepts=(), mappings=(),
            conditions=(), question="", budget=10500):
    directory = tmp_path / "ontology"
    directory.mkdir(exist_ok=True)
    docs = {
        "semantic_model": dict(datasets=datasets, relationships=list(relationships), metrics=list(metrics),
                               ai_context=context),
        "ontology": dict(ontology=list(concepts)),
        "mapping": dict(concept_mappings=list(mappings), custom_extensions=extension(conditional_mappings=conditions)),
    }
    files = []
    for name, doc in docs.items():
        files.append(f"synthetic.{name}.yaml")
        (directory/files[-1]).write_text(yaml.safe_dump(doc))
    return _ontology_preview(directory,files,question,max_chars=budget)


def dataset(name, *key, fields=(), **ext):
    return dict(name=name, unique_keys=[list(key)] if key else [], fields=list(fields),
                custom_extensions=extension(**ext))


def join(child, source="person_ref", parent="people", target="id", card="many_to_one", **ext):
    return {"from":child, "from_columns":[source], "to":parent, "to_columns":[target],
            "custom_extensions":extension(cardinality=card,**ext)}


PEOPLE = dataset("people","id")
PURCHASES = dataset("purchases","entry_id")
MEMBERS = dataset("memberships","person_ref","club_id")
TABLES = [PEOPLE,PURCHASES,MEMBERS]
EDGES = [join("purchases","buyer_id"),join("memberships")]


def test_chasm_preserves_bridge_grain(tmp_path):
    text = preview(tmp_path,TABLES,EDGES)
    assert "unique key (person_ref, club_id)" in text
    assert "can multiply rows" in text and "predicates and entity counts" in text
    assert all(t not in text for t in ("deduplicate","Pre-aggregate","BEFORE joining","AVG","MAX","DISTINCT"))


@pytest.mark.parametrize("card",["UN","one_to_many","NN","many_to_many","one_to_one","UU",None,"unknown"])
def test_reverse_and_many_many_are_not_many_to_one(tmp_path,card):
    text = preview(tmp_path,TABLES,[join("purchases",card=card),join("memberships",card=card)])
    assert "can multiply rows" not in text and "many_to_one" not in text
    if card in ("NN","many_to_many"):
        assert "both sides may multiply rows" in text
    if not card:
        assert "[unknown]" in text


def test_child_foreign_key_names_are_preserved(tmp_path):
    text = preview(tmp_path,TABLES,[join("purchases","buyer_id",card="N:1"),
        join("people","id","memberships","person_ref","UN")])
    warning, = [line for line in text.splitlines() if "can multiply rows" in line]
    assert all(name in warning for name in ("memberships(person_ref)","purchases(buyer_id)","people(id)"))


@pytest.mark.parametrize("metadata",[
    dict(reference_kind="PARTIAL_REF"),dict(coverage=.99999,orphans=1),dict(when="active = 1"),
    dict(condition="people.type = 2"),dict(join_type="non_equi"),dict(source_nulls=2),
    dict(target_nulls=2),dict(scope="non_null"),dict(reference_kind="NULLABLE_LOOKUP"),
    dict(nullable=True),dict(family_coverage=.95,family_orphans=4)])
def test_partial_and_conditional_edges_do_not_create_strict_chasm(tmp_path,metadata):
    text = preview(tmp_path,TABLES,[EDGES[0],join("memberships",**metadata)])
    assert "can multiply rows" not in text
    for key in ("when","condition","coverage","orphans","source_nulls","target_nulls"):
        if key in metadata:
            assert str(metadata[key]) in text


def test_family_partial_coverage_is_rendered_at_family_scope(tmp_path):
    text = preview(tmp_path,TABLES,[join("memberships",family_coverage=.99997,family_orphans=1,
                                         reference_kind="PARTIAL_REF")])
    assert "family_coverage=0.99997" in text and "family_orphans=1" in text and "1.000" not in text


def test_composite_unique_key_order_is_irrelevant(tmp_path):
    edges = [dict(e,from_columns=cols,to_columns=target) for e,cols,target in (
        (EDGES[0],["buyer_id","zone"],["id","area"]),(EDGES[1],["region","person_ref"],["area","id"]))]
    text = preview(tmp_path,[dataset("people","area","id"),PURCHASES,MEMBERS],edges)
    assert "not published as a key" not in text
    assert "purchases(buyer_id, zone)" in text and "memberships(region, person_ref)" in text
    assert "can multiply rows" in text


def test_missing_key_and_observed_duplicates_are_distinct(tmp_path):
    text = preview(tmp_path,[dataset("people","other_key"),PURCHASES],EDGES[:1])
    assert "not published as a key" in text and "Observed multiple matches" not in text
    text = preview(tmp_path,TABLES,[join("purchases",max_fanout=4)])
    assert "Observed multiple matches" in text


def test_partitioned_facts_do_not_receive_mandatory_dedup(tmp_path):
    members = ["part_a","part_b"]
    text = preview(tmp_path,[PEOPLE,*[dataset(n,"entry",family_members=members) for n in members]],
                   [join(n) for n in members])
    assert "family" in text and "can multiply rows" not in text and "deduplicate" not in text


def test_grain_extension_rendered_without_primary_key(tmp_path):
    text = preview(tmp_path,[dataset("events",grain=["person","period"],grain_unique=True)])
    assert "grain (person, period) (unique)" in text and "no unique key" not in text


def test_ontology_requires_and_field_descriptions_are_visible(tmp_path):
    field = dict(name="status",description="Observed state of an entry",
                 custom_extensions=extension(value_labels={"P":"Pending"}))
    text = preview(tmp_path,[dataset("events",fields=[field])],
        concepts=[dict(concept="State",requires=["value IN ('P', 'C')"],description="Workflow state")],
        mappings=[dict(concept="State",object_mappings=[dict(expression="events.status")])],
        conditions=[dict(target="Pending",when="events.status = 'P'",roles={"item":"events.entry"})])
    assert all(t in text for t in ("State","Observed state of an entry","P=Pending","Workflow state",
        "value IN ('P', 'C')","`State` <- `events.status`","events.status = 'P'","item=events.entry"))


def test_nested_context_and_metric_sql_render_as_text(tmp_path):
    table = dataset("events","record",fields=[dict(name="cost",ai_context={"instructions":"Use whole units"},
        custom_extensions=extension(unit={"fixed":"EUR"}))])
    table["ai_context"] = dict(instructions="Inspect all entries",synonyms=["activity","actions"])
    ctx = dict(instructions="Compare each period",synonyms=["schedule"])
    metric = dict(name="sum_cost",expression=expression("SUM(events.cost)"))
    text = preview(tmp_path,[table],context=ctx,metrics=[metric])
    assert all(t in text for t in ("Compare each period","schedule","Inspect all entries","Use whole units",
        "activity, actions","EUR","Inferred calculations","SUM(events.cost)","input events grain (record)"))
    assert "dialects" not in text and "{'" not in text and "['" not in text


def test_physical_alias_and_absent_source_path(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    (lake/"events.csv").touch()
    field = dict(name="buyer_id",expression=expression('"Buyer ID"'))
    text = preview(tmp_path,[dataset("events",fields=[field],raw=dict(path="events.csv")),
        dataset("upstream",raw=dict(path="source.sqlite",table="records"),source_kind="sqlite")])
    assert "./lake/events.csv" in text and "buyer_id (physical `Buyer ID`)" in text
    assert "source metadata `source.sqlite` (not mounted)" in text and "./lake/source.sqlite" not in text
    assert "`./ontology/` first" in text and "`./lake/` with Python" in text


@pytest.mark.parametrize("key",["skiprows","skip_rows"])
def test_parse_skiprows_and_nested_na_values(tmp_path,key):
    field = dict(name="delay",custom_extensions=extension(parse={"na_values":["missing"]}))
    text = preview(tmp_path,[dataset("events",fields=[field],parse={key:4,"na_values":{"qty":["NA","?"]}})])
    assert f"{key}=4" in text and "qty=NA, ?" in text and "na_values=missing" in text


def test_preview_budget_preserves_complete_entries_and_reports_omissions(tmp_path):
    fields = [dict(name=f"x{i}",description=f"start_{i} "+"word "*18+f"finish_{i}") for i in range(80)]
    text = preview(tmp_path,[dataset("events",fields=fields)],question="x78",budget=1550)
    assert len(text)<=1550 and re.search(r"\(\.\.\. \d+ more omitted\)",text)
    assert "start_78 " in text and "finish_78" in text
    assert re.findall(r"start_(\d+)",text)==re.findall(r"finish_(\d+)",text)
    omitted = 80-len(re.findall(r"start_(\d+)",text))
    assert f"(... {omitted} more omitted)" in text.split("### Columns")[0]


def test_metric_budget_does_not_starve_later_partitions(tmp_path):
    names = [f"partition_{n}" for n in range(4)]
    metrics = [dict(name=f"metric_{name}_{i}",expression=expression(f"SUM({name}.value_{i})"),
                    custom_extensions=extension(inferred=True,input_dataset=name)) for name in names for i in range(30)]
    text = preview(tmp_path,[dataset(n,"id") for n in names],metrics=metrics,budget=1800)
    assert all(f"metric_{n}_0" in text for n in names)
    assert "more omitted" in text and len(text)<=1800


def test_direct_mappings_are_compact_but_constrained_values_and_aliases_are_explicit(tmp_path):
    columns = ["entry", "state", "memo", "total", "posted", "zone", "size"]
    fields = [dict(name=c) for c in columns]
    concepts = [dict(concept="events", identify_by=["by_entry"]),
                dict(concept="events__state", requires=["value <> 'A  B'"])]
    mappings = [dict(concept="events__"+c, object_mappings=[dict(expression="events."+c)]) for c in columns]
    mappings.append(dict(concept="events",
        object_mappings=[dict(referent_mappings=[dict(relationship="by_entry", expression="events.entry")])],
        link_mappings=[dict(children=[dict(relationship="area", object_mapping=dict(
            concept="District", expression="events.zone"))])]))
    text = preview(tmp_path, [dataset("events", "entry", fields=fields)], concepts=concepts, mappings=mappings)
    assert text.count("by_entry=events.entry") == 1 and "identify_by" in text
    assert "all columns of `events` except state" in text and "value <> 'A  B'" in text
    assert "`events__state` <- `events.state`" in text
    assert "`events.area` <- `events.zone` (target `District`)" in text


def test_fully_matching_value_mappings_use_one_reversible_rule(tmp_path):
    tables = [f"records_{i}" for i in range(5)]
    mappings = [dict(concept=d+"__item", object_mappings=[dict(expression=d+".item")]) for d in tables]
    text = preview(tmp_path, [dataset(d, fields=[dict(name="item")]) for d in tables], mappings=mappings)
    assert "`<dataset>__<column>` maps to `<dataset>.<column>`" in text and "more omitted" not in text


def test_query_matched_field_in_late_dataset_gets_space(tmp_path):
    tables = [dataset(f"source_{i}", fields=[dict(name=f"sequence{i}", description="description "*10)])
              for i in range(30)]
    text = preview(tmp_path, tables, question="sequence29", budget=1200)
    assert "`source_29.sequence29`" in text and len(text) <= 1200 and "more omitted" in text


def test_joint_column_order_and_reversed_relationship_are_not_confused(tmp_path):
    edges = [dict(EDGES[0], from_columns=["ref", "site"], to_columns=["id", "area"]),
             dict(join("people", parent="memberships", card="one_to_many"),
                  from_columns=["area", "id"], to_columns=["region", "member"])]
    text = preview(tmp_path, [dataset("people", "area", "id"), PURCHASES, MEMBERS], edges)
    line, = [line for line in text.splitlines() if "can multiply rows" in line]
    assert all(s in line for s in ("people(area, id)", "purchases(site, ref)", "memberships(region, member)"))
    assert "not published as a key" not in text


@pytest.mark.parametrize("field", [dict(nullable=True), dict(custom_extensions=extension(null_count=2))])
def test_nullable_child_column_alone_disqualifies_unconditional_warning(tmp_path,field):
    child = dataset("memberships", "entry", fields=[dict(name="person_ref", **field)])
    text = preview(tmp_path,[PEOPLE,PURCHASES,child],EDGES)
    assert "nullable" in text and "can multiply rows" not in text
