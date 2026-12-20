"""Fixed physical diagnostics. These never receive predictions, questions, gold or labels."""
from pathlib import Path

import numpy as np
import pyarrow as pa

from witnessgraph.verify.dispatch import adaptive_witness_verify
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.signatures import SignatureSpec
from witnessgraph.verify.structural import STRICT_NULL, equality_join, fd, minimal_ucc
from witnessgraph.recovery.layouts import unpivot_candidates


def ensure(test, message):
    if not test:
        raise AssertionError(message)


def structural(name, results, con):
    tables = {Path(path).stem:r.tables[0] for path,r in results.items() if r.tables}
    indexes = {k:ColumnarIndex.from_table(v,con=con) for k,v in tables.items()}
    info = {}
    if name == "genes":
        fan = {}
        for key in ("GeneID1","GeneID2"):
            for target in ("Genes","Classification"):
                v = equality_join(indexes["Interactions"],indexes[target],(key,),("GeneID",))
                fan[key+"->"+target] = v.max_fanout
                ensure(v.ind_key==v.ind_row==1,"incomplete typed inclusion")
        ensure(list(fan.values()) == [50,1,60,1], "unexpected fan-out")
        ensure(minimal_ucc(indexes["Classification"],["GeneID"]), "classification key")
        ensure(not minimal_ucc(indexes["Genes"],["GeneID"]), "non-unique target")
        info["fanout"] = fan
    elif name == "superstore":
        sales = pa.concat_tables([v.data for k,v in indexes.items() if k.endswith("_superstore")])
        with ColumnarIndex(sales,con=con) as fact:
            for target, name in (("people","Customer ID"),("product","Product ID")):
                key = (name,"Region")
                ensure(minimal_ucc(indexes[target],key),"composite key not minimal")
                single = equality_join(fact,indexes[target],[name],[name])
                composite = equality_join(fact,indexes[target],key,key)
                ensure(single.multi>0 and composite.zero==composite.multi==0, "tuple fan-out")
                info[target] = {"single_multi":single.multi, "composite_multi":composite.multi,
                                "matches":composite.pairs}
    elif name == "108449512":
        years = indexes["Years"]
        ensure(minimal_ucc(years,["Year"]), "calendar key")
        for title, x in indexes.items():
            year = next((c for c in x.data.column_names if c.lower() in ("data_year","year")),None)
            if year and x != years:
                stat = equality_join(x,years,[year],["Year"])
                pk = minimal_ucc(x,[year])
                info[title] = dict(rows=x.rows, pairs=stat.pairs, zero=stat.zero, unique_year=pk)
        ensure(sum(v["rows"] for v in info.values())>4_000_000,"missed large CSV")
    elif name == "302735597":
        wide = tables["Budget"]
        ensure(len(wide.headers)==len(set(wide.names))==325, "wide column loss")
        info["width"] = len(wide.names)
        info["header_depth"] = wide.block.depth
        info["product_key"] = minimal_ucc(indexes["Product"],["ProductID"])
        stat = equality_join(indexes["Sales"],indexes["Product"],["ProductID"],["ProductID"])
        info.update(pairs=stat.pairs, multi=stat.multi)
    elif name == "101248502":
        wide = tables["wn_bothhouses_c"]
        plan = next(p for p in unpivot_candidates(wide) if p.kind=="PERIOD")
        ensure(len(plan.suppress_join)==76, "period detection failed")
        info.update(years=len(plan.labels),country_key=minimal_ucc(indexes["Coutnries"],["country"]))
        stat = equality_join(indexes["wn_bothhouses_c"],indexes["Coutnries"],["country"],["country"])
        info.update(pairs=stat.pairs, multi=stat.multi)
    for x in indexes.values():
        x.close()
    return info


def packaged(name, recovered, con):
    info = {}
    if name == "library":
        with ColumnarIndex.from_table(recovered["book.csv"].tables[0],con=con) as index:
            for col in ("birth_year","nationality","address"):
                result = fd(index,("author",),col)[STRICT_NULL]
                ensure(result.errors==13 and result.rows==500,"FD reference")
                info[col] = str(result.epsilon)
    elif name=="scenario_e/paper":
        for table in ("paper","person"):
            con.register(table,recovered[table+".csv"].tables[0].scan())
        for role in ("reviewer","author"):
            counts = con.execute(f"""SELECT count(*),count(*) FILTER (WHERE p.type=?)
                                      FROM paper a LEFT JOIN person p ON a.{role}_id=p.pid""",[role]).fetchall()[0]
            ensure(counts==(500,500),"role purity mismatch")
            info[role] = list(counts)
    return info


