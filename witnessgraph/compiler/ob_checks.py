"""Structural checks and independent DuckDB behavioral checks for the supported projection."""
from graphlib import TopologicalSorter
from functools import cache
import duckdb
import json
from pathlib import PurePosixPath
import re

from ..runtime.gates import require
from ..v16_flags import enabled


def quote(s):
    return '"' + s.replace('"', '""') + '"'


@cache
def _reserved():
    # Some type/function keywords (e.g. LEFT) are also illegal as qualifiers.
    # Probe their grammar once, keeping permissible names such as MAP bare.
    with duckdb.connect(config={"enable_external_access":False,"threads":1}) as db:
        rows = db.execute("SELECT keyword_name, keyword_category FROM duckdb_keywords()").fetchall()
        keywords = {"user","current_user"}
        for name,category in rows:
            if category=="reserved":
                keywords.add(name)
            elif category=="type_function":
                try:
                    db.extract_statements(f"SELECT {name}.col")
                except duckdb.ParserException:
                    keywords.add(name)
        return frozenset(keywords)


def metric_ref(table, column):
    def ident(name):
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",name) and name.casefold() not in _reserved():
            return name
        return quote(name)
    return ident(table)+"."+ident(column)


def _eob(obj):
    values = [x["data"] for x in obj.get("custom_extensions", ()) if x["vendor_name"] == "EOB"]
    require(len(values) <= 1 and all(isinstance(x, str) for x in values), "expected one merged EOB JSON string")
    data = json.loads(values[0]) if values else {}
    require(isinstance(data, dict), "extension must encode an object")
    return data


def _walk(x):
    if isinstance(x, dict):
        if "custom_extensions" in x:
            _eob(x)
        yield x
        for item in x.values():
            yield from _walk(item)
    elif isinstance(x, list):
        for item in x:
            yield from _walk(item)


def _sql(sql):
    require(isinstance(sql, str) and sql.strip(), "empty SQL expression")
    plain = re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "", sql)
    require(not re.search(r";|--|/\*|\b(?:SELECT|COPY|ATTACH|INSTALL|LOAD|PRAGMA)\b|"
                          r"\b(?:read_\w+|glob|query|\w+_scan)\s*\(", plain, re.I), "invalid SQL expression")
    return sql


def _source_dependencies(datasets):
    """Inspect SQL syntax only. No statement or table function runs during binding."""
    raw = {_eob(d)["raw"]["table"] for d in datasets}
    graph = {d["name"]:set() for d in datasets}
    queries = []
    for ds in datasets:
        table = _eob(ds)["raw"]["table"]
        if ds["source"] not in (table, "raw."+table, "raw."+quote(table)):
            queries.append(ds)
    if not queries:
        return
    with duckdb.connect(config={"enable_external_access":False,"threads":1}) as db:
        for ds in queries:
            parsed = json.loads(db.execute("SELECT json_serialize_sql(?)",[ds["source"]]).fetchall()[0][0])
            require(not parsed["error"] and len(parsed["statements"])==1, "expected one query source")
            nodes = list(_walk(parsed))
            ctes = {x["key"] for n in nodes for x in n.get("cte_map",{}).get("map",())}
            for node in nodes:
                kind = node.get("type")
                require(kind != "TABLE_FUNCTION", "external source outside the manifest")
                if kind != "BASE_TABLE":
                    continue
                schema, name = node["schema_name"], node["table_name"]
                if not schema and name in ctes or schema in ("","raw") and name in raw:
                    continue
                require(schema in ("","core") and name in graph, "unregistered query input")
                graph[ds["name"]].add(name)
    depth = {}
    for name in TopologicalSorter(graph).static_order():
        depth[name] = 1+max((depth[d] for d in graph[name]),default=0)
        require(depth[name]<=4,"reader dependency depth exceeds four passes")


