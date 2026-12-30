"""Infer document subjects before mapping any local column definitions."""
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re

from ..runtime.typecheck import family
from .tasks import words

_LIST = ("list","array","large_list","fixed_size_list")
_METADATA = re.compile(r"^(?:description|columns?|version|last updated|author|overview|"
                       r"file name|dataset|title|contents?|table of contents|notes?)$",re.I)
_EXAMPLE = re.compile(r"^(?:for example|examples?|e\.?g\.?|for instance|such as)\b",re.I)
_TOC = re.compile(r"\b(?:table of contents|contents|toc|index of sections)\b",re.I)


def section_key(clause):
    return clause.relative_path,clause.heading_path


def collection(field):
    return field.dtype.lower().startswith(_LIST)


def metadata(clause):
    if any(_TOC.search(h) for h in clause.heading_path):
        return True
    if _METADATA.fullmatch(clause.concept.strip()) and (
            not clause.heading_path or re.search(r"(?:dataset|documentation|version|schema|readme)\b",clause.text,re.I)
            or not clause.text.partition(":")[2].strip()):
        return True
    return bool(re.match(r"^\s*(?:version\s+\d|this is (?:the )?documentation|\[.*\]\(#)",clause.text,re.I))


def example_only(clause):
    if clause.classification!="EXAMPLE":
        return False
    # An inline illustration after a field description does not turn the
    # field into an example record. An example heading/block does.
    if any(re.search(r"\bexamples?\b",h,re.I) for h in clause.heading_path):
        return True
    return not re.search(r":.+\b(?:e\.?g\.?|such as|for instance|for example)\b",clause.text,re.I)


def definition_name(clause):
    if clause.text.lstrip().startswith("|"):
        return words(clause.text.split("|")[1])
    text = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+","",clause.text).strip().replace("**","").replace(chr(96),"")
    parts = re.split(r":|\b(?:is|means|denotes|indicates|represents)\b",text,1,flags=re.I)
    if len(parts)==2:
        return words(re.sub(r"^(?:the )?(?:column|field)\s+","",parts[0],flags=re.I))
    return ""


def shape(clause):
    if clause.text.lstrip().startswith("|"):
        return "scalar"
    desc = clause.text.partition(":")[2] or clause.text
    if re.search(r"\b(?:list|array|collection|set)\s+(?:type|of)\b|"
                 r"\b(?:type\s*[:=]?\s*)?(?:list|array)\s*(?:[<\[]|[.,;]|$)",desc,re.I):
        return "collection"
    if re.search(r"\b(?:one of|categorical|enum(?:eration)?|allowed values|possible values|"
                 r"valid values|scalar|boolean|bool|numeric|integer|float|string|text)\b",desc,re.I):
        return "scalar"
    if re.search(r"\[[^\]]*\](?!\()",desc):
        from ..v16_flags import enabled
        if enabled("mb"):
            from ..candidates.domains import documented
            if documented(clause.text):
                return "scalar"
        return "collection"


def _compatible(clause,field):
    expected = shape(clause)
    return expected is None or collection(field)==(expected=="collection")


def _dtype_fit(clause,field):
    body = clause.text.partition(":")[2].lower()
    types = {"BOOL":r"bool(?:ean)?","NUMERIC":r"integer|float|numeric|decimal","STRING":r"string|text"}
    return int(bool(re.match(r"\s*(?:"+types.get(family(field),r"(?!)")+r")\b",body)))


def _mentions(name,path,text,heading):
    stem = re.escape(name)
    return bool(re.search(r"(?<![\w.-])"+re.escape(Path(path).name)+r"(?![\w-])",text,re.I)
                or re.search(r"(?:\b(?:table|file|dataset)\s+['\x60\"]?"+stem+r"\b|\b"+stem+
                             r"['\x60\"]?\s+(?:table|file|dataset)\b)",text,re.I)
                or words(heading)==words(name))


@dataclass(frozen=True,slots=True)
class Section:
    subjects: tuple
    entries: tuple
    definitions: dict

    @property
    def text(self):
        return "\n".join(c.text for c,_ in self.entries if not example_only(c))


def infer_sections(clauses, relations, by_name):
    """Give explicit references priority, then the section's coherent field
    cluster. Leave true ties unbound rather than depend on discovery order."""
    groups = defaultdict(list)
    for clause,ev in clauses:
        groups[section_key(clause)].append((clause,ev))
    for section,entries in groups.items():
        path,headings = section
        heading = headings[-1] if headings else ""
        text = "\n".join(c.text for c,_ in entries if not example_only(c))
        mentions = {r.context.root for r in relations
                    if _mentions(r.name,r.members[0].source.path,text,heading)}
        candidates = {}
        hits,unique,types = defaultdict(set),defaultdict(set),defaultdict(set)
        for i,(clause,ev) in enumerate(entries):
            if metadata(clause) or example_only(clause):
                continue
            name = definition_name(clause)
            choices = [(r,f) for r,f in by_name.get(name,()) if _compatible(clause,f)]
            if not choices:
                continue
            candidates[i] = choices
            for r,f in choices:
                hits[f.owner].add(f.id)
                if len(choices)==1:
                    unique[f.owner].add(f.id)
                if _dtype_fit(clause,f):
                    types[f.owner].add(f.id)
        def score(r):
            src = r.context.root
            return (int(src in mentions),len(unique[src]),len(hits[src]),len(types[src]),
                    int(words(r.name)==words(Path(path).stem).removesuffix(" readme")))
        ranks = {r.context.root:score(r) for r in relations if hits[r.context.root] or r.context.root in mentions}
        best = max(ranks.values(),default=None)
        winners = {k for k,v in ranks.items() if v==best}
        subjects = mentions or (winners if len(winners)==1 else set())
        definitions = {}
        for i,choices in candidates.items():
            clause,ev = entries[i]
            explicit = [(r,f) for r,f in choices if _mentions(r.name,r.members[0].source.path,clause.text,"")]
            if explicit:
                choices = explicit
            elif subjects:
                local = [(r,f) for r,f in choices if f.owner in subjects]
                if local or mentions:
                    choices = local
            if len(choices)>1:
                # In sections describing multiple tables, an adjacent unique
                # definition can disambiguate a run of common field names.
                neighbors = {j:rows[0][1].owner for j,rows in candidates.items() if len(rows)==1}
                def proximity(field):
                    return min((abs(i-j) for j,owner in neighbors.items() if owner==field.owner),
                               default=len(entries)+1)
                def rank(pair):
                    _,f = pair
                    return (_dtype_fit(clause,f),-proximity(f),ranks[f.owner])
                top = max(map(rank,choices))
                choices = [pair for pair in choices if rank(pair)==top]
            if len(choices)==1:
                definitions[ev.id] = choices[0][1]
        yield section,Section(tuple(sorted(subjects)),tuple(entries),definitions)
