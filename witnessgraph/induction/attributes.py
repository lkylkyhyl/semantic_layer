"""Bounded field-item protocol. Transport batches never share a solver decision."""
from collections import Counter
from dataclasses import dataclass, replace
import re

from ..v16_flags import enabled
from ..canonical import canonical_json
from ..candidates.attributes import canonical_unit, distinct_items, genuine_label, unit_field
from ..candidates.keys import tokens
from .schemas import valid_item


@dataclass(frozen=True,slots=True)
class ColumnItems:
    field: object
    facts: dict
    codes: tuple
    unit_symbol: str | None
    origin: str
    extra: dict
    omitted: frozenset = frozenset()
    unresolved: tuple = ()

    @property
    def candidate_count(self):
        return len(self.facts)-len(self.omitted)+bool(self.codes)+bool(self.unit_symbol)


def _explicit_symbol(field):
    """Require a literal mixed-case, composite or bracketed physical symbol."""
    if not unit_field(field.name):
        return None
    match = re.search(r"([(\[]|_)([a-zA-Zµμ°]{1,6}(?:[·./^][a-zA-Z0-9²³]{1,5})*)[)\]]?\s*$",
                      field.raw)
    if match:
        token = match[2]
        if (re.search(r"[·./^°]",token) or re.search(r"[a-z][A-Z]",token)
                or match[1]!="_" and re.fullmatch(r"[A-Z][a-z]?",token)):
            return token


def _document_pairs(mapping,codes):
    # An author may document additional unused codes. Publish only the
    # observed subset, with the original column spelling and no raw echoes.
    pairs = {c:mapping[c] for c in codes if c in mapping and genuine_label(c,mapping[c])}
    if len(pairs)>=2 and len(set(pairs.values()))>1:
        return pairs


def field_items(reg,rel,refs,observations,dictionary,units):
    """Bind each excerpt to its physical field, including any lookup sources."""
    result = {}
    for key in refs[1:]:
        f = reg.symbols[key]
        local = rel.attributes[f.name]
        observed,extra = {},{}
        conflicts = set(local.conflict)
        anchors = [f.id]
        for items,origins in observations.get(f.id,()):
            anchors.extend(origins)
            conflicts.update(k for k,v in items.items() if k in observed and observed[k]!=v)
            observed.update(items)
        facts = observed | local.confirmed_items()
        if f.id in dictionary and "value_labels" not in local.conflict:
            mapping,doc,_ = dictionary[f.id]
            labels = _document_pairs(mapping,local.domain)
            if enabled("mb") and (len(rel.members)!=1 or "value_labels" in conflicts):
                labels = None
            if labels:
                if any(k in facts.get("value_labels",{}) and facts["value_labels"][k]!=v
                       for k,v in labels.items()):
                    facts.pop("value_labels",None)
                else:
                    facts["value_labels"] = {**facts.get("value_labels",{}),**labels}
                    extra["value_labels"] = doc
        facts = distinct_items(facts)
        if f.id in units and "unit" not in local.conflict:
            unit,doc = units[f.id]
            unit = canonical_unit(unit)
            if facts.get("unit",unit)==unit:
                facts["unit"] = unit
                extra["unit"] = doc
            else:
                facts.pop("unit",None)
        # Keep the full facts for grounding and code/symbol eligibility. Only
        # skip an identical, uncontested assertion already published at L0.
        omitted = frozenset(k for k in ("unit","na_values","value_labels")
                            if k in facts and k in observed and facts[k]==observed[k]
                            and k not in conflicts and extra.get(k) is None)
        candidates = {k:v for k,v in facts.items() if k not in omitted}
        codes = local.codes if (len(local.codes)<=16 and "value_labels" not in facts and
                                "value_labels" not in local.conflict) else ()
        if codes:
            candidates["codes"] = codes
        symbol = None
        if local.numeric and "unit" not in facts and "unit" not in local.conflict:
            symbol = _explicit_symbol(f)
            if symbol:
                candidates["unit_symbol"] = symbol
        if not candidates:
            continue
        declared = bool(rel.ddl and candidates.keys()<={"enum","compare"}
                        and not (enabled("mb") and local.enum_basis))
        anchors.extend(d.root for d in extra.values())
        ctx = rel.context.at_anchors(reg.objects,anchors)
        ev = ctx.evidence("COLUMN_ITEMS",dict(field=f.id,values=candidates),declared=declared,
                          anchors=tuple(dict.fromkeys(anchors)))
        if rel.ddl and not declared:
            for kind in ("enum","compare"):
                if kind in facts and not (enabled("mb") and kind=="enum" and local.enum_basis):
                    extra[kind] = rel.context.evidence("COLUMN_CONSTRAINT",
                        dict(field=f.id,values={kind:facts[kind]}),declared=True,anchors=(f.id,))
        # Local symbols keep the request small even for very wide headers.
        visible = candidates.copy()
        if isinstance(visible.get("unit"),dict):
            unit_field = reg.objects[visible["unit"]["from_column"]]
            visible["unit"] = {"from_column":unit_field.raw}
        if len(canonical_json(visible.get("value_labels",{})))>650:
            visible["value_labels"] = {"verified_codebook_size":len(visible["value_labels"])}
        if len(canonical_json(visible.get("enum",[])))>450:
            visible["enum"] = {"domain_size":len(visible["enum"])}
        text = canonical_json([key,visible])
        origin = reg.add_evidence(ev,"DDL" if declared else "DOC" if extra else "STAT",text)
        unresolved = ()
        if enabled("mb") and "value_labels" in facts:
            unresolved = tuple(sorted(set(local.domain)-facts["value_labels"].keys()
                                      -set(facts.get("na_values",()))-{""}))
        result[key] = ColumnItems(f,facts,codes,symbol,origin,extra,omitted,unresolved)
    return result