def check_documents(doc, datatypes):
    sm, on, mp = (doc[k] for k in ("semantic_model", "ontology", "mapping"))
    require(all(x.get("version") == "0.2.0.dev0" and x.get("name") for x in doc.values()), "version/name")
    require(sm["datasets"] and on["ontology"] and mp["concept_mappings"], "empty target")
    require(mp["ontology_ref"]["name"] == on["name"] and mp["semantic_model_ref"]["name"] == sm["name"],
            "unbound model reference")
    for _ in _walk(doc):
        pass
    tables, fields = set(), {}
    for ds in sm["datasets"]:
        name = ds["name"]
        ext = _eob(ds)
        raw = ext["raw"]
        parse = ext.get("parse", {})
        table = raw["table"]
        require(table and table.casefold() not in tables and name not in fields, "duplicate table")
        tables.add(table.casefold())
        require(raw.get("path") and "files" not in raw and "paths" not in raw, "expected exact raw.path")
        require(not parse.get("ignore_errors") and ds["source"] and ds["fields"], "unsafe or empty dataset")
        fields[name] = {f["name"] for f in ds["fields"]}
        require(len(fields[name]) == len(ds["fields"]), "duplicate column")
        for f in ds["fields"]:
            require(f["datatype"] in datatypes and f["expression"]["dialects"], "invalid field")
            for dialect in f["expression"]["dialects"]:
                _sql(dialect["expression"])
        for key in [ds.get("primary_key", []), *ds.get("unique_keys", []), ext.get("grain", [])]:
            require(isinstance(key, list) and set(key) <= fields[name] and len(key) == len(set(key)), "invalid key")
        require(isinstance(ext.get("grain_unique",False),bool),"invalid grain uniqueness")
        if ext.get("grain_unique"):
            require(ext.get("grain"), "missing grain")
    _source_dependencies(sm["datasets"])
    refs = {f"{name}.{f}" for name, names in fields.items() for f in names}
    concepts = {c["concept"]: c for c in on["ontology"]}
    require(len(concepts) == len(on["ontology"]), "duplicate concept")
    tuple(TopologicalSorter({k: c.get("extends", ()) for k,c in concepts.items()}).static_order())
    rels = {}
    for name, c in concepts.items():
        require(set(c.get("extends", ())) <= concepts.keys(), "missing ancestor")
        for r in c.get("relationships", ()):
            names = [name, *(x.get("name", x["concept"]) for x in r["roles"])]
            require(len(set(names)) == len(names), "ambiguous relationship roles")
            rels[f"{name}.{r['name']}"] = set(names)
        for sql in c.get("requires", ()):
            require(c["type"] == "ValueType" and re.search(r"\bvalue\b", _sql(sql), re.I), "invalid requires")
            flat = re.sub(r'[\s()"]', "", sql.lower())
            if enabled("mb"):
                require(flat not in ("notvalueisnull","valuenotnull","valueisdistinctfromnull"), "trivial requires")
            require(flat not in ("valueisnotnull", "value<>''", "value!=''", "lengthvalue>0",
                                 "true", "1=1", "value=value"), "trivial requires")
    conditions = _eob(mp).get("conditional_mappings", ())
    by_concept = {}
    for cm in mp["concept_mappings"]:
        require(cm["concept"] in concepts,"unknown mapping concept")
        if conditions and concepts[cm["concept"]].get("identify_by"):
            by_concept[cm["concept"]] = cm
    for node in _walk(mp["concept_mappings"]):
        if "expression" in node:
            require(node["expression"] in refs, "expected plain dataset.field")
    if enabled("ma"):
        _check_identities(sm,concepts,mp)
    populations = _eob(mp).get("guarded_populations",{}) if enabled("mc") else {}
    pending = set(populations)
    for cm in conditions:
        target = cm["target"]
        require(target in rels or target in concepts, "unknown conditional target")
        require(cm.get("when") and cm.get("roles") and set(cm["roles"].values()) <= refs, "invalid conditional")
        if target in rels:
            require(set(cm["roles"]) == rels[target], "incomplete roles")
        subject = target.rsplit(".",1)[0] if target in rels else target
        if keys := concepts[subject].get("identify_by"):
            refs_by_role = [subject] if len(keys)==1 else keys
            require(set(refs_by_role)<=cm["roles"].keys(),"incomplete conditional identity")
            expected = [(k,cm["roles"][r]) for k,r in zip(keys,refs_by_role)]
            owner = subject
            if enabled("mc") and target in concepts and concepts[target].get("extends"):
                require(subject not in by_concept,"unconditional guarded subject")
                require(target in pending,"missing or duplicate conditional subject")
                pending.remove(target)
                info = populations[target]
                owner = info["parent"]
                require(concepts[target]["extends"]==[owner] and concepts[owner].get("identify_by")==keys
                        and type(info["rows"]) is int and info["rows"]>0,"invalid conditional subject")
                scope = {v.split(".")[0] for v in cm["roles"].values()}
                require(len(scope)==1 and set(refs_by_role)==cm["roles"].keys()
                        and {v.split(".")[0] for v in _references(cm["when"])}==scope,
                        "conditional subject outside population")
                require({v.split(".")[0] for v in _references(_sql(info["discriminator"]))}==scope,
                        "conditional discriminator outside population")
                for item in info["payload"]:
                    ref = item["object_mapping"]["expression"]
                    require(ref in refs and ref.split(".")[0] in scope
                            and target+"."+item["relationship"] in rels,"invalid conditional payload")
            require(any([(m["relationship"],m.get("expression")) for m in obj.get("referent_mappings",())]
                        == expected for obj in by_concept.get(owner,{}).get("object_mappings",())),
                    "conditional subject differs from concept mapping")
        require(_references(_sql(cm["when"]))<=refs,"unknown conditional field")
    require(not pending,"missing conditional subject")
    for metric in sm.get("metrics", ()):
        sql = _ansi(metric)
        require(re.search(r"\b(?:count|sum|min|max|avg|median|stddev|variance|quantile_cont)\s*\(", sql, re.I),
                "metric needs an aggregate")
        columns = _references(sql)
        require(columns and columns <= refs, "metric requires bound dataset fields")
    for r in sm.get("relationships", ()):
        a, b = r["from_columns"], r["to_columns"]
        require(a and len(a) == len(b) and set(a) <= fields[r["from"]] and set(b) <= fields[r["to"]],
                "invalid composite join")
        require(r["from"] != r["to"] or a != b, "identity join masquerading as a reference")
        ext = _eob(r)
        require(ext.get("cardinality") in ("one_to_one","one_to_many","many_to_one","many_to_many"), "cardinality")
        require(ext.get("join_type") in ("equi", "non_equi"), "invalid join type")
        if "source_filter" in ext:
            predicate = _sql(ext["source_filter"])
            source = {r["from"]+"."+c for c in fields[r["from"]]}
            require(ext["join_type"]=="non_equi" and _sql(ext.get("condition")).endswith(f" AND ({predicate})")
                    and set() < _references(predicate) <= source,"invalid join source filter")
        if ext["join_type"] == "non_equi":
            condition = _sql(ext.get("condition"))
            for l, u in zip(a, b):
                lhs = re.escape(f"{r['from']}.{l}")
                rhs = re.escape(f"{r['to']}.{u}")
                text = re.sub(r"'(?:[^']|'')*'", "", condition).replace('"',"")
                require(re.search(rf"\b(?:{lhs}\s*=\s*{rhs}|{rhs}\s*=\s*{lhs})\b",text),
                        "incomplete non-equi predicate")


