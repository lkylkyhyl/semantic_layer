"""Prediction-side column anchors and lossless table recovery."""
import csv
import io

import openpyxl
import pytest

from witnessgraph.compiler.ob import OBCompiler
from witnessgraph.compiler.ob_checks import _ansi, _eob, quote
from witnessgraph.compiler.readback import prepare, roundtrip
from witnessgraph.recovery import recover
from witnessgraph.recovery.detect import column_anchors, compose_header, detect_blocks
from witnessgraph.registry import SourceRegistry
from wg_experiments.validation.official import OfficialOB


def project(tmp_path, files):
    root = tmp_path/"input"
    root.mkdir()
    for path, raw in files.items():
        (root/path).write_bytes(raw.encode() if isinstance(raw,str) else raw)
    reg = SourceRegistry(root).scan()
    recovered = recover(reg)
    assert not any(r.counts.check().rejected for r in recovered.values())
    compiler = OBCompiler(OfficialOB(reg),recovered)
    out = tmp_path/"output"
    plan = prepare(compiler,None,out)
    roundtrip(compiler,plan,out,"test")
    assert compiler.validation["passed"]
    db = compiler.official.database(out)
    try:
        assert set(db.load().values()) == {"ok"} and not db.field_err
        data = {}
        for ds in plan.documents["semantic_model"]["datasets"]:
            name = ds["name"]
            binding = compiler.bindings[name]
            expected = [quote(a.read_name) for a in binding.anchors]
            assert [_ansi(f) for f in ds["fields"]] == expected
            assert [f["name"] for f in ds["fields"]] == [a.internal_safe_name for a in binding.anchors]
            rows = db.con.execute("SELECT * FROM core."+quote(name)).fetchall()
            data[name] = (ds, rows)
    finally:
        db.con.close()
    return data


def csv_text(rows):
    buf = io.StringIO()
    csv.writer(buf,lineterminator="\n").writerows(rows)
    return buf.getvalue()


def test_eof_is_not_a_reader_window():
    for eof in (True,False):
        block, = detect_blocks([["X","Y"],["1","2"]],eof=eof)
        assert block.stop is None
    assert detect_blocks([["X","Y"],["1","2"],["Notes: end"]])[0].stop==2


def test_text_roundtrip_and_type_declarations(tmp_path):
    header = ["Invoice ID","Line No.","Charge (USD)","Signal","Active","Observed On","Captured At","Misc"]
    body = [["0001","3","-3.50","1.2e-4","TRUE","2026-01-01","2026-01-01 03:04:05","007"],
            ["0002","4","","2e3","false","2026-11-26","2026-12-18T12:08:09","nonnumeric"]]
    ds, rows = project(tmp_path,{"Lines.csv":csv_text([header,*body])})["lines"]
    assert _eob(ds)["parse"]["header"] and _eob(ds)["parse"]["all_varchar"]
    assert rows == list(map(tuple,body))
    assert [_ansi(f) for f in ds["fields"]]==list(map(quote,header))
    assert [f["datatype"] for f in ds["fields"]]==[
        "String","Integer","Decimal","Float","Boolean","Date","DateTime","String"]


@pytest.mark.parametrize("encoding,mark",[("utf-8-sig","π"),("cp1252","€"),("latin-1","\x81")])
def test_explicit_header_keeps_physical_spelling_and_literals(tmp_path,encoding,mark):
    names = ["Entry No.",'Mixed "Quote"', " Résumé ",mark+"Value"]
    body = [["009","a,b","",mark],["030",'a"b',"NA","0"]]
    src = csv_text([["Title"],[],names,*body,["Notes: footer"]]).encode(encoding)
    ds,rows = project(tmp_path,{"Entries.csv":src})["entries"]
    parse = _eob(ds)["parse"]
    assert parse["names"] == names and parse["skiprows"]==3 and parse["nrows"]==2
    assert parse["encoding"] == encoding and parse["read_as_text"]
    assert rows==list(map(tuple,body))


