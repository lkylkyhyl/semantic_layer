"""Offline selection and fidelity checks for the bounded Ossie preview."""

import json
import re

import pytest
import yaml

from wg_experiments.runners.eval_27b_ob_t2 import _ontology_preview


def extension(**data):
    return [{"vendor_name": "EOB", "data": json.dumps(data)}]


def render(tmp_path, datasets, *, joins=(), metrics=(), concepts=(), mappings=(), question="",
           prefix="sample", **options):
    docs = {
        "semantic_model": dict(datasets=datasets, relationships=list(joins), metrics=list(metrics)),
        "ontology": dict(ontology=list(concepts)),
        "mapping": dict(concept_mappings=list(mappings)),
    }
    files = []
    for kind, data in docs.items():
        name = f"{prefix}.{kind}.yaml"
        (tmp_path / name).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        files.append(name)
    return _ontology_preview(tmp_path, files, question, **options)


def rows(text, title):
    body = text.split(f"### {title}\n", 1)[1].split("\n\n### ", 1)[0]
    return [line for line in body.splitlines() if line.startswith("- ")]


def join(child, parent):
    return {"from": child, "to": parent, "from_columns": ["ref"], "to_columns": ["id"],
            "cardinality": "many_to_one"}


def test_absent_ontology_is_byte_identical(tmp_path):
    expected = b"No ontology provided (`none`). Inspect `./lake/` directly via Python."
    for question in ("", "Which field should I use?"):
        assert _ontology_preview(tmp_path, [], question).encode() == expected
        assert _ontology_preview(tmp_path, [], question, max_chars=len(expected)).encode() == expected
        assert _ontology_preview(tmp_path, [], question, max_chars=len(expected)-1) == ""


def test_only_physical_identifiers_and_declared_aliases_are_tagged(tmp_path):
    computed = [
        "ROW_NUMBER() OVER ()", "COALESCE(raw, 0)", "CASE WHEN raw IS NULL THEN 1 ELSE 0 END",
        'CAST("raw" AS INTEGER)', '"price" * "quantity"', '"schema"."name"', "'constant'", "raw + 1",
    ]
    fields = [dict(name=f"calc{i}", expression=sql) for i, sql in enumerate(computed)]
    fields.extend([
        dict(name="ordinal", expression='"Was a row"', physical_column="Never"),
        dict(name="namespace", expression="source_literal"),
        dict(name="translated", expression="lookup_result"),
        dict(name="flagged", expression="innocent", derived=True),
        dict(name="extra", expression="extra_raw", custom_extensions=extension(synthetic=True)),
        dict(name="buyer_id", expression='"Buyer ID"'),
        dict(name="region", expression='"Region ""Code"""'),
        dict(name="source_id", expression="SourceID"),
        dict(name="anchored", expression="raw_name"),
        dict(name="declared", custom_extensions=extension(physical_column="Some Header")),
    ])
    ext = extension(occurrence_key="ordinal", member_namespaces={"data": "namespace"},
                    key_translations=[dict(columns=["translated"], canonical=["source_id"])],
                    column_anchors=[dict(internal_safe_name="anchored", raw_header="Raw Title"),
                                    dict(internal_safe_name="calc1", raw_header="Also derived")])
    text = render(tmp_path, [dict(name="data", fields=fields, custom_extensions=ext)])
    body = "\n".join(rows(text, "Columns"))
    assert body.count("(physical `") == 5
    for col, actual in [("buyer_id", "Buyer ID"), ("region", 'Region "Code"'), ("source_id", "SourceID"),
                        ("anchored", "Raw Title"), ("declared", "Some Header")]:
        assert f"{col} (physical `{actual}`)" in body
    assert all(sql not in body for sql in computed)