def _ansi(obj):
    options = obj["expression"]["dialects"]
    return _sql(next((d["expression"] for d in options if d["dialect"] == "ANSI_SQL"), options[0]["expression"]))


def _references(sql):
    return {f"{_ident(m[1])}.{_ident(m[2])}" for m in _QUALIFIED.finditer(sql) if m[1]}


def _from(sources, model):
    """Use declared join paths when a conditional role or an aggregate spans datasets."""
    first = min(sources)
    terms,seen = ["core."+quote(first)],{first}
    while sources-seen:
        # Breadth first across declared edges, retaining intermediate tables on a shortest path.
        frontier = {name:[] for name in seen}
        visited = seen.copy()
        while not sources.intersection(frontier.keys()-seen):
            paths = {}
            for r in model.get("relationships",()):
                a,b = r["from"],r["to"]
                for left,right in ((a,b),(b,a)):
                    if left in frontier and right not in visited:
                        paths.setdefault(right,[]).append(frontier[left]+[(right,r)])
            require(paths,"missing relationship path")
            frontier = {k:v[0] for k,v in paths.items()}
            visited.update(frontier)
        end = min(sources.intersection(frontier))
        require(len(paths[end])==1,"ambiguous relationship path")
        for name,rel in frontier[end]:
            predicate = _eob(rel).get("condition") or " AND ".join(
                f"{quote(rel['from'])}.{quote(l)} = {quote(rel['to'])}.{quote(r)}"
                for l,r in zip(rel["from_columns"],rel["to_columns"]))
            terms.append(f"JOIN core.{quote(name)} ON {predicate}")
            seen.add(name)
    return " ".join(terms)


_IDENTIFIER = r'("(?:[^"]|"")+"|[A-Za-z_]\w*)'
_QUALIFIED = re.compile(rf"""'(?:[^']|'')*'|(?<!\w){_IDENTIFIER}\s*\.\s*{_IDENTIFIER}""")


