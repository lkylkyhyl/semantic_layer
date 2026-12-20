"""Materialize verified decisions as typed, anchored, content-addressed programs."""
from dataclasses import replace
from collections import defaultdict
from functools import reduce

from ..canonical import canonical_json, digest
from ..ir import (Atom, Backbone, ConflictClause, ConflictWitness, DecisionSlot, EvidenceState as E,
                  ExposurePolicy as X, Expr, ParamPolicy as P, SourceBindingKind as B, View, make)
from ..runtime.typecheck import family
from .attributes import distinct_items, linked_facts
from .hierarchy import signature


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
        self._decisions(solution)
        self.outgoing = defaultdict(list)
        for key in pool.links:
            j = self.chosen[key]
            if j and (j.declared or j.kind=="STRICT_FK"):
                self.outgoing[j.left].append(j)

    def add(self,obj,*,root=False):
        self.ids[obj.id] = obj
        if root and obj.id not in self.roots:
            self.roots.append(obj.id)
        return obj.id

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
        if key and key.kind=="LOGICAL":
            evidence.extend(key.evidence)
        for name,facts in linked_facts(rel,self.outgoing[rel.id],self.relations).items():
            items = {k:v for k,v in distinct_items(facts.items).items() if k in ("unit","na_values","value_labels")}
            if items:
                field = rel.fields[name].id
                anchors = dict.fromkeys([field,*(a for k in items for a in facts.anchors[k])])
                ctx = rel.context.at_anchors(self.ids,anchors)
                evidence.append(ctx.evidence("FIELD_SEMANTICS",dict(field=field,items=items),
                                             anchors=tuple(anchors)))
        if role := signature(rel,key,self.outgoing[rel.id],self.relations,self.ids):
            evidence.append(role)
        for ev in evidence:
            self.add(ev)
        self.view(rel,"entity",q,keys=identity,bindings=policy,evidence=evidence)
        name = rel.id+":bundle"
        bundle = self.chosen.get(name)
        if bundle:
            self.bundle(rel,bundle,self.slots[name])
        for k,choice in self.pool.choices.items():
            if choice.owner!=rel.id or choice.kind!="guard" or not self.chosen[k]:
                continue
            col,values = self.chosen[k]
            field = rel.fields[col]
            for value in values:
                literal = self.atom(rel,value,field.dtype,"LIT",field.id)
                lit = self.expr("LIT",(literal,),field.dtype)
                guard = self.expr("EQ",(self.col(rel,col),lit),"BOOL")
                filtered = self.expr("FILTER",(q,guard))
                self.view(rel,self.ids[self.slots[k]].selected,filtered,keys=identity,
                          roles=(("src",rel.view.id),("dst",literal)),guard=guard,
                          binding=B.GUARDED_CONSTANT,bindings=(("guard",self.slots[k]),),evidence=choice.evidence)

    def bundle(self,rel,bundle,sid):
        roles = tuple((f"key{i}",self.col(rel,k)) for i,k in enumerate(bundle.key))
        bindings = (("entity_bundle",sid),)
        if bundle.layout:
            plan = self.atom(rel,bundle.layout.program)
            q = self.expr("UNPIVOT",(rel.view.q,plan))
            ordinal = self.expr("REF",(self.atom(rel,"column_ordinal","RID"),),"RID")
            self.view(rel,bundle.mode,q,grain=(*rel.view.g,ordinal),bindings=bindings,evidence=bundle.evidence)
        elif bundle.mode=="SAME_ROW_RELATION":
            self.view(rel,bundle.mode,rel.view.q,roles=roles,binding=B.SAME_ROW,
                      bindings=bindings,evidence=bundle.evidence)
        else:
            plan = self.atom(rel,(*bundle.key,*bundle.attributes))
            q = self.expr("PROJECT",(rel.view.q,plan))
            self.view(rel,bundle.mode,q,keys=tuple(v for _,v in roles),bindings=bindings,evidence=bundle.evidence)

    def join(self,j,base=None,link=None):
        left,right = self.relations[j.left],self.relations[j.right]
        eqs = [self.expr("EQ",(self.col(left,a),self.col(right,b)),"BOOL") for a,b in j.pairs]
        pred = reduce(lambda x,y:self.expr("AND",(x,y),"BOOL"),eqs)
        slots = self.enrichment.bindings(self,link) if self.enrichment and link else ()
        return self.expr("JOIN",(self.atom(left,"INNER"),base or left.view.q,right.view.q,pred),slots=slots)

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
            grain = tuple(dict.fromkeys(left.view.g+right.view.g))
            self.view(left,"relationship",self.join(j,link=key),grain=grain,bindings=slots,
                      roles=(("src",left.view.id),("dst",right.view.id)),binding=j.binding,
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
            self.view(left,"association",query,bindings=(("association",self.slots[label]),),
                      roles=roles,binding=B.VIA_ASSOCIATION,sources=tuple(dict.fromkeys(sources)))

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