def test_core_coverage_on_wide_schema_with_bulk_mappings_and_inferences(tmp_path):
    datasets, metrics, mappings = [], [], []
    for i in range(20):
        name = f"batch{i}"
        fields = [dict(name=f"raw{j}") for j in range(150)]
        if i < 15:
            fields.append(dict(name="amount", unit="kg", na_values=[-99], value_labels={"x": "missing"}))
        datasets.append(dict(name=name, primary_key=["id"], fields=fields + [dict(name="id"), dict(name="ref")],
                             custom_extensions=extension(raw={"path": f"{name}.csv"})))
        for j in range(5):
            metrics.append(dict(name=f"total_{i}_{j}", expression=f"SUM({name}.raw{j})",
                                custom_extensions=extension(input_dataset=name, inferred=True)))
            mappings.append(dict(concept=f"Measure{i}_{j}", object_mappings=[dict(expression=f"{name}.raw{j}")]))
    text = render(tmp_path, datasets, joins=[join(f"batch{i}", "batch19") for i in range(15)],
                  metrics=metrics, mappings=mappings)
    assert len(text) <= 5600
    assert len(rows(text, "Datasets, paths and grain")) == 20
    assert len(rows(text, "Join paths")) == 15
    assert "can multiply rows" in rows(text, "Join fan-out and grain")[0]
    assert len(rows(text, "Field semantics")) == 15
    assert text.count("unit=kg") == text.count("na_values=-99") == text.count("value_labels=x=missing") == 15
    assert "### Columns" in text
    for section, count in [("Inferred calculations", 100), ("Concept mappings", 100), ("Columns", 260)]:
        body = text.split(f"### {section}\n")[1].split("\n\n### ")[0]
        assert f"(... {count-len(rows(text, section))} more omitted)" in body


@pytest.mark.parametrize("inferred", [False, True])
def test_requested_metric_keeps_its_dataset_layout_join_and_dependencies(tmp_path, inferred):
    datasets, joins, metrics = [], [], []
    for i in range(26):
        name = f"station_{i}"
        ext = extension(raw={"path": f"site{i}.csv"}, grain=["id"], grain_unique=True,
                        logical_layout=dict(kind="unpivot"))
        fields = [dict(name=f"other{j}", description="ordinary reading") for j in range(6)]
        fields += [dict(name="weight", unit="kg", na_values=[-99]),
                   dict(name="adjustment", unit="mg", custom_extensions=extension(parse={"na_values": [0]}))]
        datasets.append(dict(name=name, fields=fields, custom_extensions=ext))
        joins += [join(f"station_{(i+1)%26}", name)]
        metrics.append(dict(name=f"balance_{i}", expression=f'SUM("{name}"."weight" - adjustment)',
                            custom_extensions=extension(input_dataset=name, inferred=inferred)))
    text = render(tmp_path, datasets, joins=joins, metrics=metrics, question="Compute balance_25 at station_25.",
                  max_chars=1750)
    assert len(text) <= 1750
    path = rows(text, "Datasets, paths and grain")[0]
    assert "station_25" in path and "site25.csv" in path and "grain (id)" in path
    assert "station_25" in rows(text, "Logical layouts")[0]
    assert "station_25(" in rows(text, "Join paths")[0]
    section = "Inferred calculations" if inferred else "Ontology calculations"
    assert "`balance_25`" in rows(text, section)[0]
    assert "`station_25.weight` | unit=kg | na_values=-99" in text
    assert "`station_25.adjustment` | unit=mg | na_values=0" in text


def test_concept_and_synonym_select_the_short_bridge_and_its_warning(tmp_path):
    datasets = [dict(name=f"extra{i}", primary_key=["id"]) for i in range(14)]
    joins = [join(d["name"], "extra0") for d in datasets[1:]]
    datasets.extend([dict(name="central", primary_key=["id"]),
                     dict(name="first", ai_context={"synonyms": ["outlays"]}, primary_key=["id"]),
                     dict(name="last", primary_key=["id"], fields=[dict(name="size", unit="m")])])
    joins.extend([join("first", "central"), join("last", "central")])
    text = render(tmp_path, datasets, joins=joins, concepts=[dict(concept="Span", requires=["value > 0"])],
                  mappings=[dict(concept="Span", object_mappings=[dict(expression="last.size")])],
                  question="Compare outlays with Span", max_chars=1450)
    assert all(any(f"`{name}`" in r for r in rows(text, "Datasets, paths and grain")[:3])
               for name in ("first", "central", "last"))
    assert all("central(id)" in r for r in rows(text, "Join paths")[:2])
    assert "central(id)" in rows(text, "Join fan-out and grain")[0]
    assert "`last.size` | unit=m" in text