def _ident(token):
    return token[1:-1].replace('""','"') if token.startswith('"') else token


def _quoted_metric(sql):
    def qualified(m):
        return quote(_ident(m[1]))+"."+quote(_ident(m[2])) if m[1] else m[0]
    return _QUALIFIED.sub(qualified,sql)


def _aliases(sql,rel):
    left,right = rel["from"],rel["to"]
    def qualify(m):
        if not m[1]:
            return m[0]
        table,col = _ident(m[1]),_ident(m[2])
        if table not in (left,right):
            return m[0]
        if left==right:
            a,b = col in rel["from_columns"],col in rel["to_columns"]
            if a==b:
                # Each generated equality has a subject on the left and a target on the right.
                alias = "r" if sql[:m.start()].rstrip().endswith("=") else "l"
            else:
                alias = "l" if a else "r"
        else:
            alias = "l" if table==left else "r"
        return alias+"."+quote(col)
    return _QUALIFIED.sub(qualify,sql)


def _scalar(con, sql):
    return con.execute(sql).fetchall()[0][0]


def _assert_unique(con, table, columns, nulls):
    names = ",".join(map(quote, columns))
    nonnull = " AND ".join(quote(n) + " IS NOT NULL" for n in columns)
    n,valid,distinct = con.execute(f"""SELECT count(*),count(*) FILTER (WHERE {nonnull}),
                 count(DISTINCT row({names})) FILTER (WHERE {nonnull}) FROM {table}""").fetchall()[0]
    require(nulls or n and n==valid,"empty or NULL key")
    require(valid==distinct,"key not unique")


def _check_requires(con, on, mp, samples, domains=None):
    # A semantic compiler passes a registry even when it certifies no predicates.
    strict = domains is not None
    domains = domains or {}
    concepts = {c["concept"]: c for c in on["ontology"]}
    bound = set()
    for cm in mp["concept_mappings"]:
        todo, seen = [cm["concept"]], set()
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            concept = concepts[name]
            todo.extend(concept.get("extends", ()))
            for sql in concept.get("requires", ()):
                for obj in cm.get("object_mappings", ()):
                    ds, col = obj["expression"].split(".")
                    source = f"(SELECT {quote(col)} AS value FROM core.{quote(ds)})"
                    query = f"SELECT ({sql}) AS ok FROM {source}"
                    require(con.execute("DESCRIBE " + query).fetchall()[0][1] == "BOOLEAN", "non-boolean requires")
                    bad = _scalar(con, f"SELECT count(*) FROM {source} WHERE value IS NOT NULL AND ({sql}) IS NOT TRUE")
                    require(bad == 0, f"requires violated by {bad} records")
                    if (name,sql) in domains:
                        from ..verify.domains import separates
                        require(_scalar(con,f"SELECT count(value) FROM {source}")>0, "empty domain witness")
                        require(separates(con,sql,*domains[name,sql]),"domain fixture mismatch")
                    elif strict:
                        raise ValueError("missing domain fixtures")
                    elif samples:
                        fixtures = samples.get((name,sql),samples.get(name))
                        require(fixtures and len(fixtures)==2,"missing positive/negative requires fixtures")
                        dtype = con.execute(f"DESCRIBE SELECT value FROM {source}").fetchall()[0][1]
                        for value,expected in zip(fixtures,(True,False)):
                            fixture = f"SELECT ({sql}) FROM (SELECT CAST(? AS {dtype}) AS value)"
                            actual = con.execute(fixture,[value]).fetchall()[0][0]
                            require(actual is expected,"requires fixture mismatch")
                    bound.add((name, sql))
    require(bound == {(name, sql) for name, c in concepts.items() for sql in c.get("requires", ())},
            "unbound requires")
    require(domains.keys()<=bound,"missing domain requires")
    return len(bound)


class PrefixMismatch(ValueError):
    """An otherwise valid reader did not reproduce its certified input."""


def check_multiset(con, native, target):
    # Signed multiplicities implement BOTH bag differences in one grouping.
    # Use ordinal aliases so that no physical heading can collide with the sign.
    cols = con.execute("DESCRIBE SELECT * FROM "+native).fetchall()
    other = con.execute("DESCRIBE SELECT * FROM "+target).fetchall()
    if [c[1] for c in cols]!=[c[1] for c in other]:
        return False
    keys = ",".join(f"k{i}" for i in range(len(cols)))
    query = f"""SELECT 1 FROM (
        SELECT *,1 AS delta FROM {native}
        UNION ALL SELECT *,-1 FROM {target}
    ) AS bag({keys},weight) GROUP BY {keys} HAVING sum(weight)<>0 LIMIT 1"""
    return not con.execute(query).fetchall()


