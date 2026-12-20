"""Second-pass evidence acquisition for unresolved structural decisions."""
from collections import Counter
from dataclasses import replace
import re

import pyarrow as pa
import pyarrow.compute as pc

from ..candidates.keys import tokens
from ..candidates.topology import missing_strings
from ..ir import Backbone
from ..registry import _RANK
from .documents import _field_data
from .symbols import LocalSymbolRegistry
from .tasks import Task, _alternative, context, words

MAX_REVIEWS = 6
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
            if c!=key and parts and parts[-1] in _DESCRIPTIONS:
                yield c, parts
    for a,src in descriptions(left,x):
        for b,dst in descriptions(right,y):
            if src==dst or (src[-1]==dst[-1] and src[:-1]==tokens(x)[:-1]
                            and (len(dst)==1 or dst[:-1]==tokens(y)[:-1])):
                yield a,b


def _corroboration(left, right, j):
    if (len(j.pairs)!=1 or not j.target_unique or j.matched_distinct<3
            or sum(t.rows for rel in (left,right) for t in rel.members)>MAX_COMPARE_ROWS):
        return
    x,y = j.pairs[0]
    indices = None
    for a,b in _matching_attributes(left,right,x,y):
        lhs,rhs = _column(left,a),_column(right,b)
        if not (pa.types.is_string(lhs.type) and lhs.type==rhs.type):
            continue
        if indices is None:
            src,dst = _column(left,x),_column(right,y)
            if src.type!=dst.type:
                return
            indices = pc.index_in(src,value_set=dst,skip_nulls=True)
        rhs = pc.take(rhs,indices)
        ok = pc.invert(pc.or_(missing_strings(lhs),missing_strings(rhs)))
        n = pc.sum(ok).as_py() or 0
        if n<3 or n*10 < 9*(j.stats.left_rows-j.stats.zero):
            continue
        if (pc.count_distinct(pc.filter(lhs,ok)).as_py()<3
                or pc.count_distinct(pc.filter(src,ok)).as_py()<3):
            continue
        matches = pc.sum(pc.filter(pc.equal(lhs,rhs),ok)).as_py()
        yield a,b,matches,n


def _join_evidence(relations, choice, candidates, docs):
    """Demand a unique role-specific document or a tested rival disagreement."""
    if not all(k in choice.values for k in candidates):
        return
    left = relations[choice.owner]
    rivals = [choice.values[v] for v in candidates]
    if any(j.kind=="UNVERIFIED" or j.range_collision for j in rivals):
        return
    citations, checks = {},{}
    for j in rivals:
        right = relations[j.right]
        if docs:
            for x,y in j.pairs:
                for clause,ev in docs.by_field[left.fields[x].id]:
                    explicit = r"\b(?:references?|foreign key (?:to|of)|points to) "+re.escape(words(right.name))
                    if _affirmative(clause) and re.search(explicit+r"\b", words(clause.text)):
                        citations[j.id] = ev
        for a,b,m,n in _corroboration(left,right,j):
            checks.setdefault(a,{})[j.id] = (b,m,n)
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
        if key and key.valid and len(key.columns)==1:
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
    if not set(child.columns)-set(parent.columns) or j.matched_distinct>=j.target_ndv:
        return
    for a,b,m,n in _corroboration(child,parent,j):
        if m==n:
            ctx = min((child.context,parent.context),key=lambda c:_RANK[c.completeness])
            return "PK_INHERITANCE",ctx.evidence("SUBSET_DESCRIPTION",
                dict(child=child.name,parent=parent.name,attributes=[a,b],matched=m,total=n),
                anchors=(child.fields[a].id,parent.fields[b].id))


def reviews(pool, solution, objects, docs=None):
    relations = {r.id:r for r in pool.relations}
    degree = Counter()
    for k in pool.links:
        j = pool.choices[k].values[solution.assignment[k]]
        if j:
            degree.update({j.left,j.right})
    count = 0
    for key,choice in pool.choices.items():
        if solution.proofs[key].state!=Backbone.UNDERDETERMINED:
            continue
        rel = relations[choice.owner]
        kind = choice.kind
        if key in pool.contested and len(pool.contested[key])>1 and solution.assignment[key]=="OFF":
            finding = _join_evidence(relations,choice,pool.contested[key],docs)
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
        value,witness = finding
        reg = LocalSymbolRegistry("L2ConflictArbitration",objects)
        reg.add_evidence(witness,"DOC" if witness.scope=="DOCUMENT" else "WITNESS")
        obj = choice.values[value]
        cols = (obj.source_cols if kind=="join_key" else obj.columns if kind=="identity" else rel.columns[:6])
        refs = context(reg,rel,cols)[:16]
        if kind=="join_key":
            refs += context(reg,relations[obj.right],[b for _,b in obj.pairs])[:16-len(refs)]
        for item in (value,abstention):
            _,text,patch = _alternative(pool,rel,key,choice,item,choice.values[item])
            reg.add_option("PATCH",refs,text,patch)
        # A reviewed slot replaces, rather than stacks with, its earlier vote.
        yield Task("structure:"+key,reg,key,distinction=finding)
        count += 1
        if count==MAX_REVIEWS:
            break
