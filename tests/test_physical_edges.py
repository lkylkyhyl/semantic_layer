"""Full validation past the probe, with independent physical accounting."""
from decimal import Decimal
from hashlib import sha256

import pyarrow as pa
import pytest

from witnessgraph import registry
from witnessgraph.ir import Completeness
from witnessgraph.recovery import delimited, recover
from witnessgraph.recovery.folding import LogicalSourceView, fold_families
from witnessgraph.registry import SourceRegistry
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.structural import equality_join


def test_late_malformed_member_keeps_vectorized_siblings(tmp_path, monkeypatch):
    for i in range(16):
        records = "id,v\n" + "1,red\n"*145 + ("bad\n" if i == 7 else "") + "2,blue\n"*5
        (tmp_path/f"shard{i:02}.csv").write_text(records)
    reads = []
    single = delimited.read_delimited

    def observed(reg, ref, p, con=None):
        reads.append(ref.path)
        return single(reg, ref, p, con=con)

    monkeypatch.setattr(delimited, "read_delimited", observed)
    results = recover(SourceRegistry(tmp_path).scan())
    assert len(reads) <= 2
    for name, r in results.items():
        assert r.counts.accepted == 150
        assert r.counts.rejected == int(name == "shard07.csv")
    bad = results["shard07.csv"]
    assert bad.completeness == Completeness.PARTIAL
    assert bad.tables[0].row_ids[-5].as_py() == 147


def test_chunk_boundary_parity_and_shared_cached_hash(tmp_path, monkeypatch):
    raw = b'id,v\r\n1,"a""b\nthree\nlines"\r\n2,"""Q"""\r\n3,last'
    (tmp_path/"records.csv").write_bytes(raw)
    monkeypatch.setattr(registry, "HASH_CHUNK", 7)
    hashes = {}
    r = SourceRegistry(tmp_path, cache=hashes).scan()
    assert r.csv_stats["records.csv"] == (4, raw.count(b'"'))
    assert r.sources["records.csv"].sha256 == sha256(raw).hexdigest()
    monkeypatch.setattr(registry, "file_hash", lambda *args: pytest.fail("duplicate hash"))
    r2 = SourceRegistry(tmp_path, cache=hashes).scan()
    result = recover(r2)["records.csv"]
    assert result.counts.check().physical == 4
    assert result.tables[0].scan()["v"].to_pylist() == ['a"b\nthree\nlines','"Q"', 'last']


def test_late_invalid_utf8_in_quoted_field(tmp_path):
    (tmp_path/"x.csv").write_bytes(b'x,v\n' + b'42,"quoted"\n'*2000 + b'7,"\x92"\n')
    r = recover(SourceRegistry(tmp_path).scan())["x.csv"]
    assert r.counts.accepted == 2001 and not r.counts.rejected
    assert r.tables[0].reader.encoding == "cp1252"
    assert r.tables[0].scan()["v"][-1].as_py() == "’"


def test_late_blank_and_quoted_newline_preserve_positions(tmp_path):
    for i in range(2):
        (tmp_path/f"shard{i}.csv").write_text('x,y\n' + '3,4\n'*200 + ',\n8,"a\nb"\n\n9,10\n')
    for r in recover(SourceRegistry(tmp_path).scan()).values():
        assert r.counts.check().physical == 205
        assert r.counts.accepted == 202 and r.counts.blanks == 2
        assert r.tables[0].row_ids[-2:].to_pylist() == [202,204]


def test_block_limit_excess_is_not_a_footer(tmp_path):
    (tmp_path/"x.csv").write_text("\n".join(["a,b\n3,4\n"]*17))
    r = recover(SourceRegistry(tmp_path).scan())["x.csv"]
    assert r.counts.check().physical == 50 and r.counts.rejected == 2
    assert r.counts.footers == 0 and r.metadata["block_limit_at"] == 48
    assert r.completeness == Completeness.PARTIAL


def test_ordinal_suffix_collision_and_source_provenance(tmp_path):
    headers = ["A","A","A__c000","__wg_row_id","source__wg_row_id"]
    (tmp_path/"a.csv").write_text(",".join(headers) + "\n1,2,3,4,5\n")
    table, = recover(SourceRegistry(tmp_path).scan())["a.csv"].tables
    assert [h.raw for h in table.headers] == headers
    assert len(set(table.names)) == len({h.safe for h in table.headers}) == 5
    family, = fold_families([table])
    data = LogicalSourceView(family).scan()
    assert data["__wg_row_id"].to_pylist() == [1]
    assert data[table.names[3]].to_pylist() == ["4"]


def test_dictionary_plain_string_tuple_ind():
    lhs = pa.array(["cherry","apple","cherry"]).dictionary_encode()
    with ColumnarIndex({"k": lhs}) as l, ColumnarIndex({"k": ["apple","cherry"]}) as r:
        stat = equality_join(l,r,["k"],["k"])
        assert stat.pairs == 3 and stat.ind_row == stat.ind_key == 1


def test_lossless_decimal_key_promotion():
    lhs = pa.array([Decimal("12.00"),Decimal("12.01")], type=pa.decimal128(10,2))
    rhs = pa.array([Decimal("12.0100")], type=pa.decimal128(18,4))
    with ColumnarIndex({"k":lhs}) as l, ColumnarIndex({"k":rhs}) as r:
        stat = equality_join(l,r,["k"],["k"])
        assert stat.pairs == stat.zero == 1