def test_column_aliases_cannot_steal_another_physical_name():
    headers = compose_header([["A","a","","column_002","A__c000","a.b","a b"]],7)
    anchors = column_anchors(headers)
    assert len({a.read_name.casefold() for a in anchors})==7
    assert all(a.read_name==a.raw_header for a in anchors[3:])
    assert [a.ordinal for a in anchors]==list(range(7))


@pytest.mark.parametrize("ext",["xlsx","csv"])
def test_multilevel_ambiguous_leaves_are_reversible(tmp_path,ext):
    rows = [["","Desk A","","Desk B","",""],["Code","Hi","Lo","Hi","Lo",'Say "yes"'],
            ["001",1,2,3,4,"A"],["002",5,6,7,8,"B"]]
    if ext=="xlsx":
        buf = io.BytesIO()
        book = openpyxl.Workbook()
        for row in rows:
            book.active.append(row)
        book.save(buf)
        raw = buf.getvalue()
    else:
        raw = csv_text(rows)
    (ds,read), = project(tmp_path,{"Inventory."+ext:raw}).values()
    meta = _eob(ds)
    assert meta["parse"]["skiprows"]==2
    assert meta["parse"]["names"] == ["Code","Desk A__Hi","Desk A__Lo","Desk B__Hi","Desk B__Lo",'Say "yes"']
    assert [c["raw_header"] for c in meta["column_anchors"]]==rows[1]
    assert [list(map(str,row)) for row in read]==[list(map(str,row)) for row in rows[2:]]


@pytest.mark.parametrize("raw,header,expected",[
    ("A,B,C,D\n1,2,3\n2,4,6\n",["A","B","C","D"],[("1","2","3",""),("2","4","6","")]),
    ("ID,Title\n1,A,B\n2,C,D\n",["ID","Title","column_002"],[("1","A","B"),("2","C","D")]),
    ('ID,Caption,Note\n1,"a,b"\n2,foo,F\n3,ok\n4,bar,J\n',["ID","Caption","Note"],
     [("1","a,b",""),("2","foo","F"),("3","ok",""),("4","bar","J")]),
    ("P,Q,R\n1,2,3\n4,5,6\n7,8\n9,10\n",["P","Q","R"],
     [("1","2","3"),("4","5","6"),("7","8",""),("9","10","")])])
def test_ragged_suffixes_preserve_width_and_order(tmp_path,raw,header,expected):
    (ds,rows), = project(tmp_path,{"readings.csv":raw}).values()
    assert _eob(ds)["parse"]["names"]==header
    assert rows==expected


def test_workbook_spacers_trailing_sparse_row_and_repeated_sheet_schema(tmp_path):
    buf = io.BytesIO()
    book = openpyxl.Workbook()
    for i,sheet in enumerate((book.active,book.create_sheet("Next"))):
        for row in [["Title"],[],["Batch ID","Edits","State"],["0001",i,"NA"],[],["0002",i+1,"open"],["0003"]]:
            sheet.append(row)
    book.save(buf)
    data = project(tmp_path,{"Batches.xlsx":buf.getvalue()})
    assert len(data)==2
    for ds,rows in data.values():
        parse = _eob(ds)["parse"]
        assert parse["names"] == ["Batch ID","Edits","State"]
        n = int(parse["sheet"]=="Next")
        assert rows==[("0001",n,"NA"),("0002",n+1,"open"),("0003",None,None)]


def test_folded_member_type_conflict_and_reader_reserved_columns(tmp_path):
    files = {f"pages_{i}.csv":f"ID,source_file,FileName,Total\n0{i},P{i},note,{v}\n"
             for i,v in enumerate(("21","22.25"))}
    (ds,rows), = project(tmp_path,files).values()
    assert sorted(rows)==[("00","P0","note","21"),("01","P1","note","22.25")]
    assert ds["fields"][-1]["datatype"]=="Decimal"
    assert _ansi(ds["fields"][-1])=='"Total"'


def test_mixed_value_past_probe_cannot_be_declared_integer(tmp_path):
    raw = "ID,Quantity\n"+"".join(f"{i},{i+1}\n" for i in range(160))+"161,free form\n"
    (ds,rows), = project(tmp_path,{"values.csv":raw}).values()
    assert len(rows)==161 and ds["fields"][1]["datatype"]=="String"


