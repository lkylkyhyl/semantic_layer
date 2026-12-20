"""Concrete entity roles inferred from selected endpoints and physical grain."""
from collections import defaultdict

import pyarrow as pa

from ..recovery.datatypes import infer_text
from .keys import identifier, tokens

# Features describe different dimensions of a role. A lookup with a date
# alone, or a row with an incidental numeric code, supplies no occurrence.
_AUDIT = {"created","updated","modified","deleted","birth","birthdate","dob","expiry",
          "expiration","valid","effective","registered","registration","founded","incorporated"}
_TIME = {"time","date","datetime","timestamp","occurred","observed","issued","published",
         "recorded","started","ended","start","end","when"}
_OCCURRENCE = {"activity","activities","visit","visits","transaction","transactions","payment",
               "payments","orders","order","incident","incidents","observation","observations",
               "measurement","measurements","reading","readings","session","sessions","shipment",
               "shipments","execution","executions","sale","sales","log","logs"}


def temporal_values(name,data):
    """A time-like heading alone does not establish a temporal grain."""
    terms = set(tokens(name))
    if len(data)==data.null_count or terms&_AUDIT or identifier(name):
        return False
    if pa.types.is_date(data.type) or pa.types.is_timestamp(data.type) or pa.types.is_time(data.type):
        return True
    if terms&_TIME and (pa.types.is_string(data.type) or pa.types.is_large_string(data.type)):
        return infer_text(data).startswith(("date","time"))
    return False


def signature(rel, identity, outgoing, relations, objects):
    """Return one coherent interpretation with the exact supporting columns."""
    names = {c:set(tokens(c)) for c in rel.columns}
    def fields(*words):
        return [c for c in names if names[c].intersection(words)]
    titles = fields("name","title","label","description")
    contacts = fields("email","mail","phone","mobile","contact","fax")
    latitude = fields("latitude","lat")
    longitude = fields("longitude","lon","lng")
    geographic = fields("address","city","country","state","region","zipcode","postal","postcode")
    catalog = fields("sku","model","serial","barcode","isbn","manufacturer","brand")
    key = set(identity.columns if identity else ())
    relation = set(tokens(rel.name))
    links = [j for j in outgoing if j.left!=j.right and (j.declared or j.alignment>=6)]
    endpoints = {a for j in links for a,_ in j.pairs}
    roles = set(endpoints)
    participants = sorted({relations[j.right].context.root for j in links})
    for c in names:
        if (identifier(c) and c not in key and not names[c]&{"number","sequence","postal","zip"}
                and len(names[c])>1 and c in rel.profiles and
                1<rel.profiles[c]["ndv"]<rel.profiles[c]["n"]):
            roles.add(c)
    temporal = [c for c in names if rel.attributes[c].temporal]
    numeric = {c for t in rel.members for c in t.tags.get("numeric_measures",())}
    measures = [c for c in names if c in numeric and c not in roles|key]
    role, support, strong, group = "", [], False, ()
    if titles and contacts and len(set(titles+contacts))>=2:
        role,support = "contactable party",titles+contacts
    elif titles and (latitude and longitude or len(geographic)>=2):
        role,support = "geographic place",titles+latitude+longitude+geographic
    elif titles and catalog:
        role,support = "catalog item",titles+catalog
    elif (temporal and (roles and (measures or len(roles)>=2) or relation&_OCCURRENCE and measures)
          and (not titles or relation&_OCCURRENCE or len(temporal)>=2)):
        role,support = "timed occurrence",temporal+sorted(roles)+measures
        strong = bool(measures and len({j.right for j in links if j.kind=="STRICT_FK"})>=2 and identity)
    elif (temporal and fields("author","issuer","issued","published") and
          (titles or fields("reference","number","version"))):
        role,support = "dated record",temporal+fields("author","issuer","issued","published")+titles
    elif (len(participants)>=2 and not temporal and not titles and
          set(names)<=endpoints|key|set(measures)):
        # Count matching participants only when the selected links point
        # at the same subjects. Two arbitrary two-FK rows need not cohere.
        role,support,group = "participant association",sorted(endpoints),participants
    if role and len(set(support))>=2:
        anchors = [rel.fields[c].id for c in dict.fromkeys(support)]
        if role in ("timed occurrence","participant association"):
            anchors.extend(participants)
        ctx = rel.context.at_anchors(objects,anchors)
        return ctx.evidence("ENTITY_SIGNATURE",
                dict(role=role,columns=list(dict.fromkeys(support)),grain=sorted(key),
                     participants=len(participants),group=group,measures=measures,strong=strong),
                anchors=tuple(anchors))


def groups(entities, signatures):
    """Group distinct sources only. Separate reader bindings can be shards."""
    by_role = defaultdict(list)
    for name, (owner, signature) in sorted(signatures.items()):
        if name in entities:
            by_role[signature["role"],tuple(signature.get("group",()))].append((owner,name,signature))
    for (role,_),items in sorted(by_role.items()):
        if len({owner for owner,_,_ in items})<2 and not any(s["strong"] for _,_,s in items):
            continue
        # The role name is composed from the shared semantic signature.
        name = "".join(term.capitalize() for term in role.split())
        yield name,role,[entities[n][0] for _,n,_ in items]


def extend(child, parent, concepts):
    """Add an inheritance edge only if its reverse path is absent."""
    name = child["concept"]
    todo,seen = [parent],set()
    while todo:
        current = todo.pop()
        if current==name or current not in concepts:
            return False
        if current not in seen:
            todo.extend(concepts[current].get("extends",()))
            seen.add(current)
    if parent not in child.get("extends",()):
        child.setdefault("extends",[]).append(parent)
    return True
