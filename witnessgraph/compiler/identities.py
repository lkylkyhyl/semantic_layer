"""OB physical fields supporting occurrence, member and translated identities."""
import re

from ..ir import EvidenceState
from .ob import extension, field
from .ob_checks import _IDENTIFIER, _ansi, _eob, _ident, quote


def auxiliary(ds, stem, dtype, sql):
    """Derived fields never enter the native key, measure or join search."""
    taken = {f["name"].casefold() for f in ds["fields"]}
    name = stem
    while name.casefold() in taken:
        name += "_"
    ds["fields"].append(field(name,name,dtype,sql=sql))
    return name


def occurrence(ds):
    token = auxiliary(ds,"wg_occurrence","Integer","ROW_NUMBER() OVER ()")
    ds["custom_extensions"] = extension(**_eob(ds),identity_kind="occurrence",
                                       occurrence_key=token,identity_scope="materialization")
    return token


def namespace(ds, member):
    ext = _eob(ds)
    columns = ext.setdefault("member_namespaces",{})
    if member not in columns:
        columns[member] = auxiliary(ds,"wg_member","String","'"+member.replace("'","''")+"'")
        ds["custom_extensions"] = extension(**ext)
    return columns[member]


def family_key(index, base, family, bindings, datasets):
    """A shared role in a complete family, with separately verified local IDs."""
    if len(family)<2 or not all(len(bindings[n].members)==1 for n in family):
        return
    ev = next((index.objects[e] for e in base.evidence if index.objects[e].test=="MEMBER_IDENTITY"),None)
    if not ev or ev.state!=EvidenceState.VERIFIED_INSTANCE or ev.root!=base.sources[0]:
        return
    claim = index.fact(base,"MEMBER_IDENTITY")
    inventory = {tuple(x["locator"]):x["rows"] for x in claim["members"]}
    if inventory!={m.locator:m.rows for n in family for m in bindings[n].members}:
        return
    def signature(n):
        return [(f["name"],f["datatype"],_eob(f)) for f in datasets[n]["fields"]
                [:len(bindings[n].members[0].headers)]]
    first = signature(family[0])
    if any(signature(name)!=first for name in family[1:]):
        return
    local = claim["key"]
    if base.k and not set(local)<={index.column(k).name for k in base.k}:
        return
    return [h.safe for h in bindings[family[0]].members[0].headers if h.name in local]


def _source(ds):
    text = ds["source"]
    return "("+text+")" if text.upper().startswith("SELECT ") else text


def translate(ds, original, target, pairs, canonical, relation):
    """Use a LEFT lookup on the original physical reader, even for cyclic FKs.

    The auxiliary columns are plain references in the mapping. No source row
    can disappear, including a row with a null foreign key.
    """
    fields = {f["name"]:f for f in original["fields"]}
    dest = {f["name"]:f for f in target["fields"]}
    if not (set(canonical)<=dest.keys() and all(x in fields and y in dest for x,y in pairs)):
        return
    # Qualify only raw identifiers. Check the entire lookup before adding fields.
    try:
        left = {x:_ansi(fields[x]) for x,_ in pairs}
        right = {k:_ansi(dest[k]) for k in set(canonical) | {y for _,y in pairs}}
    except ValueError:
        return None
    if not all(re.fullmatch(_IDENTIFIER,sql) for sql in (*left.values(),*right.values())):
        return None
    pred = " AND ".join(f"l.{left[x]}=r.{right[y]}" for x,y in pairs)
    added,columns = [],[]
    taken = {f["name"].casefold() for f in ds["fields"]}
    for f in original["fields"]:
        taken.add(_ident(_ansi(f)).casefold())
    for key in canonical:
        col = "wg_lookup_"+key
        while col.casefold() in taken:
            col += "_"
        taken.add(col.casefold())
        added.append(f"r.{right[key]} AS {quote(col)}")
        ds["fields"].append(field(col,col,dest[key]["datatype"]))
        columns.append(col)
    ds["source"] = (f"SELECT l.*, {', '.join(added)} FROM {_source(ds)} l "
                    f"LEFT JOIN {_source(target)} r ON {pred}")
    ext = _eob(ds)
    ext.setdefault("key_translations",[]).append(dict(relationship=relation,canonical=canonical,
                                                       columns=columns))
    ds["custom_extensions"] = extension(**ext)
    return list(zip(columns,canonical))