@pytest.mark.parametrize("encoding",["utf-16","utf-32"])
def test_byte_order_marked_multibyte_with_quoted_header_and_skip(tmp_path,encoding):
    src = csv_text([["Extract"],[],["Ticket ID",'Métric "π"',"种类"],
                    ["001","2","家"],["009","","云"],["Notes: end"]]).encode(encoding)
    (ds,rows), = project(tmp_path,{"names.csv":src}).values()
    parse = _eob(ds)["parse"]
    assert parse["encoding"]==encoding and parse["names"]==["Ticket ID",'Métric "π"',"种类"]
    assert rows==[("001","2","家"),("009","","云")]


def test_capitalized_code_header_and_a_headerless_code_list(tmp_path):
    obs = project(tmp_path,{"codes.csv":"CODE\nAA12\nAB34\nZ19\n","series.csv":"AB12\nAA12\nAB34\nZ19\n"})
    assert obs["codes"][1]==[("AA12",),("AB34",),("Z19",)]
    assert obs["series"][1]==[("AB12",),("AA12",),("AB34",),("Z19",)]


def test_grouped_numbers_do_not_fragment_same_layout_shards(tmp_path):
    src = {"part1.csv":'Records,Total\nx,"14,852"\ny,"1,280"\n',
           "part2.csv":'Records,Total\nz,43\nw,0\n'}
    (ds,rows), = project(tmp_path,src).values()
    assert sorted(rows)==sorted([("x","14,852"),("y","1,280"),("z","43"),("w","0")])
    assert ds["fields"][1]["datatype"]=="Integer"
    assert "na_values" not in _eob(ds)["parse"]


@pytest.mark.parametrize("ext",["csv","xlsx"])
@pytest.mark.parametrize("gap",[1,2])
def test_spacer_keeps_header_and_sparse_typed_rows_but_separates_new_table(tmp_path,ext,gap):
    rows = [["Part ID","Cost","Comment"],[123,2,None],[124,4,"ok"],[125,7,None],
            [],["Receipt","Balance","Note"],[60,12,"paid"],[61,23,"due"]]
    rows.insert(gap,[])
    if ext=="xlsx":
        buf = io.BytesIO()
        book = openpyxl.Workbook()
        for row in rows:
            book.active.append(row)
        book.save(buf)
        raw = buf.getvalue()
    else:
        raw = csv_text(rows)
    result = project(tmp_path,{"records."+ext:raw})
    by_name = {_ansi(ds["fields"][0]):data for ds,data in result.values()}
    assert set(by_name)=={'"Part ID"','"Receipt"'}
    assert [int(row[0]) for row in by_name['"Part ID"']]==[123,124,125]
    assert [int(row[0]) for row in by_name['"Receipt"']]==[60,61]
    assert by_name['"Part ID"'][1][2]=="ok"


def test_calendar_formats_validate_all_dates_without_changing_order_or_spelling(tmp_path):
    header = ["Issued","Captured","Tick","Invalid","Mixed","Instant"]
    dates = [["27/2/2024","2024/2/7 01:05:06","23:49:09","2025-02-29","01/31/2025","2024-03-01T12:00:00Z"],
             ["29/2/2024","2024/11/30 08:09:01","00:12:00","2024-12-03","30/04/2025","2024-04-01T15:45:00Z"]]
    ds,rows = project(tmp_path,{"dates.csv":csv_text([header,*dates])})["dates"]
    assert [f["datatype"] for f in ds["fields"]]==["Date","DateTime","Time","String","String","DateTimeTz"]
    assert rows==list(map(tuple,dates))


def test_unterminated_eof_quote_does_not_leak_unvalidated_table(tmp_path):
    from witnessgraph.recovery import recover
    from witnessgraph.registry import SourceRegistry
    raw = 'a,b,c\n1,"ok",3\n2,"unterminated,4\n'
    (tmp_path / "broken.csv").write_text(raw, encoding="utf-8")
    rec = recover(SourceRegistry(tmp_path).scan())["broken.csv"]
    assert len(rec.tables) == 1 and rec.tables[0].scan().num_rows == 1 and str(rec.source.completeness) != "Completeness.COMPLETE"
