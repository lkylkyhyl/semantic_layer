"""Task-blind physical bindings for the bounded ontology preview."""
import json

import pytest
import yaml

from wg_experiments.runners.eval_27b_ob_t2 import _ANSWER_PREVIEW_CHARS, _ontology_preview


def render(tmp_path, fields, question, **ext):
    name = "model.semantic_model.yaml"
    table = dict(name="line_items", description="Line items", fields=fields,
                 custom_extensions=[dict(vendor_name="EOB", data=json.dumps(ext))])
    (tmp_path/name).write_text(yaml.safe_dump(dict(datasets=[table])))
    return _ontology_preview(tmp_path, [name], question, max_chars=_ANSWER_PREVIEW_CHARS)


def test_redundant_labels_do_not_crowd_out_late_physical_bindings(tmp_path):
    fields = [dict(name=f"item_{i}", label=f"Item{i}", description=f"Item {i}") for i in range(500)]
    fields.append(dict(name="gross_sales", expression='"Gross Sales"', label="grossSales",
                       description="Gross sales", unit="USD"))
    text = render(tmp_path, fields, "Sum gross sales")
    assert len(text) <= _ANSWER_PREVIEW_CHARS
    assert "gross_sales (physical `Gross Sales`)" in text
    assert "`line_items.gross_sales` | unit=USD" in text
    assert "Dataset notes" not in text and "label=" not in text
    assert text.count("gross_sales (physical") == 1


def test_headerless_reader_positions_follow_names_instead_of_semantic_field_order(tmp_path):
    fields = [dict(name="right", expression='"Amount.1"'), dict(name="left", expression='"Amount"'),
              dict(name="computed", expression="left + right"), dict(name="ordinal", expression="left")]
    text = render(tmp_path, fields, "amount", parse=dict(header=False, skiprows=3,
                  names=["Amount", "Amount.1", "computed", "ordinal"]), occurrence_key="ordinal",
                  column_anchors=[dict(internal_safe_name="right", raw_header="Amount")])
    assert "right (physical `Amount`) [iloc 1]" in text
    assert "left (physical `Amount`) [iloc 0]" in text
    assert text.count("[iloc") == 2 and "skiprows=3" in text


@pytest.mark.parametrize("parse", [dict(header=True, names=["a"]), dict(header=False, names=["a", "a"])])
def test_ambiguous_or_headered_fields_do_not_get_positions(tmp_path, parse):
    text = render(tmp_path, [dict(name="a", description="a (%)")], "a", parse=parse)
    assert "iloc" not in text and "a (%)" in text


def test_repeated_names_preserve_conditions_examples_and_synonyms(tmp_path):
    field = dict(name="order_state", description="Order State", requires=["value <> 'A  B'"],
                 ai_context=dict(synonyms=["outcome"], examples=["Return"]))
    text = render(tmp_path, [field], "outcome")
    assert "value <> 'A  B'" in text and "synonyms=outcome" in text and "examples=Return" in text
    assert "Order State" not in text
