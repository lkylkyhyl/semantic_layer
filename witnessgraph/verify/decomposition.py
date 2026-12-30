"""Independent checks of subject projection, reference and incidence witnesses."""
from ..ir import Backbone, Completeness, EvidenceState
from ..v16_flags import enabled
from .indexes import qi


def lossless_projection(index, keys, attributes):
    """Reconstruct each original occurrence through its determinant.

    The retained side carries position and all payload. Join only on K, then
    check one match per position and equality of every transferred cell.
    """
    cols = (*keys,*attributes)
    if (not keys or not attributes or not index.rows or len(set(cols)) != len(cols)
            or any(k in index.missing or index.data[k].null_count for k in cols)):
        return False
    # Reject an inconsistent proposal before joining, even if a stale
    # upstream FD claim would cause a quadratic match explosion.
    key_sql = ",".join(map(qi,keys))
    fields = ",".join(map(qi,cols))
    conflicts = f"""SELECT 1 FROM (SELECT DISTINCT {fields} FROM {index.table})
                    GROUP BY {key_sql} HAVING count(*)>1 LIMIT 1"""
    if index.con.execute(conflicts).fetchall():
        return False
    on = " AND ".join(f"o.{qi(k)} = s.{qi(k)}" for k in keys)
    same = " AND ".join(f"o.{qi(k)} IS NOT DISTINCT FROM s.{qi(k)}" for k in attributes)
    sql = f"""WITH subjects AS (SELECT DISTINCT {fields} FROM {index.table})
              SELECT count(*), count(DISTINCT o.{qi(index.pos)}), bool_and({same})
              FROM {index.table} o JOIN subjects s ON {on}"""
    return index.con.execute(sql).fetchall()[0] == (index.rows,index.rows,True)


def owns(bundle, keys, attrs, verified):
    """The entire owned attribute set must have one and the same subject."""
    if not bundle:
        return False
    owners = set()
    for part in bundle.projections or (bundle,):
        if part.mode != "ENTITY_PROJECTION" or part.id not in verified:
            return False
        if attrs.intersection(part.key):
            return False
        if attrs.intersection(part.attributes):
            if set(part.key) != set(keys) or owners.intersection(part.attributes):
                return False
            owners.update(part.attributes)
    return attrs <= owners


def verified_reference(index, view, *, declared_incidence=False, observed_incidence=False):
    """Only explicit incidence checks may rely on sampled references."""
    if observed_incidence and not enabled("ma"):
        return False
    levels = {index.objects[s].completeness for s in view.sources}
    if view.guard or not levels <= {Completeness.COMPLETE,Completeness.SAMPLE}:
        return False
    level,state = Completeness.COMPLETE,EvidenceState.VERIFIED_INSTANCE
    if Completeness.SAMPLE in levels:
        if not (declared_incidence or observed_incidence):
            return False
        level,state = Completeness.SAMPLE,EvidenceState.SUPPORTED
    pairs = index.pairs(view)
    left,right = pairs[0][0].owner,pairs[0][1].owner
    cols = [[x.name,y.name] for x,y in pairs]
    if any(x.owner != left or y.owner != right for x,y in pairs):
        return False
    for test in ("IND","KEY_FREQ"):
        records = [index.objects[k] for k in view.evidence if index.objects[k].test == test]
        if len(records) != 1:
            return False
        ev, = records
        fact = index.fact(view,test)
        if (ev.state != state or ev.root != left
                or ev.completeness != level or fact.get("columns") != cols
                or fact.get("guard") or fact.get("right") != right):
            return False
        if observed_incidence and test=="IND" and ev.support!=(index.rows.get(left),)*2:
            return False
    ind,counts = index.inclusion(view),index.fact(view,"KEY_FREQ")
    if observed_incidence:
        # The selected relationship carries just its own observations. Its
        # slot may also contain evidence from competing, unselected joins.
        slot = index.objects.get(dict(view.slots).get("join_key"))
        if (not slot or slot.kind!="join_key" or slot.selected not in slot.domain
                or slot.selected=="OFF" or slot.backbone!=Backbone.DETERMINED
                or not set(view.evidence)<=set(slot.evidence)):
            return False
        if (view.sources!=(left,right) or left==right or not index.rows.get(left)
                or ind.get("kind")!="STRICT_FK" or ind.get("source_nulls")!=0
                or ind.get("target_nulls")!=0 or ind.get("non_null_rows")!=index.rows[left]
                or ind.get("orphans")!=0 or counts.get("zero")!=0 or counts.get("multi")!=0):
            return False
        if any(index.objects[k].test=="DDL_FK" for k in view.evidence):
            declared_incidence = True
    if declared_incidence:
        ddl = [index.objects[k] for k in view.evidence if index.objects[k].test=="DDL_FK"]
        if (len(ddl)!=1 or ddl[0].state!=EvidenceState.DECLARED
                or index.fact(view,"DDL_FK")!=[left,[right,cols,ind.get("match")]]
                or ind.get("kind")!="STRICT_FK" or ind.get("source_nulls")!=0
                or ind.get("orphans")!=0 or counts["zero"]!=0):
            return False
    return (ind.get("kind") in ("STRICT_FK","NULLABLE_LOOKUP") and ind.get("target_unique")
            and ind.get("max_fanout") == 1
            and not ind.get("orphans") and not counts["multi"] and counts["left"] == left
            and counts["rows"] == index.rows.get(left) and 0 < counts["pairs"] == ind.get("matched_rows")
            and counts["pairs"] + counts["zero"] == counts["rows"])
