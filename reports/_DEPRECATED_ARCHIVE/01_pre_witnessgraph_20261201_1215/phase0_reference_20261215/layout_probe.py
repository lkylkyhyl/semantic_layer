"""Physical layout probes only. Does not run any benchmark reader or scorer."""
import csv, fnmatch, glob, io, json, zipfile
from collections import Counter
from itertools import islice
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT=Path("/data/workspace/yanmy/ontologybench_followup/eob-lake")
def visit(p):
    if p.is_symlink() or not p.is_relative_to(ROOT):
        raise ValueError("Not a physical lake path")
    for f in sorted(p.iterdir()):
        if f.name.lower() in {"mappings","gold-ontology","mapping.json","groundtruth.ttl","heldout_195_frozen.jsonl"}:
            continue
        if f.is_symlink():
            raise ValueError("Symlink in lake")
        if f.is_dir():
            yield from visit(f)
        elif f.is_file():
            yield f

def sheet_shapes(p):
    with zipfile.ZipFile(p) as z:
        book=ET.fromstring(z.read("xl/workbook.xml"))
        return [s.attrib["name"] for s in book.iter() if s.tag.endswith("}sheet")]

def head_shapes(p):
    with p.open("rb") as f:
        data=f.read(8192)
    for enc in ["utf-8-sig","cp1252","latin-1"]:
        try:
            sample=data.decode(enc)
            break
        except UnicodeError:
            pass
    sep=max([",",";","\t","|"], key=sample.partition("\n")[0].count)
    rows=list(islice(csv.reader(io.StringIO(sample),delimiter=sep),8))
    return dict(sep=sep,shape=[[len(r),len(set(r)),sum(bool(s.strip()) for s in r)] for r in rows])

def measure():
    out={}
    for ds in ("kramabench","bi-bench","fdabench"):
        units=sorted((ROOT/ds).iterdir())
        c=Counter()
        for lake in units:
            ff=list(visit(lake))
            ex=Counter(f.suffix.lower() for f in ff)
            c.update(ex)
            if ds=="kramabench":
                out[lake.name]=dict(files=len(ff),bytes=sum(f.stat().st_size for f in ff),ext=ex,
                   sheets={f.name:sheet_shapes(f) for f in ff if f.suffix.lower()==".xlsx"},
                   csv_separators=Counter(head_shapes(f)["sep"] for f in ff if f.suffix.lower()==".csv"))
        out[ds]=dict(lakes=len(units),ext=c)
    out["patterns"]={}
    for lake,pat in [("astronomy","*.csv"),("astronomy","STORM-AI/warmup/v2/OMNI2/*.csv"),
                     ("legal","csn-data-book-2024-csv/CSVs/*.csv"),("environment","water-body-testing-*.csv")]:
        root=ROOT/"kramabench"/lake
        rel=[str(f.relative_to(root)) for f in visit(root)]
        left=set(fnmatch.filter(rel,pat))
        right=set(glob.glob(pat,root_dir=root))
        out["patterns"][lake+"/"+pat]=[len(left),len(right),left==right]
    out["probe"]={p: head_shapes(ROOT/p) for p in [
        "bi-bench/302735597/Budget.csv","bi-bench/365351831/Annual Revenue.csv",
        "kramabench/environment/carson_beach_datasheet.csv","kramabench/wildfire/noaa_wildfires_monthly_stats.csv"]}
    return out
if __name__=="__main__":
    print(json.dumps(measure(),sort_keys=True,indent=2,ensure_ascii=False))
