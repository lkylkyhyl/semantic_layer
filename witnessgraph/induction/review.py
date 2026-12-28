"""Second-pass evidence acquisition for unresolved structural decisions."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
import re

import pyarrow as pa
import pyarrow.compute as pc

from ..candidates.keys import identifier, tokens
from ..canonical import digest
from ..config import MAX_REVIEWS, REVIEW_KEYS, REVIEW_COVERAGE, REVIEW_CONTEXTS
from ..solver.factors import Factor, ZERO, score
from ..candidates.topology import missing_strings
from ..ir import Backbone, Completeness as C
from ..registry import _RANK
from .documents import _field_data
from .symbols import LocalSymbolRegistry
from .tasks import Task, _alternative, context, words

MAX_COMPARE_ROWS = 100_000
_DESCRIPTIONS = {"name","description","label","caption","title"}


def _affirmative(clause):
    """Examples, negation and alternative declarations cannot resolve a tie."""
    return (clause.classification!="EXAMPLE" and
            not re.search(r"\b(?:not|never|no|neither|without|either|or|may|might|possibly|if|unless)\b",
                          clause.text,re.I))


def _column(rel, name):
    return _field_data(rel, rel.fields[name])


def _matching_attributes(left, right, x, y):
    """A second, non-key attribute must agree under the candidate join."""
    def descriptions(rel, key):
        for c in rel.columns:
            parts = tokens(c)
            if c!=key and c not in rel.synthetic and parts and parts[-1] in _DESCRIPTIONS:
                yield c, parts
    for a,src in descriptions(left,x):
        for b,dst in descriptions(right,y):
            if (src==dst or src[:-1]==dst[:-1] or
                    (src[:-1]==tokens(x)[:-1] and (len(dst)==1 or dst[:-1]==tokens(y)[:-1]))):
                yield a,b


def _corroboration(left, right, j, *, graded=False):
    if (len(j.pairs)!=1 or not j.target_unique or j.matched_distinct<3
            or j.left_layout or j.right_layout
            or j.pairs[0][0] not in left.fields or j.pairs[0][1] not in right.fields
            or sum(t.rows for rel in (left,right) for t in rel.members)>MAX_COMPARE_ROWS):
        return
    x,y = j.pairs[0]
    indices = None
    for a,b in _matching_attributes(left,right,x,y):
        lhs,rhs = _column(left,a),_column(right,b)
        if not ((pa.types.is_string(lhs.type) or pa.types.is_large_string(lhs.type)) and lhs.type==rhs.type):
            continue
        if indices is None:
            src,dst = _column(left,x),_column(right,y)
            if src.type!=dst.type:
                return
            indices = pc.index_in(src,value_set=dst,skip_nulls=True)
        rhs = pc.take(rhs,indices)
        ok = pc.invert(pc.or_(missing_strings(lhs),missing_strings(rhs)))
        n = pc.sum(ok).as_py() or 0
        if graded:
            usable = pc.filter(src,ok)
            distinct = pc.count_distinct(usable).as_py()
            required = 1 if j.matched_distinct<REVIEW_KEYS[1] else REVIEW_COVERAGE
            if (distinct<REVIEW_KEYS[0] or distinct<required*j.matched_distinct or
                    n<required*(j.stats.left_rows-j.stats.zero)):
                continue
            # Missing descriptions may reduce coverage but may never hide an
            # FD conflict on a different occurrence of the same key.
            present = pc.and_(pc.is_valid(src),pc.invert(missing_strings(lhs)))
            bag = pa.table({"k":pc.filter(src,present),"v":pc.filter(lhs,present)})
            grouped = bag.group_by("k").aggregate([("v","count_distinct")])
            if pc.max(grouped.column(1)).as_py()!=1:
                continue
        elif n<3 or n*10 < 9*(j.stats.left_rows-j.stats.zero):
            continue
        if (pc.count_distinct(pc.filter(lhs,ok)).as_py()<3
                or pc.count_distinct(pc.filter(src,ok)).as_py()<3):
            continue
        matches = pc.sum(pc.filter(pc.equal(lhs,rhs),ok)).as_py()
        yield a,b,matches,n


def _join_evidence(relations, choice, candidates, docs, *, graded=False, trace=None):
    """Demand a unique role-specific document or a tested rival disagreement."""
    if not all(k in choice.values for k in candidates):
        return
    left = relations[choice.owner]
    rivals = [choice.values[v] for v in candidates]
    if any(j.kind=="UNVERIFIED" or j.range_collision or j.left_layout or j.right_layout or j.guard for j in rivals):
        return
    citations, checks = {},{}
    for j in rivals:
        right = relations[j.right]
        if docs:
            for x,y in j.pairs:
                if x not in left.fields:
                    continue
                for clause,ev in docs.by_field[left.fields[x].id]:
                    explicit = r"\b(?:references?|foreign key (?:to|of)|points to) "+re.escape(words(right.name))
                    if _affirmative(clause) and re.search(explicit+r"\b", words(clause.text)):
                        citations[j.id] = ev
        if not graded and left.context.completeness!=C.SAMPLE:
            continue
        for a,b,m,n in _corroboration(left,right,j,graded=True):
            if trace is not None:
                trace.comparisons.append(dict(rival=j.id,source=a,target=b,matched=m,comparable=n))
            group = checks.setdefault(a,{})
            # A rival is refuted only when every comparable description disagrees.
            if j.id not in group or m==n:
                group[j.id] = (b,m,n)
    proposed = dict(citations)
    for field,rows in checks.items():
        if rows.keys()!=set(candidates):
            continue
        good = [k for k,(_,m,n) in rows.items() if m==n]
        if len(good)!=1:
            continue
        anchors = [left.fields[field].id]
        observations = []
        contexts = [left.context]
        for j in rivals:
            right = relations[j.right]
            b,m,n = rows[j.id]
            anchors.append(right.fields[b].id)
            contexts.append(right.context)
            observations.append((right.name,j.pairs,b,m,n))
        level = min((c.completeness for c in contexts),key=_RANK.get)
        ctx = replace(left.context,completeness=level)
        proposed[good[0]] = ctx.evidence("JOIN_ATTRIBUTE_AGREEMENT",
            dict(source=left.name,field=field,comparisons=observations),anchors=tuple(anchors))
    if len(proposed)==1:
        return next(iter(proposed.items()))


def _document_identity(rel, choice, docs):
    candidates = {}
    for value,key in choice.values.items():
        if key and key.valid and len(key.columns)==1 and key.columns[0] in rel.fields:
            field = rel.fields[key.columns[0]]
            for clause,ev in docs.by_field[field.id]:
                if (_affirmative(clause) and
                        re.search(r"\b(?:primary key|business identifier|uniquely identifies)\b",words(clause.text))):
                    candidates[value] = ev
    if len(candidates)==1:
        return next(iter(candidates.items()))


def _inheritance(pool, relations, key, solution):
    link, = pool.topology[key]
    j = pool.choices[link].values[solution.assignment[link]]
    if not j or not j.declared or j.kind!="STRICT_FK":
        return
    child,parent = relations[j.left],relations[j.right]
    from ..v16_flags import enabled
    if enabled("mc"):
        from ..candidates.types import participant_role
        if not participant_role(child,parent) or not j.target_unique or j.stats.nulls:
            return
    if not set(child.columns)-set(parent.columns) or j.matched_distinct>=j.target_ndv:
        return
    for a,b,m,n in _corroboration(child,parent,j):
        if m==n:
            ctx = min((child.context,parent.context),key=lambda c:_RANK[c.completeness])
            return "PK_INHERITANCE",ctx.evidence("SUBSET_DESCRIPTION",
                dict(child=child.name,parent=parent.name,attributes=[a,b],matched=m,total=n),
                anchors=(child.fields[a].id,parent.fields[b].id))


def reviews(pool, solution, objects, docs=None):
    _scan(pool,solution)
    relations = {r.id:r for r in pool.relations}
    degree = Counter()
    for k in pool.links:
        j = pool.choices[k].values[solution.assignment[k]]
        if j:
            degree.update({j.left,j.right})
    count = 0
    pending_tasks = []
    for key,choice in pool.choices.items():
        if solution.proofs[key].state!=Backbone.UNDERDETERMINED:
            continue
        rel = relations[choice.owner]
        kind = choice.kind
        priority = 1.0
        extra_rivals = ()
        if key in pool.contested and len(pool.contested[key])>1 and solution.assignment[key]=="OFF":
            trace = pool.traces[key]
            if docs and docs.clauses:
                trace.attempt("T4")
            if rel.context.completeness==C.SAMPLE:
                trace.attempt("T1")
            finding = _join_evidence(relations,choice,pool.contested[key],docs)
            if not finding:
                voi_item = rel.diagnostics.get("t4_voi",{}).get(key)
                if voi_item:
                    finding = (voi_item[0], voi_item[1])
                    priority = float(voi_item[2])
                    extra_rivals = tuple(r for r in trace.feasible_rivals if r != voi_item[0])
            abstention = "OFF"
        elif kind=="identity" and degree[rel.id]>=3 and docs:
            finding = _document_identity(rel,choice,docs)
            abstention = "UNRESOLVED"
        elif kind=="entity_layout" and "PK_INHERITANCE" in choice.values:
            finding = _inheritance(pool,relations,key,solution)
            abstention = "LOCAL"
        else:
            continue
        if not finding or finding[1] in choice.evidence or abstention not in choice.values:
            continue
        pending_tasks.append((priority, key, choice, rel, kind, finding, abstention, extra_rivals))
    pending_tasks.sort(key=lambda item: (-item[0], item[1]))
    for _, key, choice, rel, kind, finding, abstention, extra_rivals in pending_tasks:
        value,witness = finding
        reg = LocalSymbolRegistry("L2ConflictArbitration",objects)
        reg.add_evidence(witness,"DOC" if witness.scope=="DOCUMENT" else "WITNESS")
        obj = choice.values[value]
        cols = (obj.source_cols if kind=="join_key" else obj.columns if kind=="identity" else rel.columns[:6])
        refs = context(reg,rel,cols)[:16]
        if kind=="join_key":
            refs += context(reg,relations[obj.right],[b for _,b in obj.pairs])[:16-len(refs)]
            for r_id in extra_rivals[:2]:
                r_obj = choice.values.get(r_id)
                if r_obj and len(refs)<16:
                    refs += context(reg,relations[r_obj.right],[b for _,b in r_obj.pairs])[:16-len(refs)]
        option_ids = [value, *[r for r in extra_rivals if r in choice.values][:2], abstention]
        for item in option_ids:
            if len(reg.options)>=reg.cap:
                break
            _,text,patch = _alternative(pool,rel,key,choice,item,choice.values[item])
            reg.add_option("PATCH",refs,text,patch)
        yield Task("structure:"+key,reg,key,distinction=finding)
        count += 1
        import os as _os_rev
        _cap_rev = 24 if _os_rev.environ.get("WG_DECISION") == "1" else MAX_REVIEWS
        if count==_cap_rev:
            break


@dataclass(slots=True)
class ReviewTrace:
    signature: tuple
    original_slot: str
    old_assignment: str
    original_rivals: tuple
    feasible_rivals: tuple = ()
    excluded: dict = field(default_factory=dict)
    available: tuple = ()
    comparisons: list = field(default_factory=list)
    attempted: list = field(default_factory=list)
    passed: list = field(default_factory=list)
    first_failed_gate: str | None = None
    new_evidence: list = field(default_factory=list)
    new_assignment: str | None = None
    new_backbone: str | None = None
    publication_result: str | None = None
    stages: list = field(default_factory=lambda:["Scanned"])

    def attempt(self,test):
        if test not in self.attempted:
            self.attempted.append(test)
        if "Tested" not in self.stages:
            self.stages.append("Tested")


def _scan(pool,solution):
    """Snapshot all original decisions before any eligibility or cost cutoff."""
    relations = {r.id:r for r in pool.relations}
    # A firewall or hub rewrite can eliminate an entire former role before
    # solver allocation. Keep the source signature without inventing a decision.
    retained = {(pool.choices[k].owner,tuple(sorted(j.source_cols))) for k in pool.links
                for j in pool.choices[k].values.values() if j}
    for rel in pool.relations:
        filtered = rel.diagnostics.get("filtered_roles",{})
        for cols in sorted(set(filtered)|{(x,) for x in rel.synthetic}):
            if (rel.id,cols) in retained:
                continue
            signature = (tuple(t.locator for t in rel.members),cols,"join_key")
            key = "filtered:"+digest(signature)
            reasons = {digest(pair):dict(target=pair,reasons=r) for pair,r in filtered.get(cols,{}).items()}
            gate = "SYNTHETIC" if cols[0] in rel.synthetic else sorted(set(
                reason for item in reasons.values() for reason in item["reasons"]))[0]
            pool.traces.setdefault(key,ReviewTrace(signature,key,"FILTERED",tuple(reasons),
                excluded=reasons,first_failed_gate=gate,new_assignment="FILTERED"))
    for key,choice in pool.choices.items():
        if key in pool.traces or choice.owner not in relations:
            continue
        rel = relations[choice.owner]
        cols = ()
        role = choice.kind
        if key in pool.links:
            item = next(x for x in choice.values.values() if x)
            cols = tuple(sorted(item.source_cols))
            if item.declared or item.id in pool.independent:
                role += "/"+relations[item.right].name
        elif choice.kind=="guard":
            cols = (key.split(":guard:")[-1],)
        signature = (tuple(t.locator for t in rel.members),cols,role)
        rivals = pool.contested.get(key,tuple(v for v in choice.values if v!="OFF"))
        trace = ReviewTrace(signature,key,solution.assignment[key],rivals)
        pool.traces[key] = trace
        trace.new_assignment,trace.new_backbone = trace.old_assignment,solution.backbone[key]
        if solution.backbone[key]!=Backbone.UNDERDETERMINED:
            trace.first_failed_gate = str(solution.backbone[key])
        elif key not in pool.contested or trace.old_assignment!="OFF":
            trace.first_failed_gate = "NO_TIED_REFERENCE"
        else:
            viable = []
            for ident in rivals:
                j = choice.values.get(ident)
                if not j:
                    trace.first_failed_gate = "RIVAL_OUTSIDE_BUDGET"
                elif j.fanout or j.partial:
                    trace.excluded[ident] = dict(multi=j.fanout,partial=j.partial)
                elif j.kind=="UNVERIFIED" or j.range_collision:
                    trace.first_failed_gate = "UNKNOWN_RIVAL"
                else:
                    viable.append(ident)
            trace.feasible_rivals = tuple(viable)
            if len(viable)<2:
                trace.first_failed_gate = trace.first_failed_gate or "INSUFFICIENT_RIVALS"
            if not trace.first_failed_gate:
                trace.stages.append("Eligible")
                trace.available = ("T1","T2","T3a","T3b","T3c","T4")


def _calendar(rel,key):
    """A certificate describes full-domain functions, never just a date-like heading."""
    cache = rel.diagnostics.setdefault("calendar",{})
    if key in cache:
        return cache[key]
    cache[key] = None
    col = _column(rel,key)
    if len(col)>MAX_COMPARE_ROWS or len(col)<REVIEW_KEYS[0] or col.null_count:
        return
    try:
        dates = [datetime.fromisoformat(str(v)).date() for v in col.to_pylist()]
    except (ValueError,TypeError):
        return
    if len(set(dates))!=len(dates):
        return
    funcs = {"year":lambda d:d.year,"month":lambda d:d.month,"quarter":lambda d:(d.month-1)//3+1,
             "day":lambda d:d.day,"weekday":lambda d:d.isoweekday()}
    passed,functions = {},set()
    for c in rel.columns:
        terms = tokens(c)
        if c==key or c in rel.synthetic or not terms:
            continue
        role = terms[0]
        if role not in funcs or role in passed or set(terms[1:])-{"num","number","of","year","month"}:
            continue
        values = _column(rel,c)
        if values.null_count:
            continue
        try:
            expected = [funcs[role](day) for day in dates]
            observed = [int(re.sub(r"^(?:qtr|q)\s*","",str(v).strip(),flags=re.I)) for v in values.to_pylist()]
        except ValueError:
            continue
        if observed==expected and len(set(expected))>=2 and tuple(expected) not in functions:
            passed[role] = c
            functions.add(tuple(expected))
    if len(passed)>=2:
        cache[key] = dict(calendar="Gregorian",weekday="ISO Monday=1",attributes=passed,rows=len(dates))
    return cache[key]


def _constructed(rel,key,qualifiers):
    """An exact namespace token must reconstruct a distinct second field on every row."""
    if not qualifiers or not 3<=sum(t.rows for t in rel.members)<=MAX_COMPARE_ROWS:
        return
    cols = [c for c in rel.columns if c!=key and c not in rel.synthetic]
    for code in cols:
        if not identifier(code):
            continue
        encoded = _column(rel,code)
        if encoded.null_count or pc.count_distinct(encoded).as_py()!=len(encoded):
            continue
        observed = [str(v).casefold() for v in encoded.to_pylist()]
        for q in sorted(qualifiers):
            if not all(v.startswith(q) for v in observed):
                continue
            for name in cols:
                if name==code or not set(tokens(name))&_DESCRIPTIONS:
                    continue
                values = _column(rel,name)
                if values.null_count:
                    continue
                labels = [re.sub(r"\s+","",str(s)).casefold() for s in values.to_pylist()]
                for sep in ("","_","-"," "):
                    if all(labels) and [q+sep+s for s in labels]==observed:
                        return dict(qualifier=q,code=code,description=name,separator=sep,rows=len(values))


def _partitions(relations,key):
    """Require independent partition functions with the same separator and local ID reuse."""
    witnesses = defaultdict(list)
    for rel in relations.values():
        if (key not in rel.fields or key in rel.synthetic or
                not REVIEW_CONTEXTS<=sum(t.rows for t in rel.members)<=MAX_COMPARE_ROWS):
            continue
        scope = _column(rel,key)
        if scope.null_count or not (pa.types.is_string(scope.type) or pa.types.is_large_string(scope.type)) or pc.count_distinct(scope).as_py()<REVIEW_CONTEXTS:
            continue
        if pc.any(missing_strings(scope)).as_py():
            continue
        cols = [c for c in rel.columns if c!=key and c not in rel.synthetic]
        for local in cols:
            if not identifier(local):
                continue
            ids = _column(rel,local)
            if ids.null_count or not (pa.types.is_string(ids.type) or pa.types.is_large_string(ids.type)) or pc.any(missing_strings(ids)).as_py():
                continue
            for link in cols:
                if link==local:
                    continue
                col = _column(rel,link)
                if col.null_count or col.type!=scope.type:
                    continue
                first,prefix,suffix = col[0].as_py(),scope[0].as_py(),ids[0].as_py()
                if not first.startswith(prefix) or not first.endswith(suffix):
                    continue
                sep = first[len(prefix):-len(suffix)]
                if not re.fullmatch(r"[^\w\s]{1,3}|_",sep):
                    continue
                if not pc.binary_join_element_wise(scope,ids,sep).equals(col):
                    continue
                groups = pa.table({"local":ids,"scope":scope}).group_by("local").aggregate([("scope","count_distinct")])
                collisions = pc.sum(pc.greater(groups.column(1),1)).as_py()
                witnesses[sep].append(dict(rel=rel.id,local=local,link=link,rows=len(ids),collisions=collisions))
    for sep,rows in sorted(witnesses.items()):
        if len({e["rel"] for e in rows})>=2 and any(e["collisions"] for e in rows):
            return dict(separator=sep,witnesses=rows)


def _scope_target(rel,key,proof,relations):
    if not proof:
        return
    scope = _column(rel,key)
    if scope.null_count or pc.count_distinct(scope).as_py()!=len(scope):
        return
    for item in proof["witnesses"]:
        source = _column(relations[item["rel"]],key)
        if scope.type!=source.type or not pc.all(pc.is_in(source,value_set=scope)).as_py():
            return
    for name in rel.columns:
        if name==key or name in rel.synthetic or not set(tokens(name))&_DESCRIPTIONS:
            continue
        values = _column(rel,name)
        if (not (pa.types.is_string(values.type) or pa.types.is_large_string(values.type)) or values.null_count or pc.any(missing_strings(values)).as_py()
                or pc.count_distinct(values).as_py()!=len(scope) or values.equals(scope)):
            continue
        if pc.all(pc.match_substring_regex(values,r"^[\d.]+$")).as_py():
            continue
        return dict(description=name,**proof)


def _redundant(left,j,relations,verified):
    """Compare direct columns with independently solved one/two-hop lookups."""
    x,y = j.pairs[0]
    if j.matched_distinct<REVIEW_KEYS[0] or j.stats.left_rows>MAX_COMPARE_ROWS:
        return
    src = _column(left,x)
    def walk(rel,positions,path):
        for parent in verified.get(rel.id,()):
            if parent.right in {left.id,rel.id} or parent.source_cols==j.source_cols:
                continue
            a,b = parent.pairs[0]
            peer = relations[parent.right]
            keys,domain = _column(rel,a),_column(peer,b)
            if positions is not None:
                keys = pc.take(keys,positions)
            if keys.type!=domain.type or keys.null_count or pc.count_distinct(keys).as_py()<REVIEW_CONTEXTS:
                continue
            indices = pc.index_in(keys,value_set=domain,skip_nulls=True)
            if indices.null_count:
                continue
            chain = [*path,parent.id]
            if parent.right==j.right and b!=y:
                implied = pc.take(_column(peer,y),indices)
                if not src.null_count and src.equals(implied):
                    return dict(path=chain,rows=len(src),distinct=j.matched_distinct)
            elif not path and parent.right!=j.right:
                if result:=walk(peer,indices,chain):
                    return result
    return walk(left,None,[])


def _tests(trace,choice,relations,verified,partitions):
    src = relations[choice.owner]
    rivals = [choice.values[k] for k in trace.feasible_rivals]
    if (any(j.left_layout or j.right_layout or len(j.pairs)!=1 or j.guard for j in rivals)
            or any(j.source_cols[0] in src.synthetic or j.pairs[0][1] in relations[j.right].synthetic for j in rivals)):
        trace.first_failed_gate = "UNSUPPORTED_ROLE"
        return
    x = rivals[0].source_cols[0]
    proposals = []
    removed = set()
    if rivals[0].matched_distinct>=REVIEW_KEYS[0] and verified.get(src.id):
        trace.attempt("T2")
        for j in rivals:
            if proof:=_redundant(src,j,relations,verified):
                removed.add(j.id)
                yield "T2",j.id,proof
    remaining = [j for j in rivals if j.id not in removed]
    if not remaining:
        return
    # Elimination is not a positive witness. T1 still needs a counterexample.
    if len(remaining)>=2 and remaining[0].matched_distinct>=REVIEW_KEYS[0]:
        trace.attempt("T1")
        finding = _join_evidence(relations,choice,[j.id for j in remaining],None,graded=True,trace=trace)
        if finding:
            proposals.append(("T1",*finding))
    from ..candidates.joins import _parts, _grain
    ignored = {"id","sk","key","code","category","dim","fact","table","data","ref","index"}
    terms = [set(_parts(relations[j.right].name))|set(_parts(j.pairs[0][1])) for j in remaining]
    qualifiers = (set(_parts(src.name))|set(_parts(x)))-ignored-set.intersection(*terms)
    for j,target_terms in zip(remaining,terms):
        right = relations[j.right]
        y = j.pairs[0][1]
        if j.kind!="STRICT_FK" or not j.target_unique:
            continue
        if _grain(x)==_grain(y)==("date",):
            trace.attempt("T3a")
            if result:=_calendar(right,y):
                proposals.append(("T3a",j.id,result))
        if overlap:=qualifiers&target_terms:
            trace.attempt("T3b")
            if result:=_constructed(right,y,overlap):
                proposals.append(("T3b",j.id,result))
        if (j.matched_distinct>=REVIEW_CONTEXTS and j.target_ndv<REVIEW_KEYS[1] and x==y
                and not src.profiles.get(x,{}).get("integer")):
            trace.attempt("T3c")
            if x not in partitions:
                partitions[x] = _partitions(relations,x)
            if result:=_scope_target(right,y,partitions[x],relations):
                proposals.append(("T3c",j.id,result))
    if len({p[1] for p in proposals})==1:
        yield proposals[0]


def deterministic_review(pool,solution):
    """Apply a new observation once in the evidence coordinates, before any model preference."""
    _scan(pool,solution)
    relations = {r.id:r for r in pool.relations}
    verified,partitions = defaultdict(list),{}
    for k in pool.links:
        j = pool.choices[k].values[solution.assignment[k]]
        if (j and not j.guard and solution.backbone[k]==Backbone.DETERMINED and j.kind=="STRICT_FK" and
                (j.declared or j.alignment>=5) and len(j.pairs)==1 and not j.left_layout and not j.right_layout):
            verified[j.left].append(j)
    changed = False
    for k in tuple(pool.contested):
        trace = pool.traces[k]
        if trace.first_failed_gate:
            continue
        choice = pool.choices[k]
        src = relations[choice.owner]
        if src.context.completeness==C.SAMPLE:
            # Sample-local hypotheses keep their existing citation review.
            trace.first_failed_gate = "SAMPLE_REVIEW"
            continue
        for test,value,detail in _tests(trace,choice,relations,verified,partitions):
            j = choice.values[value]
            if test=="T1":
                ev = detail
            else:
                peers = [src,relations[j.right]]
                if test=="T3c":
                    peers.extend(relations[e["rel"]] for e in detail["witnesses"])
                if test=="T2":
                    peers.extend(relations[e.right] for edges in verified.values() for e in edges if e.id in detail["path"])
                ctx = min((r.context for r in peers),key=lambda c:_RANK[c.completeness])
                ev = ctx.evidence(test,dict(source=src.context.root,candidate=value,proof=detail),
                                  anchors=tuple(dict.fromkeys(r.context.root for r in peers)))
            if ev in choice.evidence:
                continue
            if test not in trace.passed:
                trace.passed.append(test)
            trace.new_evidence.append(ev.id)
            values = dict(choice.values)
            changed = True
            if test=="T2":
                trace.excluded[value] = detail
                pool.factors.append(Factor((k,),{(v,):ZERO for v in choice.values if v!=value},ev.id))
            else:
                values[value] = replace(j,evidence=(ev,*j.evidence))
                pool.contested.pop(k,None)
                pool.factors.append(Factor((k,),{(v,):score(s=int(v==value)) for v in choice.values},ev.id))
            choice = pool.choices[k] = replace(choice,values=values,evidence=(*choice.evidence,ev))
        if trace.new_evidence:
            trace.stages.append("Discriminated")
        else:
            trace.first_failed_gate = trace.first_failed_gate or "NO_DISTINCTION"

    import os as _os
    if _os.environ.get("WG_NEURAL") == "1":
        from .client import score_contested_rivals_cac, _NEURAL_LOCK, _NEURAL_STATS
        slot_specs = []
        for k in tuple(pool.contested):
            trace = pool.traces.get(k)
            if not trace or trace.first_failed_gate not in (None, "NO_DISTINCTION"):
                continue
            if len(trace.feasible_rivals) < 2:
                continue
            choice = pool.choices[k]
            src = relations[choice.owner]
            if src.context.completeness == C.SAMPLE:
                continue
            entries = []
            valid_single = True
            for r_id in trace.feasible_rivals:
                j = choice.values[r_id]
                if len(j.pairs) != 1 or j.left_layout or j.right_layout or j.guard:
                    valid_single = False
                    break
                entries.append((r_id, relations[j.right], j.pairs[0][0], j.pairs[0][1]))
            if valid_single and len(entries) >= 2:
                slot_specs.append((k, src, entries))
        t4_results = score_contested_rivals_cac(relations, slot_specs)
        for k, info in t4_results.items():
            trace = pool.traces[k]
            choice = pool.choices[k]
            src = relations[choice.owner]
            trace.attempt("T4")
            trace.comparisons.append(dict(test="T4", **info))
            win_id = info["winner"]
            j_win = choice.values[win_id]
            dst = relations[j_win.right]
            ctx = min((src.context, dst.context), key=lambda c: _RANK[c.completeness])
            ev = ctx.evidence(
                "T4",
                dict(source=src.context.root, candidate=win_id, p1=info["p1"], p2=info["p2"],
                     dz=info["dz"], voi=info["voi"]),
                anchors=(src.context.root, dst.context.root),
            )
            if info["p1"] >= 0.82 and info["dz"] >= 1.55 and ev not in choice.evidence:
                if "T4" not in trace.passed:
                    trace.passed.append("T4")
                trace.new_evidence.append(ev.id)
                trace.first_failed_gate = None
                if "Discriminated" not in trace.stages:
                    trace.stages.append("Discriminated")
                values = dict(choice.values)
                values[win_id] = replace(j_win, evidence=(ev, *j_win.evidence))
                pool.choices[k] = replace(choice, values=values, evidence=(*choice.evidence, ev))
                pool.contested.pop(k, None)
                pool.factors.append(Factor((k,), {(v,): score(s=int(v == win_id)) for v in choice.values}, ev.id))
                changed = True
                with _NEURAL_LOCK:
                    _NEURAL_STATS["t4_decisive"] += 1
            elif (info["p1"] >= 0.40 and info["dz"] >= 0.12) or (_os.environ.get("WG_DECISION") == "1" and info["p1"] >= 0.22):
                src.diagnostics.setdefault("t4_voi", {})[k] = (win_id, ev, info["voi"])
                trace.first_failed_gate = "POSITIVE_VOI_EPOCH2"
                with _NEURAL_LOCK:
                    _NEURAL_STATS["t4_voi_queued"] += 1
    return changed


def finish_review(pool,solution):
    for k,trace in pool.traces.items():
        if k not in solution.assignment:
            continue
        trace.new_assignment = solution.assignment[k]
        trace.new_backbone = solution.backbone[k]
        if trace.new_evidence and trace.new_assignment!=trace.old_assignment and "Changed" not in trace.stages:
            trace.stages.append("Changed")


def review_telemetry(pool):
    return [asdict(t) for t in pool.traces.values() if t.signature[-1].startswith("join_key")]