def _check_layout(con,name,ext,binding,n):
    plan = ext["logical_layout"]
    raw,core = "raw."+quote(ext["raw"]["table"]),"core."+quote(name)
    t, = binding.members
    size = _scalar(con,f"SELECT count(*) FROM {raw}")
    if plan["kind"]=="TRANSPOSE":
        require(size==t.rows+1 and n==len(t.headers)-1,"transpose dimensions changed")
        attrs = plan["attributes"]
        # Each attribute is selected exactly once. Compare all coordinates
        # including the original header of this bounded matrix.
        data = con.execute(f"SELECT * FROM {raw}").fetchall()
        by_name = {r[0]:r[1:] for r in data}
        require(len(by_name)==size and set(by_name)==set(attrs),"missing or duplicate attribute")
        require(list(by_name[attrs[0]])==plan["keys"],"transposed keys changed")
        rows = con.execute(f"SELECT * FROM {core} ORDER BY {len(attrs)+1}").fetchall()
        require(all(row==tuple(by_name[a][i] for a in attrs)+(i+1,) for i,row in enumerate(rows)),
                "transpose coordinate mismatch")
        return dict(rows=n,cells=n*len(attrs),raw_rows=size)
    parent = "core."+quote(ext["physical_dataset"])
    positions = [item[0] for item in plan["groups"]]
    require(n==t.rows*len(positions),"period multiplicity changed")
    columns = [h.safe for h in t.headers]
    keep = [quote(c) for i,c in enumerate(columns) if i not in positions]
    occupied = {c[0].casefold() for c in con.execute("DESCRIBE "+parent).fetchall()}
    row = "__wg_rn"
    while row in occupied:
        row += "_"
    numbered = f"WITH numbered AS MATERIALIZED (SELECT *,row_number() OVER () AS {quote(row)} FROM {parent}) "
    expected = []
    for label,i in zip(plan["label_text"],positions,strict=True):
        literal = "'"+label.replace("'","''")+"'"
        projection = [literal,str(i),quote(columns[i]),quote(row),*keep]
        expected.append(f"SELECT {','.join(projection)} FROM numbered")
    require(check_multiset(con,"("+numbered+" UNION ALL ".join(expected)+")",core),"period cells changed")
    value = con.execute("DESCRIBE "+core).fetchall()[2][0]
    blanks = _scalar(con,f"SELECT count(*) FROM {core} WHERE CAST({quote(value)} AS VARCHAR)=''")
    return dict(rows=n,periods=len(positions),blanks=blanks,raw_rows=size)


def check_metrics(model,checks):
    from ..canonical import canonical_json
    pending = set(checks)
    for metric in model.get("metrics",()):
        name = metric["name"]
        if name in checks or "analytical_contract" in _eob(metric):
            require(name in pending and checks[name][0]==canonical_json(metric),"metric contract changed")
            pending.remove(name)
    require(not pending,"missing metric contract")


