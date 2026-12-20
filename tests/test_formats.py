"""Schema operations and lossless typed projections at the physical boundary."""
from decimal import Decimal
import json

import pytest

from witnessgraph.evidence.ddl import parse_ddl
from witnessgraph.registry import SourceRegistry
from witnessgraph.recovery import recover
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.structural import ucc


def test_enum_add_before_and_explicit_type_scope():
    s = parse_ddl("""CREATE TYPE geo.side AS ENUM ('L','R');
            ALTER TYPE geo.side ADD VALUE 'C' BEFORE 'R';
            CREATE TABLE geo.area (id integer, place side);""")
    assert s.resolve("area").enums["place"] == ("L","C","R")


def test_identifier_punctuation_inside_checks():
    s = parse_ddl("""CREATE TABLE "T" ("a,b" text, "q""q" INT,
             CONSTRAINT "check:1" CHECK ("a,b" <> 'a . b , ( c )'));""")
    t = s.resolve("T")
    assert t.ddl_columns == ("a,b",'q"q') and t.checks[0] == """"a,b" <> 'a . b , ( c )'"""


def test_inline_and_schema_qualified_fks_preserve_order():
    s = parse_ddl("""CREATE TABLE s.a (x int,y int, PRIMARY KEY(y,x));
        CREATE TABLE s.b (c int,d int, e int REFERENCES s.a (x),
         FOREIGN KEY (d,c) REFERENCES a MATCH FULL ON UPDATE CASCADE ON DELETE SET NULL);""")
    first, second = s.resolve("b").foreign_keys
    assert first.pairs == (("e","x"),)
    assert second.pairs == (("d","y"),("c","x")) and second.target == "s.a"
    assert second.actions == "ON UPDATE CASCADE ON DELETE SET NULL"


def test_column_and_table_rename_update_reverse_references():
    s = parse_ddl("""CREATE TABLE a (x int primary key); CREATE TABLE b (id int REFERENCES a(x));
        ALTER TABLE a RENAME COLUMN x TO key0; ALTER TABLE a RENAME TO owner;""")
    assert s.resolve("owner").primary_key == ("key0",)
    fk, = s.resolve("b").foreign_keys
    assert fk.target == "owner" and fk.pairs == (("id","key0"),)


def test_ddl_drop_rename_constraints_and_alter_type():
    s = parse_ddl("""CREATE TABLE t (k int, c text, CONSTRAINT uq UNIQUE (c,k));
        ALTER TABLE t RENAME CONSTRAINT uq TO other;
        ALTER TABLE t ALTER COLUMN k TYPE bigint USING k::bigint, DROP CONSTRAINT other,
        ADD COLUMN IF NOT EXISTS c text, ADD COLUMN region text NOT NULL;
        ALTER TABLE t DROP COLUMN c;""")
    table = s.resolve("t")
    assert table.columns=={"k":"bigint","region":"text"} and not table.unique and not table.constraints


def test_unique_null_semantics_separate_from_pk():
    s = parse_ddl("""CREATE TABLE t (id int, region text, UNIQUE NULLS NOT DISTINCT (id,region));
        CREATE UNIQUE INDEX ix ON ONLY t USING btree (region,id);""")
    t = s.resolve("t")
    assert t.unique == [("id","region"),("region","id")]
    assert t.unique_nulls_equal == {("id","region")}
    with ColumnarIndex(dict(id=[None,None,1],region=["x","x","y"])) as idx:
        assert ucc(idx,t.unique[0],primary=False)
        assert not ucc(idx,t.unique[0],primary=False,nulls_distinct=False)
        assert not ucc(idx,t.unique[0])


def test_partial_index_is_not_an_unconditional_unique():
    s = parse_ddl("CREATE TABLE t (v text); CREATE UNIQUE INDEX ix ON t(v) WHERE v <> '';")
    assert s.unsupported and not s.resolve("t").unique


def test_ambiguous_schema_reference_fails():
    s = parse_ddl("CREATE TABLE p.t (v text); CREATE TABLE q.t (v int);")
    with pytest.raises(KeyError,match="ambiguous"):
        s.resolve("t")


def test_wrong_composite_reference_width():
    with pytest.raises(ValueError,match="invalid FK"):
        parse_ddl("CREATE TABLE a (x int,y int,PRIMARY KEY(x,y)); CREATE TABLE b (k int REFERENCES a);")


def test_nested_object_stats_include_missing_parent(tmp_path):
    values = [{"a":{"v":[]}}, {"a":{"v":None}}, {"a":{}}, {}, {"a":None}]
    (tmp_path/"a.json").write_text(json.dumps(values))
    result = recover(SourceRegistry(tmp_path).scan())["a.json"]
    assert result.metadata["nested_stats"]['$."a"."v"']=={"missing":3,"null":1,"empty_array":1}


def test_json_decimal_uses_raw_tokens(tmp_path):
    (tmp_path/"a.json").write_text('[{"v":1.234567890123456789012345,"id":"123.45"},'
                                   '{"v":2.5e-7,"id":"001.0"}]')
    result = recover(SourceRegistry(tmp_path).scan())["a.json"].tables[0].scan()
    assert result["v"].to_pylist()==[Decimal("1.234567890123456789012345"),Decimal("2.5e-7")]
    assert result["id"].to_pylist()==["123.45","001.0"]


def test_empty_json_record_preserves_occurrence(tmp_path):
    (tmp_path/"a.json").write_text("[{},{}]")
    r = recover(SourceRegistry(tmp_path).scan())["a.json"]
    assert r.counts.accepted==2 and r.tables[0].scan().num_rows==2