def _decode(item, pairs):
    # Letter prefixes, initials and Boolean-looking codes do not ground a label.
    # In domain mode accepted() can only confirm independently supplied pairs.
    if enabled("mb"):
        return None
    if not item.codes or not isinstance(pairs,list) or not pairs:
        return None
    labels = dict(pairs)
    if len(labels)!=len(pairs) or set(labels)!=set(item.codes):
        return None
    words = set(tokens(item.field.raw))
    normalized = set()
    for code,text in labels.items():
        if not genuine_label(code,text):
            return None
        label = " ".join(tokens(text))
        if not label or label in normalized:
            return None
        normalized.add(label)
        short = code.casefold()
        if short in ("0","1"):
            if not words & {"is","has","can","flag","indicator","enabled","active","binary"}:
                return None
            truth = {"true","yes","enabled","active","present","on"}
            false = {"false","no","disabled","inactive","absent","off"}
            if label not in (truth if short=="1" else false):
                return None
        elif short in {"y","n"} and {s.casefold() for s in labels}=={"y","n"}:
            if label!=("yes" if short=="y" else "no"):
                return None
        elif (not short.isalpha() or len(short)>4 or not words-{"code","cd","id","flag"} or
              not (label.startswith(short) or "".join(w[0] for w in label.split())==short)):
            return None
    return labels


def accepted(item,kind,proposed):
    if kind in item.omitted:
        return None
    default = item.facts.get(kind)
    if proposed is None:
        return default
    if kind=="unit":
        token = canonical_unit(proposed)
        if default is not None:
            return default if default==token else None
        return proposed if proposed==item.unit_symbol else None
    if kind=="value_labels":
        if default is not None:
            return default if len(proposed)==len(default) and dict(proposed)==default else None
        return _decode(item,proposed)
    if kind=="na_values" and default and proposed and set(proposed)<=set(default):
        return sorted(set(proposed))
    if kind=="enum" and default and set(proposed)==set(default):
        return default
    return None


def selections(task,response,info):
    """Emit one patch per independently verifiable assertion, plus display labels."""
    from .tasks import Patch
    reg = task.registry
    items = task.attributes
    if "pick" in response:
        # Older clients select the proposed list. Constraints and grounding
        # still get separate decisions, counterexamples, and acceptance.
        if not reg.options[response["pick"]].patch.metadata:
            return
        rows = [(s,k,c.origin) for s,c in items.items() for k in c.facts if k not in c.omitted]
    else:
        rows = []
        for i,row in enumerate(response["items"]):
            if valid_item(row):
                rows.append(row)
            else:
                info["attribute_items"]["proposed"] += 1
                info["attribute_items"]["rejected"] += 1
                info["errors"].append([f"{task.key}:items[{i}]","invalid field item shape"])
    labels = reg.options["o0"].patch
    yield task,labels,(reg.evidence["e0"],)
    counts = Counter((r[0],r[1]) for r in rows)
    for s,kind,origin,*proposal in rows:
        item = items.get(s)
        value = None
        if item and origin==item.origin and counts[s,kind]==1:
            value = accepted(item,kind,proposal[0] if proposal else None)
        info["attribute_items"]["proposed"] += 1
        if value is None:
            info["attribute_items"]["rejected"] += 1
            info["errors"].append([f"{task.key}:{s}:{kind}","rejected ungrounded field item"])
            continue
        cited = [reg.evidence[origin]]
        if kind in item.extra:
            cited.append(item.extra[kind])
        attributes = {kind:value}
        if kind=="value_labels" and item.unresolved:
            attributes["unresolved_codes"] = item.unresolved
        patch = Patch(metadata={"fields":{item.field.id:attributes}},item=kind)
        yield replace(task,key=f"{task.key}:{s}:{kind}"),patch,tuple(cited)
