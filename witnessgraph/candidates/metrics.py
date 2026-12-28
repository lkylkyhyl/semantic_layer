"""Scalar contracts on a single physical bag. Joins never supply input rows."""
from collections import ChainMap
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re

from .keys import identifier_role, tokens
from .measures import publication_aggregate
from ..ir import Completeness, EvidenceState
from ..verify.metrics import Reduction, cardinality_sum, distinct


def observe(rel):
    """Keep member-local proofs while the source arrays are still available."""
    if rel.context.completeness!=Completeness.COMPLETE or not rel.index.rows:
        return
    offset = 0
    for t in rel.members:
        data = rel.index.data.slice(offset,t.rows)
        offset += t.rows
        measures = t.tags.get("numeric_measures",{})
        additive = {c for c,s in measures.items()
                    if publication_aggregate(rel.fields[c].raw,s,{})=="SUM"}
        temporal = any(f.temporal for f in rel.attributes.values())
        proofs = {}
        for c,f in rel.fields.items():
            if c in rel.synthetic or c in rel.guards or c in rel.index.missing:
                continue
            facts = rel.attributes[c].confirmed_items()
            if facts.get("value_labels") or facts.get("na_values"):
                continue
            words = tokens(f.raw)
            role = identifier_role(f.raw)
            if (role and role.stem and not role.qualifier and "code" not in words
                    or len(words)>1 and words[-1]=="number" and "of" not in words):
                if proof:=distinct(data[c]):
                    proofs[c] = proof
            elif (c in additive and not measures[c].formatted and not measures[c].unit
                  and not measures[c].missing
                  and not set(words)&{"running","rolling","snapshot","distinct","unique","subtotal","ytd"}
                  and (words[-1:] in (("count",),("counts",))
                  or words[:2]==("number","of"))):
                if proof:=cardinality_sum(data[c]):
                    proofs[c] = proof
        t.tags["reductions"] = proofs
        t.tags["measured_activity"] = temporal and len(additive)>=2


def document_reduction(objects,view,member):
    """Match a whole declared formula to a scalar DocProgram over its original scan."""
    if (view.kind!="document_contract" or view.k or view.g or view.guard
            or len(view.sources)!=1 or len(view.evidence)!=1 or set(dict(view.roles))!={"result"}):
        return
    source = objects[view.sources[0]]
    origin = objects[view.evidence[0]]
    if (source.completeness!=Completeness.COMPLETE or origin.scope!="DOCUMENT"
            or origin.test!="DOCUMENT_CLAUSE" or origin.state!=EvidenceState.DECLARED
            or origin.completeness!=Completeness.COMPLETE):
        return
    clause = json.loads(origin.claim)
    text = clause["text"]
    doc = objects.get(origin.root)
    if (not doc or doc.completeness!=Completeness.COMPLETE or origin.anchors!=(doc.id,)
            or doc.path!=clause["relative_path"] or doc.sha256!=clause["source_sha256"]
            or clause["classification"]!="FORMULA" or clause["excerpt_sha256"]!=sha256(text.encode()).hexdigest()
            or clause["char_start"]<0
            or clause["char_end"]-clause["char_start"]!=len(text)):
        return
    result = objects[dict(view.roles)["result"]]
    scan = objects[view.q]
    if (result.op not in ("SUM","COUNT_DISTINCT") or result.slots or scan.slots
            or scan.op!="SCAN" or scan.args!=view.sources):
        return
    arg = objects[result.args[0]]
    if arg.op!="COL" or arg.slots or arg.args[0]!=view.q:
        return
    f = objects[arg.args[1]]
    proof = member.tags.get("reductions",{}).get(f.name)
    if (not proof or proof.op!=result.op or f.owner!=source.id or proof.rows!=member.rows
            or not 0<=f.ordinal<len(member.headers) or member.headers[f.ordinal].name!=f.name
            or member.headers[f.ordinal].raw!=f.raw):
        return
    match = re.fullmatch(r"\s*\w+\s*=\s*(SUM|COUNT)\s*\(\s*(DISTINCT\s+)?(\w+)\.(\w+)\s*\)\s*\.?\s*",text,re.I)
    if (match and match[1].upper()==result.op.split("_")[0]
            and bool(match[2])==(result.op=="COUNT_DISTINCT")
            and (match[3],match[4])==(PurePosixPath(member.source.path).stem,f.raw)):
        return f,proof


@dataclass(frozen=True,slots=True)
class Metric:
    column: str
    proof: Reduction
    basis: str
    population: str | None = None

    def contract(self):
        count = self.proof.op!="SUM"
        return dict(operation=self.proof.op,column=self.column,rows=self.proof.rows,
                    present=self.proof.present,grain="physical occurrence",joins=[],group_by=[],
                    unit="count",nulls="exclude",empty=0 if count else None,
                    population=self.population,basis=self.basis)


def inferred(member,fields,projected,participants,referenced,keys):
    """Distinct local identifiers are non-additive, even across physical shards."""
    for h in member.headers:
        proof = member.tags.get("reductions",{}).get(h.name)
        if not proof or proof.rows!=member.rows:
            continue
        activity = member.tags["measured_activity"]
        if proof.op=="COUNT_DISTINCT":
            if proof.result<2:
                continue
            if proof.result==proof.present:
                # Only an independently referenced, individually unique key
                # can support a dimension's own population size.
                if (proof.present!=proof.rows or [h.safe] not in keys
                        or len(referenced.get(h.safe,()))<2):
                    continue
                basis = "shared dimension"
            elif projected.get(h.safe):
                basis = "verified projection"
            elif h.safe in participants and (activity or h.safe in projected):
                basis = "verified participant"
            elif activity and (h.safe in projected or tokens(h.raw)[-1] in ("id","identifier","uuid","uid")):
                basis = "observed identifier values"
            else:
                continue
        elif activity and h.safe in fields and any(all(identifier_role(c) for c in k) for k in keys):
            basis = "additive cardinality"
        else:
            continue
        yield Metric(h.safe,proof,basis)


def certified_program(program,observation,relations,physical):
    """A model preference or one observed output cannot settle a document policy."""
    if (program.result.op not in ("COUNT_DISTINCT","SUM") or program.controls
            or len(program.view.sources)!=1 or program.view.evidence!=(program.origin.id,)
            or observation.status!="OBSERVED" or not observation.rowwise_verified or observation.rows!=1
            or observation.values is None or len(observation.values)!=1):
        return False
    source, = program.view.sources
    if source not in relations:
        return False
    members = relations[source].members
    if len(members)!=1:
        return False
    stem = PurePosixPath(members[0].source.path).stem.casefold()
    if sum(PurePosixPath(t.source.path).stem.casefold()==stem
           for rel in relations.values() for t in rel.members)!=1:
        return False
    objects = ChainMap({o.id:o for o in program.objects},physical)
    pair = document_reduction(objects,program.view,members[0])
    if not pair:
        return False
    f,proof = pair
    return (sum(h.raw.casefold()==f.raw.casefold() for h in members[0].headers)==1
            and observation.values[0].as_py()==proof.result)