def check_execution(con, doc, bindings, official, samples, prefixes=None, domains=None, metric_checks=None):
    sm, on, mp = (doc[k] for k in ("semantic_model", "ontology", "mapping"))
    rows, verified = {}, set()
    prefix_rows,layouts,grains = {},{},{}
    def unique(table,cols,nulls):
        key = table,tuple(sorted(cols))
        if (key,False) not in verified and (key,nulls) not in verified:
            _assert_unique(con,table,cols,nulls)
            verified.add((key,nulls))

    for ds in sm["datasets"]:
        name = ds["name"]
        table = "core." + quote(name)
        binding = bindings[name]
        cols = [r[0] for r in con.execute("DESCRIBE " + table).fetchall()]
        require(cols == [f["name"] for f in ds["fields"]], "field projection changed")
        n = _scalar(con, "SELECT count(*) FROM " + table)
        rows[name] = n
        if name in (prefixes or {}):
            physical = table
            if enabled("ma") and len(cols)>len(binding.anchors):
                anchors = ",".join(quote(a.internal_safe_name) for a in binding.anchors)
                physical = f"(SELECT {anchors} FROM {table})"
            if n!=binding.members[0].rows or not check_multiset(con,prefixes[name],physical):
                raise PrefixMismatch(name)
            prefix_rows[name] = n
        ext = _eob(ds)
        if ext.get("logical_layout"):
            layouts[name] = _check_layout(con,name,ext,binding,n)
            count = layouts[name]["raw_rows"]-1 if ext["logical_layout"]["kind"]=="TRANSPOSE" else rows[ext["physical_dataset"]]
            actual = {binding.members[0].source.path:count}
        elif len(binding.members) > 1:
            paths = {PurePosixPath(k).name: k for k in binding.contributions}
            require(len(paths)==len(binding.members),"ambiguous member basename")
            actual = dict.fromkeys(paths.values(),0)
            actual.update({paths[f]:size for f,size in con.execute(
                f"SELECT source_file,count(*) FROM base.{quote(name)} GROUP BY source_file").fetchall()})
        else:
            actual = {binding.members[0].source.path: n}
        binding.verify(official.root, official.resolve, actual)
        if name not in layouts:
            require(n == sum(actual.values()), "projected row count mismatch")
        if ds.get("primary_key"):
            unique(table, ds["primary_key"], False)
        if ext.get("grain_unique"):
            unique(table, ext["grain"], False)
            grains[name] = ext["grain"]
        for key in ds.get("unique_keys", ()):
            unique(table, key, True)
    matches = {}
    for r in sm.get("relationships", ()):
        left, right = r["from"], r["to"]
        ext = _eob(r)
        pred = ext.get("condition") or " AND ".join(
            f"l.{quote(a)}=r.{quote(b)}" for a, b in zip(r["from_columns"], r["to_columns"]))
        if ext.get("condition"):
            pred = _aliases(pred,r)
        sql = f"SELECT count(*) FROM core.{quote(left)} l JOIN core.{quote(right)} r ON {pred}"
        matches[r["name"]] = _scalar(con, sql)
        scoped = ext.get("reference_kind") in ("PARTIAL_REF","NULLABLE_LOOKUP") and "coverage" in ext
        if scoped or "source_nulls" in ext:
            present = " AND ".join(quote(c)+" IS NOT NULL" for c in r["from_columns"])
            where = " WHERE "+ext["source_filter"] if "source_filter" in ext else ""
            size,total = con.execute(f"SELECT count(*),count(*) FILTER (WHERE {present}) "
                                     f"FROM core.{quote(left)}{where}").fetchone()
            if "source_nulls" in ext:
                require(size-total==ext["source_nulls"],"nullable source scope changed")
        if "target_nulls" in ext:
            present = " AND ".join(quote(c)+" IS NOT NULL" for c in r["to_columns"])
            nonnull = _scalar(con,f"SELECT count(*) FROM core.{quote(right)} WHERE {present}")
            require(rows[right]-nonnull==ext["target_nulls"],"nullable lookup scope changed")
        if scoped:
            matched = matches[r["name"]]
            if ext["reference_kind"]=="NULLABLE_LOOKUP":
                require("source_nulls" in ext and "target_nulls" in ext,"missing nullable lookup scope")
            require(total and total-matched==ext.get("orphans") and matched/total==ext["coverage"],
                    "partial reference coverage changed during projection")
        for ds, cols, card in zip((left,right), (r["from_columns"],r["to_columns"]), ext["cardinality"].split("_to_")):
            if card == "one" and ext["join_type"] == "equi":
                unique("core." + quote(ds), cols, True)
    if enabled("ma"):
        _replay_identities(con,sm,rows)
    conditions, metrics, batches = [], {}, {}
    for cm in _eob(mp).get("conditional_mappings", ()):
        cond = _sql(cm["when"])
        sources = frozenset(c.split(".")[0] for c in set(cm["roles"].values()) | _references(cond))
        batches.setdefault(sources,[]).append((len(conditions),cond))
        conditions.append(None)
    for sources,batch in batches.items():
        scope = _from(sources, sm)
        exprs = ",".join(f"({cond})" for _,cond in batch)
        types = con.execute(f"DESCRIBE SELECT {exprs} FROM {scope}").fetchall()
        require(all(t[1]=="BOOLEAN" for t in types), "non-boolean condition")
        counts = ",".join(f"count(*) FILTER (WHERE {cond})" for _,cond in batch)
        row = con.execute(f"SELECT {counts} FROM {scope}").fetchone()
        for (i,_),count in zip(batch,row,strict=True):
            conditions[i] = count
    if enabled("mc"):
        ext = _eob(mp)
        for cm,count in zip(ext.get("conditional_mappings",()),conditions,strict=True):
            pop = ext.get("guarded_populations",{}).get(cm["target"])
            if pop:
                require(count==pop["rows"]>0,"filtered population changed")
                cols = [x.split(".") for x in cm["roles"].values()]
                table = "core."+quote(cols[0][0])
                unique(table,[c for _,c in cols],False)
                guard,reference = _sql(cm["when"]),_sql(pop["discriminator"])
                if guard!=reference:
                    diff = _scalar(con,f"SELECT count(*) FROM {table} WHERE "
                                   f"(({guard}) IS TRUE)<>(({reference}) IS TRUE)")
                    require(not diff,"conditional population differs from discriminator")
    for metric in sm.get("metrics", ()):
        expr = _ansi(metric)
        scope = _from({s.split(".")[0] for s in _references(expr)}, sm)
        # Both forms must bind and return the same value (including SQL NULL).
        # A single query also avoids a second scan for large aggregate inputs.
        quoted = _quoted_metric(expr)
        check = (metric_checks or {}).get(metric["name"])
        extra = ""
        if check:
            _,name,proof = check
            require(scope=="core."+quote(name),"metric contract crossed a join")
            if proof.op!="COUNT_IF":
                column = _eob(metric)["analytical_contract"]["column"]
                extra = f", COUNT({metric_ref(name,column)})"
        sql = f"SELECT ({expr}), ({expr}) IS NOT DISTINCT FROM ({quoted}){extra} FROM {scope}"
        value,equivalent,*present = con.execute(sql).fetchone()
        require(equivalent, "metric changed under identifier quoting")
        if check:
            proof.verify(rows[name],present[0] if present else value,value)
        metrics[metric["name"]] = value
    return dict(rows=rows, verified_grains=grains, eof_equivalent=prefix_rows, layouts=layouts, matches=matches, requires=_check_requires(con, on, mp, samples, domains),
                conditional_rows=conditions, metrics=metrics)


