"""Concrete entity roles inferred from selected endpoints and physical grain."""
from collections import defaultdict

import pyarrow as pa

from ..recovery.datatypes import infer_text
from .keys import identifier, tokens
from ..v16_flags import enabled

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
    """Collect independently supported facets. Preserve the exclusive legacy ablation."""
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
    for c in names:
        if (identifier(c) and c not in key and not names[c]&{"number","sequence","postal","zip"}
                and len(names[c])>1 and c in rel.profiles and
                1<rel.profiles[c]["ndv"]<rel.profiles[c]["n"]):
            roles.add(c)
    temporal = [c for c in names if rel.attributes[c].temporal]
    if enabled("mc") and temporal:
        # A date lookup describes time. It cannot independently witness
        # another participant in the occurrence.
        roles.difference_update(temporal)
        links = [j for j in links if any(c in roles for c,_ in j.pairs)]
    participants = sorted({relations[j.right].context.root for j in links})
    numeric = {c for t in rel.members for c in t.tags.get("numeric_measures",())}
    measures = [c for c in names if c in numeric and c not in roles|key]
    if enabled("mc"):
        facets = {}
        def add(role,cols):
            if len(set(cols))>=2:
                facets[role] = list(dict.fromkeys(cols))
        # Locations and contact details describe participants on a fact row.
        # They cannot by themselves change the subject of that row.
        occurrence = bool(relation&_OCCURRENCE or relation & {"event","events","facts","fact"})
        fact = (occurrence or len(participants)>=2 or measures and
                (roles or temporal or fields("amount","quantity","revenue","payment","total")))
        if not fact:
            # Distinguish the subject's own title and contact from those
            # of a named participant. A postal address alone is incidental.
            subject = relation.union(*(names[c] for c in key))
            own_titles = [c for c in titles if names[c]-subject <=
                          {"first","last","full","display","name","title","label","description"}]
            direct = [c for c in contacts if names[c]-subject <=
                      {"email","mail","contact","mobile","phone","fax","address","number"}]
            if own_titles and direct:
                add("contactable party",own_titles+direct)
            places = {"place","location","city","country","state","region","territory","province"}
            axes = {"latitude","lat","longitude","lon","lng"}
            def coordinates(cols,exclude):
                return {c:tuple(t for t in tokens(c) if t not in axes) for c in cols
                        if c not in exclude and names[c]-axes<=subject and rel.attributes[c].numeric}
            lat = coordinates(latitude,longitude)
            lon = coordinates(longitude,latitude)
            matched = set(lat.values())&set(lon.values())
            paired = [c for c,role in (lat|lon).items() if role in matched]
            if titles and (paired or len(geographic)>=2 and subject&places):
                add("geographic place",titles+paired+geographic)
            if titles and catalog:
                add("catalog item",titles+catalog)
        issued = fields("author","issuer","issued","published")
        if temporal and issued and (titles or fields("reference","number","version")):
            add("dated record",temporal+issued+titles)
        # A transaction can record an amount without measuring anything.
        # Measurements need no default aggregate to witness their type.
        observation = relation & {"observation","observations","reading","readings","measurement","measurements"}
        eligible = set(measures)
        readings = [c for c in names if c not in roles and c not in key
                    and (names[c] in ({"measurement"},{"reading"}) or observation and
                         (names[c]=={"value"} or c in eligible))
                    and rel.attributes[c].numeric and not rel.attributes[c].codes
                    and not rel.attributes[c].items.get("value_labels")]
        if temporal and (len(roles)>=2 or (roles or occurrence) and (measures or readings)):
            add("timed occurrence",temporal+sorted(roles)+measures+readings)
        if temporal and readings and (roles or occurrence):
            add("quantitative observation",temporal+readings)
        if len(participants)>=2 and not temporal and set(names)<=endpoints|key|set(measures):
            add("participant association",sorted(endpoints))
        if not facets:
            return
        columns = list(dict.fromkeys(c for fields_ in facets.values() for c in fields_))
        anchors = [rel.fields[c].id for c in columns]
        anchors.extend(participants)
        strong = bool(identity and measures and len({j.right for j in links if j.kind=="STRICT_FK"})>=2)
        ctx = rel.context.at_anchors(objects,anchors)
        return ctx.evidence("ENTITY_SIGNATURE",
                dict(facets=facets,columns=columns,grain=sorted(key),group=participants,
                     measures=measures,strong=strong),anchors=tuple(anchors))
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