def test_relevant_and_executable_fields_precede_unrelated_prose(tmp_path):
    fields = [dict(name=f"noise{i}", description="unrelated prose " * 6) for i in range(35)]
    tables = [dict(name="early", fields=fields + [dict(name="status", requires=["value > 0"])]),
              dict(name="later", fields=[dict(name="specified", description="requested prose"),
                                         dict(name="mass", unit="g")])]
    text = render(tmp_path, tables, question="specified", max_chars=640)
    semantics = rows(text, "Field semantics")
    assert "later.specified" in semantics[0]
    assert all("unit=g" in line or "requires=value > 0" in line for line in semantics[1:3])
    assert len(semantics) >= 3


def test_alias_and_question_chunks_win_over_plain_columns(tmp_path):
    fields = [dict(name=f"boring{j:03d}") for j in range(120)]
    fields.extend([dict(name="wanted"), dict(name="visible", expression='"Actual Name"')])
    text = render(tmp_path, [dict(name="wide", fields=fields)], question="wanted", max_chars=420)
    assert "wanted" in text and "visible (physical `Actual Name`)" in text
    assert "more omitted" in text and len(text) <= 420


def test_only_matching_mapped_descriptions_are_deduplicated(tmp_path):
    data = [dict(name="obs", fields=[dict(name="code", description="Observed classification")])]
    concepts = [dict(concept="Category", description="Observed classification", requires=["value <> 'X'"],
                     extends=["Text"]), dict(concept="Meaning", description="Domain-specific interpretation"),
                dict(concept="Unrelated", description="Observed classification")]
    mappings = [dict(concept=c, object_mappings=[dict(expression="obs.code")]) for c in ("Category", "Meaning")]
    text = render(tmp_path, data, concepts=concepts, mappings=mappings)
    assert text.count("Observed classification") == 2
    assert "`obs.code` | Observed classification" in text
    assert "`Unrelated` | Observed classification" in text
    assert "`Category` | requires=value <> 'X' | extends=Text" in text
    assert "`Meaning` | Domain-specific interpretation" in text
    assert "`Category` <- `obs.code`" in text


def test_structural_symmetry_including_filename_prefix_and_budget(tmp_path):
    fields = [dict(name=f"item{i}", description=f"Description {i}") for i in range(100)]
    data = [dict(name="source", fields=fields)]
    options = dict(question="item98", max_chars=890)
    a = render(tmp_path, data, prefix="a", **options)
    b = render(tmp_path, data, prefix="some.other.long.prefix", **options)
    assert a == b
    assert "`source.item98`" in a


def test_named_metric_does_not_mix_tokens_from_two_identifiers(tmp_path):
    data = [dict(name="set_2", fields=[dict(name="offset", unit="h"), dict(name="scale", unit="mm")])]
    metrics = [dict(name="rate_2", expression="SUM(set_2.offset) / 9"),
               dict(name="rate_9", expression="SUM(set_2.scale)")]
    text = render(tmp_path, data, metrics=metrics, question="compute rate_9 on set_2")
    assert "`rate_9`" in rows(text, "Inferred calculations")[0]
    assert "set_2.scale" in rows(text, "Field semantics")[0]


def test_question_selects_a_late_concept_and_its_binding(tmp_path):
    names = [f"term{i}" for i in range(50)]
    data = [dict(name="entries", fields=[dict(name=f"v{i}") for i in range(50)])]
    concepts = [dict(concept=n, description="Ordinary meaning") for n in names]
    concepts[-2]["extends"] = ["Flag"]
    concepts[-1]["requires"] = ["value >= 0"]
    mappings = [dict(concept=n, object_mappings=[dict(expression=f"entries.v{i}")]) for i, n in enumerate(names)]
    text = render(tmp_path, data, concepts=concepts, mappings=mappings, question="term49", max_chars=760)
    summary = rows(text, "Concepts and constraints")
    assert "term49" in summary[0] and "requires=value >= 0" in summary[0]
    assert "term48" in summary[1] and "extends=Flag" in summary[1]
    assert "`term49` <- `entries.v49`" in rows(text, "Concept mappings")[0]


def test_one_hop_bridge_wins_over_an_unrelated_earlier_join(tmp_path):
    data = [dict(name=name, primary_key=["id"]) for name in ("east", "west", "hub", "north", "south")]
    data[-1]["description"] = "Contains barometric readings."
    joins = [join("east", "west"), join("hub", "north"), join("south", "hub")]
    text = render(tmp_path, data, joins=joins, question="barometric")
    paths = rows(text, "Join paths")
    assert "south(ref)" in paths[0] and "hub(ref)" in paths[1]
    assert "south" in rows(text, "Datasets, paths and grain")[0]