def _check_identities(sm, concepts, mp):
    datasets = {d["name"]:_eob(d) for d in sm["datasets"]}
    if not any(e.keys() & {"member_key","occurrence_key","key_translations","participant_paths"}
               for e in datasets.values()):
        return
    relations = {r["name"]:r for r in sm.get("relationships",())}
    members, occurrences, links = {},set(),{}
    identities = {}
    edges = []

    def identity(obj, concept):
        refs = obj.get("referent_mappings",())
        require([r["relationship"] for r in refs]==concept.get("identify_by") and refs,
                "mapping differs from ordered identity")
        sources = {r["expression"].split(".")[0] for r in refs}
        require(len(sources)==1,"identity spans multiple occurrences")
        return sources.pop(),tuple(r["expression"].split(".")[1] for r in refs)

    for cm in mp["concept_mappings"]:
        concept = concepts[cm["concept"]]
        if concept["type"]!="EntityType" or not concept.get("identify_by"):
            continue
        roles = {r["name"]:r for r in concept["relationships"]}
        require(set(concept["identify_by"])<=roles.keys(),"unknown identity role")
        for obj in cm["object_mappings"]:
            source,cols = identity(obj,concept)
            ext = datasets[source]
            identities.setdefault(cm["concept"],set()).add((source,cols))
            if ext.get("occurrence_key") in cols:
                require(cols==(ext["occurrence_key"],),"mixed occurrence identity")
                occurrences.add(source)
            if len(cm["object_mappings"])>1:
                expected = ext.get("member_subjects",{}).get(cm["concept"])
                require(expected and cols==(ext.get("member_namespaces",{}).get(source),*expected),
                        "missing member namespace")
                group = members.setdefault(cm["concept"],set())
                require(source not in group,"duplicate member mapping")
                group.add(source)
        for link in cm.get("link_mappings",()):
            source,subject_cols = identity(link["object_mapping"],concept)
            if cm["concept"] in members:
                require(link["object_mapping"] in cm["object_mappings"],"unknown member subject")
            for child in link["children"]:
                obj = child["object_mapping"]
                name = obj["concept"]
                role = roles.get(child["relationship"])
                require(role and name in concepts and any(r["concept"]==name for r in role["roles"]),
                        "redirected role target mismatch")
                if "referent_mappings" in obj:
                    dest,cols = identity(obj,concepts[name])
                    require(source==dest,"unbound link occurrence")
                    links[source,cols] = name
                    edges.append((source,cm["concept"],role["name"],subject_cols,name,cols))
                    require(datasets[source].get("occurrence_key") not in cols,"occurrence FK target")
                else:
                    require(obj["expression"].split(".")[0]==source,"cross-member attribute")
    for source,subject,role,subject_cols,name,cols in edges:
        require(all(datasets[t].get("identity_kind")!="occurrence" or keys!=(datasets[t]["occurrence_key"],)
                    for t,keys in identities.get(name,())),"occurrence FK target")
        if name in members:
            refs = datasets[source].get("member_namespaces",{})
            matches = [t for t in members[name] if refs.get(t)==cols[0]]
            require(len(matches)==1,"unbound target namespace")
            t, = matches
            if source==t:
                require((source,cols) in identities[name],"local identity mismatch")
            else:
                require(any(r["from"]==source and r["to"]==t and tuple(r["from_columns"])==cols[1:]
                            and r["to_columns"]==datasets[t]["member_subjects"][name]
                            for r in relations.values()),"unbound member reference")
    for name,group in members.items():
        for source in group:
            require(group==set(datasets[source]["family_members"]),"incomplete member mapping")
    for ds in sm["datasets"]:
        name = ds["name"]
        ext = datasets[name]
        fields = {f["name"] for f in ds["fields"]}
        if key:=ext.get("occurrence_key"):
            require(name in occurrences and ext["identity_kind"]=="occurrence","unmapped occurrence")
            require(all(key not in k for k in [ds.get("primary_key",()),ext.get("grain",()),
                                                *ds.get("unique_keys",())]),"occurrence in business grain")
            require(not any(r[side]==name and key in r[side+"_columns"] for r in relations.values()
                            for side in ("from","to")),"occurrence in physical reference")
        if ext.get("member_key"):
            require(any(name in group for group in members.values()),"unmapped family member")
            for subject in ext["member_subjects"]:
                require(name in members.get(subject,()),"missing member subject")
        for path in ext.get("participant_paths",()):
            require(any((source,subject,role,target)==(name,path["subject"],path["role"],path["target"])
                        and list(left)==path["left"] and list(right)==path["right"]
                        for source,subject,role,left,target,right in edges),"missing participant projection")
        for lookup in ext.get("key_translations",()):
            r = relations[lookup["relationship"]]
            cols = tuple(lookup["columns"])
            require(r["from"]==name and _eob(r)["join_type"]=="equi" and set(cols)<=fields
                    and (r["to"],tuple(lookup["canonical"])) in identities.get(links.get((name,cols)),())
                    and len(cols)==len(lookup["canonical"]),
                    "unbound translated reference")