# Independent interpretation for this diagnostic. Natural months, amount-weighted fraud
# ratio, NULL and empty-list wildcards. The latter is an assumption, not a declaration.
_CONTEXT_SQL = """
WITH raw AS (
 SELECT *, eur_amount::DECIMAL(20,4) euros,
        month(make_date(year::INT,1,1)+day_of_year::INT-1) mm
 FROM payments
), agg AS (
 SELECT *,sum(euros) OVER w vol, sum(if(has_fraudulent_dispute::BOOL,euros,0)) OVER w fr
 FROM raw WINDOW w AS (PARTITION BY merchant,year,mm)
)
SELECT psp_reference,card_scheme,account_type,merchant_category_code,
 CASE WHEN capture_delay IN ('manual','immediate') THEN capture_delay
      WHEN capture_delay::int < 3 THEN '<3' WHEN capture_delay::int > 5 THEN '>5' ELSE '3-5' END capture_delay,
 is_credit::BOOL is_credit,aci,issuing_country=acquirer_country domestic,
 CASE WHEN vol<100000 THEN '<100k' WHEN vol<1000000 THEN '100k-1m'
      WHEN vol<=5000000 THEN '1m-5m' ELSE '>5m' END volume,
 CASE WHEN fr*1000<vol*72 THEN '<7.2%' WHEN fr*1000<vol*77 THEN '7.2%-7.7%'
      WHEN fr*1000<=vol*83 THEN '7.7%-8.3%' ELSE '>8.3%' END risk, euros
FROM agg JOIN merchants USING(merchant) ORDER BY psp_reference
"""
_ATOMS = (
    "x.card_scheme=y.card_scheme", "y.is_credit IS NULL OR x.is_credit=y.is_credit",
    "y.intracountry IS NULL OR x.domestic=y.intracountry",
    "y.capture_delay IS NULL OR x.capture_delay=y.capture_delay",
    "y.monthly_volume IS NULL OR x.volume=y.monthly_volume",
    "y.monthly_fraud_level IS NULL OR x.risk=y.monthly_fraud_level",
    *(f"y.{k} IS NULL OR len(y.{k})=0 OR list_contains(y.{k},x.{k})"
      for k in ("account_type","merchant_category_code","aci")),
)


def signature_probe(results, con, *, differential=False):
    con.register("payments",results["payments.csv"].tables[0].scan())
    con.register("merchants",results["merchant_data.json"].tables[0].scan())
    targets = results["fees.json"].tables[0].scan()
    facts = con.sql(_CONTEXT_SQL).to_arrow_table()
    sig = SignatureSpec(("card_scheme","account_type","merchant_category_code","capture_delay",
                         "is_credit","aci","domestic"),context=("volume","risk"),measures=("euros",),
                        business_id="psp_reference",scope="annual-input/natural-month/empty-wildcard")
    subset = (1 << len(_ATOMS))-1
    with ColumnarIndex(facts, con=con) as index:
        checked = adaptive_witness_verify("PREDICATE",index,targets,sig,_ATOMS,[subset],target_id="ID")
        ensure(checked.status=="PASS","signature verification incomplete")
        result = checked.result[subset]
        stats = [index.rows,result.groups.count,result.total,result.zero,result.multi]
        ensure(stats == [138236,1173,137433,56464,42061],f"signature mismatch {stats}")
        counts = result.occurrence_counts()
        ensure((int(counts.sum()),int((counts==0).sum()),int((counts>1).sum()))==tuple(stats[2:]),
               "occurrence distribution mismatch")
        if differential:
            _compare_occurrences(facts,targets,result,con)
        else:
            ensure(result.restore().num_rows==result.total,"target multiplicity changed")
        return dict(zip(("facts","signatures","pairs","zero","multi"),stats),
                    plan=checked.plan, histogram=result.histogram, differential=differential)


def _compare_occurrences(facts, targets, result, con):
    con.register("raw_x",facts.append_column("__rid",pa.array(np.arange(facts.num_rows))))
    con.register("raw_y",targets.append_column("__tid",pa.array(np.arange(targets.num_rows))))
    con.register("restored",result.restore())
    predicate = " AND ".join(f"({x})" for x in _ATOMS)
    diff = con.execute(f"""WITH original AS MATERIALIZED (
         SELECT x.__rid,y.__tid,x.psp_reference,y.ID FROM raw_x x JOIN raw_y y ON {predicate}),
         expanded AS (SELECT __rid,__tid,__source_id,__target_id FROM restored)
         SELECT count(*) FROM ((FROM original EXCEPT ALL FROM expanded)
                                UNION ALL (FROM expanded EXCEPT ALL FROM original))""").fetchall()[0][0]
    ensure(diff==0,f"mismatched occurrence pairs {diff}")