def test_an_omitted_field_cannot_hide_its_concept_description(tmp_path):
    data = [dict(name="obs", fields=[dict(name="rating", description="Quality scale", value_labels={"a": "x"*900})])]
    text = render(tmp_path, data, concepts=[dict(concept="Grade", description="Quality scale", extends=["Text"])],
                  mappings=[dict(concept="Grade", object_mappings=[dict(expression="obs.rating")])], max_chars=550)
    assert rows(text, "Field semantics") == []
    assert "`Grade` | Quality scale | extends=Text" in text


def test_boundary_budgets_keep_entries_atomic_and_counts_exact(tmp_path):
    fields = [dict(name=f"item{i}", description=f"start{i} " + "text "*(i+2) + f"end{i}") for i in range(15)]
    full = render(tmp_path, [dict(name="samples", fields=fields)])
    files = sorted(f.name for f in tmp_path.glob("*.yaml"))
    for budget in [0, 9, 20, 110, 245, 310, 400, 500, 650, 955, len(full)-1, len(full)]:
        text = _ontology_preview(tmp_path, files, max_chars=budget)
        assert len(text) <= budget
        assert re.findall(r"start(\d+)", text) == re.findall(r"end(\d+)", text)
        for section in ("Datasets, paths and grain", "Field semantics", "Columns"):
            if f"### {section}\n" in text:
                body = text.split(f"### {section}\n")[1].split("\n\n### ")[0]
                missing = len(rows(full, section)) - len(rows(text, section))
                assert re.findall(r"\(\.\.\. (\d+) more omitted\)", body) == ([str(missing)] if missing else [])
    assert text == full


def test_alias_chunk_has_priority_even_without_a_question(tmp_path):
    fields = [dict(name=f"field{i}") for i in range(48)] + [dict(name="ref", expression='"Original Ref"')]
    text = render(tmp_path, [dict(name="sample", fields=fields)], max_chars=340)
    assert "ref (physical `Original Ref`)" in rows(text, "Columns")[0]
    assert "more omitted" in text


def test_full_preview_can_be_shorter_than_the_omission_reservation(tmp_path):
    data = [dict(name="rows", fields=[dict(name="x")])]
    full = render(tmp_path, data)
    assert render(tmp_path, data, max_chars=len(full)) == full
    assert "more omitted" not in full


def test_metric_dependent_bare_field_uses_the_unambiguous_input_scope(tmp_path):
    data = [dict(name="earlier", fields=[dict(name="mass", unit="g"), dict(name="ignored", unit="m")]),
            dict(name="later", fields=[dict(name="length", unit="m"), dict(name="mass", unit="kg"),
                                       dict(name="tare", unit="mg")])]
    metrics = [dict(name="net", expression="SUM(later.tare - mass)"),
               dict(name="gross", expression="SUM(mass)"),
               dict(name="total_tare", expression="SUM(tare)")]
    text = render(tmp_path, data, metrics=metrics, question="net")
    top = rows(text, "Field semantics")[:2]
    assert all("later." in row for row in top)
    assert any("later.mass" in row for row in top)
    assert "`gross` | input unspecified" in text
    assert "`total_tare` | input later" in text


def test_long_fanout_warning_survives_repeated_shorter_core_rows(tmp_path):
    names = [f"event_feed_{i}" for i in range(15)]
    data = [dict(name="root", primary_key=["id"])]
    data.extend(dict(name=n, primary_key=["id"], fields=[dict(name="measure", unit="kg")]) for n in names)
    text = render(tmp_path, data, joins=[join(n, "root") for n in names], question="event_feed_14", max_chars=1450)
    assert len(text) <= 1450
    warning, = rows(text, "Join fan-out and grain")
    assert all(f"`{name}(ref)`" in warning for name in names)
    assert "can multiply rows" in warning and "root(id)" in warning
    assert "event_feed_14" in rows(text, "Datasets, paths and grain")[0]
    assert "event_feed_14" in rows(text, "Join paths")[0]
    assert "event_feed_14.measure" in rows(text, "Field semantics")[0]