def _replay_identities(con,sm,rows):
    """Check against materialized target data, independently of native frequency evidence."""
    relations = {r["name"]:r for r in sm.get("relationships",())}
    for ds in sm["datasets"]:
        name = ds["name"]
        ext = _eob(ds)
        table = "core."+quote(name)
        if ext.get("occurrence_key") and rows[name]:
            _assert_unique(con,table,[ext["occurrence_key"]],False)
        if ext.get("member_key"):
            _assert_unique(con,table,ext["member_key"],False)
        for namespace,col in ext.get("member_namespaces",{}).items():
            require(not con.execute(f"SELECT 1 FROM {table} WHERE {quote(col)} IS DISTINCT FROM ? LIMIT 1",
                                    [namespace]).fetchall(),"member namespace changed")
        for lookup in ext.get("key_translations",()):
            rel = relations[lookup["relationship"]]
            right = "core."+quote(rel["to"])
            keys = lookup["canonical"]
            _assert_unique(con,right,rel["to_columns"],True)
            _assert_unique(con,right,keys,False)
            # Compare each matched occurrence, including rows whose physical
            # headings shadow DuckDB's hidden rowid.
            def joined(cols,targets):
                pred = " AND ".join(f"l.{quote(x)}=r.{quote(y)}" for x,y in zip(cols,targets,strict=True))
                values = ",".join(f"r.{quote(y)}" for y in keys)
                witness = ",".join(f"l.{quote(x)}" for x in (*rel["from_columns"],*lookup["columns"]))
                return f"(SELECT {witness},{values} FROM {table} l JOIN {right} r ON {pred})"
            native = joined(rel["from_columns"],rel["to_columns"])
            compiled = joined(lookup["columns"],keys)
            require(check_multiset(con,native,compiled),"translated match bag changed")
