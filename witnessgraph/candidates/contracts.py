"""Materialize verified decisions as typed, anchored, content-addressed programs."""
from dataclasses import replace
from collections import defaultdict
from functools import reduce

from ..canonical import canonical_json, digest
from ..ir import (Atom, Backbone, ConflictClause, ConflictWitness, DecisionSlot, EvidenceState as E,
                  ExposurePolicy as X, Expr, FieldRef, ParamPolicy as P, SourceBindingKind as B, View, make)
from ..runtime.typecheck import family
from ..solver.backbone import proposition_backbone
from ..solver.cegis import WitnessCEGIS
from ..v16_flags import enabled
from ..verify.decomposition import owns
from .attributes import linked_facts
from .hierarchy import signature
from .identity import participant_paths


class Programs:
    def __init__(self,graph,pool,solution,enrichment=None):
        self.graph,self.pool = graph,pool
        self.enrichment = enrichment
        self.edges = set(graph.dependencies)
        self.ids = {o.id:o for o in graph.objects}
        self.roots,self.checks = list(graph.roots),list(graph.checks)
        self.explanations = list(graph.explanations)
        self.relations = {r.id:r for r in pool.relations}
        self.slots = {}
        self.chosen = {}
        self.columns = {}
        self.layouts = {}
        self.filters = {}
        self.reverse = None
        self._decisions(solution)
        self.outgoing = defaultdict(list)
        for key in pool.links:
            j = self.chosen[key]
            if j and not j.guard and not j.left_layout and not j.right_layout and (j.declared or j.kind=="STRICT_FK"):
                self.outgoing[j.left].append(j)
        if enabled("mb"):
            # A dictionary field can itself reference another table. Resolve
            # competing definitions on both ends before authorizing a domain.
            self.linked = {r.id:linked_facts(r,self.outgoing[r.id],self.relations) for r in pool.relations}

    def add(self,obj,*,root=False):
        self.ids[obj.id] = obj
        if root and obj.id not in self.roots:
            self.roots.append(obj.id)
        return obj.id

    def _ownership(self, name, choice, solution):
        rel = self.relations[choice.owner]
        selected = choice.values[solution.assignment[name]]
        verified = rel.diagnostics.get("lossless",set())
        if not selected or not verified:
            return
        identity = choice.owner+":identity"
        for part in selected.projections or (selected,):
            attrs = set(part.attributes)
            # A rival base identity can reserve a proposed dependent as
            # part of its own identifier, even if the bundle never changes.
            reserved = {v for v,k in self.pool.choices[identity].values.items()
                        if k and attrs.intersection(k.columns)}
            scope = (name,identity) if reserved else (name,)
            def proposition(h):
                return (not reserved or h[identity] not in reserved) and owns(
                    choice.values[h[name]],part.key,attrs,verified)
            if not proposition(solution.assignment):
                continue
            if any(solution.proofs[k].state != Backbone.DETERMINED for k in scope):
                # Recheck the unconditional problem even in a policy-pinned epoch.
                if self.reverse is None:
                    self.reverse = WitnessCEGIS(self.pool.domains,self.pool.factors,self.pool.verifier())
                proof = proposition_backbone(self.reverse.verified,solution.assignment,solution.score,
                                             proposition,scope=scope)
                if proof.state != Backbone.DETERMINED:
                    continue
            rows = sum(t.rows for t in rel.members)
            claim = dict(key=part.key,attributes=sorted(attrs),selection=selected.id,
                         optimum=solution.score[:4],occurrences=rows)
            yield self.add(rel.context.evidence("LOSSLESS_OWNERSHIP",claim,support=(rows,rows),
                anchors=tuple(rel.fields[c].id for c in (*part.key,*part.attributes))))

    def _decisions(self,solution):
        h = solution.assignment
        certificate = digest((solution.score,h,solution.cuts))
        for name,choice in self.pool.choices.items():
            proof = solution.proofs[name]
            selected = h[name]
            ambiguous = proof.state==Backbone.UNDERDETERMINED
            state = E.UNDERDETERMINED if ambiguous else E.SUPPORTED
            policy,tag = X.CONDITIONAL,"STRUCTURAL_CHOICE"
            if selected in ("UNRESOLVED","OFF") or proof.state==Backbone.UNKNOWN:
                policy,tag = X.CANDIDATE,None
            elif choice.declared and proof.state==Backbone.DETERMINED:
                state,policy,tag = E.DECLARED,X.DIRECT,None
            elif choice.kind=="cardinality":
                tag = "CARD_MAXENT_V1"
            ev = tuple(dict.fromkeys(self.add(e) for e in choice.evidence))
            if enabled("ma") and choice.kind=="entity_bundle":
                ev = (*ev,*self._ownership(name,choice,solution))
            if self.enrichment and name in self.enrichment.policies:
                self.slots[name] = self.add(self.enrichment.decision(name))
                self.chosen[name] = choice.values[selected]
                continue
            if choice.kind=="annotation" and selected!="OFF":
                tag = "SOURCE_LABEL"
            alt = proof.alternative[name] if proof.alternative else None
            slot = make(DecisionSlot,kind=choice.kind,domain=self.pool.domains[name],selected=selected,
                        backbone=proof.state,state=state,exposure=policy,param=P.FIXED,evidence=ev,
                        assumption_tag=tag,proof=digest((certificate,name,proof.state,alt,proof.reason)))
            self.slots[name] = self.add(slot)
            self.chosen[name] = choice.values[selected]
        for w,c in zip(solution.witnesses,solution.clauses,strict=True):
            support = tuple((self.slots[k],v) for k,v in w.support)
            witness = make(ConflictWitness,check=w.check,scope_hash=w.scope_hash,anchors=w.anchors,
                           expected=w.expected,observed=w.observed,replay=w.replay,support=support)
            forbidden = tuple((self.slots[k],v) for k,v in c.forbidden)
            clause = make(ConflictClause,witness=self.add(witness),scope_hash=c.scope_hash,
                          forbidden=forbidden,minimal=c.minimal)
            self.checks.append((self.add(clause),"PASS",c.scope_hash))
        for check in self.pool.checks:
            key = self.slots.get(check.id,check.id)
            status = "PASS"
            if self.enrichment and check.id.startswith("program:"):
                replay = self.enrichment.observations[check.id.removeprefix("program:")]
                status = replay.status
                if status=="UNOBSERVABLE":
                    self.explanations.append((key,replay.reason))
            self.checks.append((key,status,check.batch[0]))

    def atom(self,rel,value,dtype="PLAN",kind="PLAN",anchor=None):
        return self.add(make(Atom,kind=kind,dtype=dtype,value_json=canonical_json(value),
                             anchors=(anchor or rel.context.root,)))

    def expr(self,op,args,dtype="REL",slots=(),unit=None,root=False):
        return self.add(make(Expr,op=op,args=args,dtype=dtype,unit=unit,slots=slots),root=root)

    def col(self,rel,name):
        return self.columns[rel.id,name]

    def branch(self,rel,col,value):
        key = rel.id,col,value
        if key not in self.filters:
            if enabled("mc"):
                from ..verify.populations import Guard, Term
                condition = col if isinstance(col,Guard) else Guard((Term(rel.fields[col],"EQ",(value,)),))
                guard,literal = condition.emit(self,rel)
            else:
                field = rel.fields[col]
                literal = self.atom(rel,value,field.dtype,"LIT",field.id)
                lit = self.expr("LIT",(literal,),field.dtype)
                guard = self.expr("EQ",(self.col(rel,col),lit),"BOOL")
            self.filters[key] = guard,self.expr("FILTER",(rel.view.q,guard)),literal
        return self.filters[key]

    def view(self,rel,kind,query,*,keys=(),grain=None,bindings=(),roles=(),binding=None,
             sources=None,guard=None,evidence=()):
        if self.enrichment:
            bindings = self.enrichment.decorate(self,bindings)
        return self.add(make(View,kind=kind,q=query,k=keys,g=grain if grain is not None else rel.view.g,
                             guard=guard,namespace=rel.context.root if keys else None,binding=binding,
                             roles=roles,slots=bindings,sources=sources or (rel.context.root,),
                             evidence=tuple(e.id for e in evidence)),root=True)

    def entity(self,rel):
        q = rel.view.q
        for name,f in rel.fields.items():
            self.columns[rel.id,name] = self.expr("COL",(q,f.id),f.dtype,unit=f.unit)
        key = self.chosen[rel.id+":identity"]
        policy = [("identity",self.slots[rel.id+":identity"])]
        if rel.id+":family" in self.slots:
            policy.append(("family",self.slots[rel.id+":family"]))
        identity = tuple(self.col(rel,k) for k in key.columns) if key else ()
        evidence = []
        if enabled("ma"):
            if member:=rel.diagnostics.get("member_identity"):
                evidence.append(member)
            if not key:
                rows = sum(t.rows for t in rel.members)
                evidence.append(rel.context.evidence("OCCURRENCE_ID",
                    dict(identity_kind="occurrence",locator=rel.view.g,rows=rows),
                    valid=True if rows else None,support=(rows,rows)))
        if key and key.kind=="LOGICAL":
            evidence.extend(key.evidence)
        if enabled("mb"):
            for plan in rel.diagnostics.get("row_domains",()):
                n = plan["support"]
                evidence.append(rel.context.evidence("ROW_DOMAIN",plan,support=(n,n),
                    anchors=(plan["left"],plan["right"])))
        if enabled("mb"):
            from ..verify.domains import certify_lookups
            certify_lookups(rel,self.linked,self.outgoing[rel.id],self.relations,self.ids)
            linked = self.linked[rel.id]
        else:
            linked = linked_facts(rel,self.outgoing[rel.id],self.relations)
        for name,facts in linked.items():
            items = {k:v for k,v in facts.confirmed_items().items() if k in ("unit","na_values","value_labels")}
            if enabled("mb"):
                field = rel.fields[name].id
                if facts.enum_basis=="boolean" and "value_labels" not in items and not facts.conflict:
                    items["enum"] = facts.items["enum"]
                if facts.contract:
                    atom = self.atom(rel,facts.contract,"BOOL","DOMAIN",field)
                    n = facts.contract["support"]
                    evidence.append(rel.context.evidence("DOMAIN_REPLAY",dict(field=field,atom=atom),
                        support=(n,n),anchors=(field,atom)))
                if "value_labels" in items or "na_values" in items or facts.marker_classes:
                    sources = facts.decoder_anchors(field)
                    ctx = rel.context.at_anchors(self.ids,sources)
                    evidence.append(ctx.evidence("FIELD_DECODER",
                        dict(field=field,unresolved=facts.unresolved() if "value_labels" in items else [],
                             definitions=facts.definitions,classifications=facts.classifications(),
                             decoded=items.get("value_labels",{}),missing=items.get("na_values",())),
                        anchors=sources))
            if items:
                field = rel.fields[name].id
                anchors = dict.fromkeys([field,*(a for k in items for a in facts.anchors[k])])
                ctx = rel.context.at_anchors(self.ids,anchors)
                evidence.append(ctx.evidence("FIELD_SEMANTICS",dict(field=field,items=items),
                                             anchors=tuple(anchors)))
        if key and key.kind!="LOGICAL":
            for prefix,items in self.pool.boolean_families.get(rel.id,{}).items():
                evidence.append(rel.context.evidence("BOOLEAN_FAMILY",dict(prefix=prefix,items=items),
                    anchors=tuple(rel.fields[c].id for _,c in items)))
        if role := signature(rel,key,self.outgoing[rel.id],self.relations,self.ids):
            evidence.append(role)
        for ev in evidence:
            self.add(ev)
        subject = self.view(rel,"entity",q,keys=identity,bindings=policy,evidence=evidence)
        name = rel.id+":bundle"
        bundle = self.chosen.get(name)
        if bundle:
            for part in bundle.projections or (bundle,):
                self.bundle(rel,part,self.slots[name])
        for col,plan in rel.guards.items():
            k = rel.id+":guard:"+col
            if not self.chosen[k]:
                continue
            kind = self.ids[self.slots[k]].selected
            _,values = self.chosen[k]
            for value in values:
                plan_def = plan.definitions.get(value) if kind=="GUARDED_SUBTYPE" else None
                guard,filtered,literal = self.branch(rel,plan_def[0] if plan_def else col,value)
                roles = [("src",subject)]
                if kind=="GUARDED_CONSTANT":
                    roles.append(("dst",literal))
                else:
                    roles.extend((f"payload{i}",self.col(rel,c)) for i,c in enumerate(plan.payloads.get(value,())))
                witnesses = plan.evidence
                if enabled("mc") and kind=="GUARDED_SUBTYPE" and (n:=plan.counts.get(value)):
                    field = rel.fields[col].id
                    anchors = [field]
                    # View roles are canonicalized by name, including multi-digit suffixes.
                    claim = dict(predicate=guard,subject=subject,keys=identity,payload=sorted(roles[1:]),
                                 field=field,value=value,count=n)
                    if plan_def:
                        clause,text = plan_def
                        claim.update(definition=text,declaration=rel.view.evidence[0],physical=rel.view.id)
                        anchors.extend(t.field.id for t in clause.terms)
                    population = rel.context.evidence("GUARD_POPULATION",claim,
                        support=(n,sum(t.rows for t in rel.members)),anchors=tuple(dict.fromkeys(anchors)))
                    self.add(population)
                    witnesses = (*witnesses,population)
                self.view(rel,kind,filtered,keys=identity,roles=roles,guard=guard,binding=B(kind),
                          bindings=(("guard",self.slots[k]),),evidence=witnesses)

    def bundle(self,rel,bundle,sid):
        roles = tuple((f"key{i}",self.col(rel,k)) for i,k in enumerate(bundle.key))
        bindings = (("entity_bundle",sid),)
        if bundle.layout:
            plan = self.atom(rel,bundle.layout.program)
            transpose = bundle.mode=="TRANSPOSE_TABLE"
            q = self.expr("TRANSPOSE" if transpose else "UNPIVOT",(rel.view.q,plan))
            ordinal = self.expr("REF",(self.atom(rel,"column_ordinal","RID"),),"RID")
            grain = (ordinal,) if transpose else (*rel.view.g,ordinal)
            owner = self.view(rel,bundle.mode,q,grain=grain,bindings=bindings,evidence=bundle.evidence)
            self.layouts[rel.id,bundle.id] = self.ids[owner]
            if transpose:
                names = bundle.layout.attributes
                lineage = tuple(f.id for f in rel.fields.values())
            elif bundle.layout.kind=="PERIOD":
                names = (bundle.layout.period_type,)
                lineage = tuple(rel.fields[rel.columns[g[0]]].id for g in bundle.layout.groups)
            else:
                return
            for i,name in enumerate(names):
                field = make(FieldRef,owner=owner,ordinal=i,raw=name,name=name,dtype="string",unit=None,
                             nullable=False,lineage=lineage)
                self.columns[owner,name] = self.expr("COL",(owner,self.add(field)),field.dtype)
        elif bundle.mode=="SAME_ROW_RELATION":
            self.view(rel,bundle.mode,rel.view.q,roles=roles,binding=B.SAME_ROW,
                      bindings=bindings,evidence=bundle.evidence)
        else:
            plan = self.atom(rel,(*bundle.key,*bundle.attributes))
            q = self.expr("PROJECT",(rel.view.q,plan))
            self.view(rel,bundle.mode,q,keys=tuple(v for _,v in roles),bindings=bindings,evidence=bundle.evidence)

    def endpoints(self,j):
        return (self.layouts.get((j.left,j.left_layout),self.relations[j.left].view),
                self.layouts.get((j.right,j.right_layout),self.relations[j.right].view))

    def join(self,j,base=None,link=None):
        left,right = self.relations[j.left],self.relations[j.right]
        src,dst = self.endpoints(j)
        eqs = [self.expr("EQ",(self.columns[src.id if j.left_layout else left.id,a],
                               self.columns[dst.id if j.right_layout else right.id,b]),"BOOL") for a,b in j.pairs]
        pred = reduce(lambda x,y:self.expr("AND",(x,y),"BOOL"),eqs)
        slots = self.enrichment.bindings(self,link) if self.enrichment and link else ()
        return self.expr("JOIN",(self.atom(left,"INNER"),base or src.q,dst.q,pred),slots=slots)

    def links(self):
        for label,(a,b) in self.pool.alignments.items():
            if not self.chosen[label]:
                continue
            left,right = self.relations[a],self.relations[b]
            query = self.expr("UNION_ALL",(left.view.q,right.view.q))
            self.view(left,"horizontal_union",query,bindings=(("entity_layout",self.slots[label]),),
                      roles=(("left",left.view.id),("right",right.view.id)),
                      sources=(left.context.root,right.context.root),evidence=self.pool.choices[label].evidence)
        for key,card in self.pool.links.items():
            j = self.chosen[key]
            if j is None:
                continue
            left,right = self.relations[j.left],self.relations[j.right]
            slots = [("join_key",self.slots[key]),("cardinality",self.slots[card])]
            if key+":layout" in self.slots:
                slots.append(("entity_layout",self.slots[key+":layout"]))
                if key+":layout:explanation" in self.slots:
                    slots.append(("identity_explanation",self.slots[key+":layout:explanation"]))
            src,dst = self.endpoints(j)
            grain = tuple(dict.fromkeys(src.g+dst.g))
            guard,base = None,None
            if j.guard:
                guard,base,_ = self.branch(left,*j.guard)
            self.view(left,"relationship",self.join(j,base,link=key),grain=grain,bindings=slots,guard=guard,
                      roles=(("src",src.id),("dst",dst.id)),binding=j.binding,
                      sources=tuple(dict.fromkeys((left.context.root,right.context.root))),evidence=j.evidence)
        for label,keys in self.pool.topology.items():
            if self.pool.choices[label].kind!="association" or self.ids[self.slots[label]].selected=="UNRESOLVED":
                continue
            joins = [self.chosen[k] for k in keys]
            left = self.relations[joins[0].left]
            query = left.view.q
            sources,roles = [left.context.root],[("via",left.view.id)]
            for i,j in enumerate(joins):
                right = self.relations[j.right]
                query = self.join(j,query,keys[i])
                sources.append(right.context.root)
                roles.append((f"endpoint{i}",right.view.id))
            evidence = ()
            if enabled("ma"):
                paths = [dict(left=a.id,right=b.id,basis=basis) for a,b,basis in participant_paths(left,joins)]
                if paths:
                    anchors = tuple(dict.fromkeys([left.context.root,*(self.relations[j.right].context.root
                        for j in joins if any(j.id in (p["left"],p["right"]) for p in paths))]))
                    ctx = left.context.at_anchors(self.ids,anchors)
                    ev = ctx.evidence("PARTICIPANT_PATHS",paths,anchors=anchors)
                    self.add(ev)
                    evidence = (ev,)
            self.view(left,"association",query,bindings=(("association",self.slots[label]),),
                      roles=roles,binding=B.VIA_ASSOCIATION,sources=tuple(dict.fromkeys(sources)),evidence=evidence)

    def analytics(self,rel):
        """Parameterize ranges and denominator policy. This introduces no business thresholds."""
        query = rel.view.q
        measures = []
        for name,f in rel.fields.items():
            if f.dtype.lower().startswith(("list","large_list","array")):
                self.expr("UNNEST",(query,self.col(rel,name)),root=True)
            if family(f)=="NUMERIC" or (f.ordinal<len(rel.members[0].types)
                                         and rel.members[0].types[f.ordinal]=="number"):
                measures.append(name)
        if not measures:
            return
        observed = [k for k in measures if not rel.profiles.get(k,{}).get("integer",False)]
        name = (observed or measures)[0]
        field,value = rel.fields[name],self.col(rel,name)
        if family(field)!="NUMERIC":
            value = self.expr("CAST",(value,self.atom(rel,"DECIMAL","TYPE")),"DECIMAL")
        dtype = self.ids[value].dtype
        bounds = [self.expr("PARAM",(self.atom(rel,param,dtype,"PARAM",field.id),),dtype) for param in ("lower","upper")]
        slots = self.enrichment.bindings(self,rel.id+":range") if self.enrichment else ()
        pred = self.expr("RANGE_CONTAINS",(value,*bounds),"BOOL",slots=slots)
        filtered = self.expr("FILTER",(query,pred),root=True)
        total = self.expr("COUNT_ROWS",(query,),"INT64")
        count = self.expr("COUNT_ROWS",(filtered,),"INT64")
        self.expr("RATIO",(count,total),"DECIMAL",slots=(("zero_denominator_policy",
                  self.slots[rel.id+":zero"]),),root=True)
        keys = [k for k,p in rel.profiles.items() if k!=name and 1<p["ndv"]<p["n"]]
        if keys:
            partition = self.col(rel,keys[0])
            self.expr("GROUP_BY",(query,partition,total),root=True)
            frame = self.atom(rel,{"frame":"FULL_PARTITION","order":[]})
            self.expr("WINDOW",(query,partition,frame,total),root=True)

    def finish(self):
        for rel in self.pool.relations:
            self.entity(rel)
            self.analytics(rel)
        self.links()
        if self.enrichment:
            self.enrichment.extend(self)
        return replace(self.graph,objects=tuple(self.ids.values()),roots=tuple(self.roots),
                       dependencies=tuple(sorted(self.edges)),checks=tuple(self.checks),
                       explanations=tuple(self.explanations))


def synthesize(graph,pool,solution,enrichment=None):
    return Programs(graph,pool,solution,enrichment).finish()
