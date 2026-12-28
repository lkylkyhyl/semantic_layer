"""An epoch-specific extension of the finite structural pool and its materializer."""
from collections import defaultdict
from dataclasses import replace
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
import re

from ..canonical import canonical_json, digest
from ..candidates.topology import Choice
from ..ir import Atom, DecisionSlot, make
from ..solver.cegis import Status, WitnessCEGIS
from ..solver.factors import Factor, ZERO, score, tabulate
from ..v16_flags import enabled
from ..verify.dispatch import Check, Verification
from .lowering import control
from .policies import Policy, apply_policies, decision, wildcard
from .replay import replay


class Enrichment:
    def __init__(self, base, docs, programs, observations, conflicts, sensitivities):
        traces = {k:replace(t,excluded=dict(t.excluded),comparisons=list(t.comparisons),
                            attempted=list(t.attempted),passed=list(t.passed),
                            new_evidence=list(t.new_evidence),stages=list(t.stages))
                  for k,t in base.traces.items()}
        choices = {k:replace(c,values=dict(c.values)) for k,c in base.choices.items()}
        self.pool = replace(base,domains=dict(base.domains),choices=choices,traces=traces,
                            factors=list(base.factors),checks=list(base.checks),contested=dict(base.contested))
        self.docs, self.programs, self.observations = docs, programs, dict(observations)
        self._observed_choices = {}
        self.conflicts, self.sensitivities = conflicts, sensitivities
        self.policies, self.annotations, self.attached = {}, defaultdict(list),defaultdict(dict)
        self.declarations, self.controls = {}, {}
        self._labels = None
        self.by_source = {r.context.root:r for r in base.relations}
        self.scope = next((r.context.scope for r in base.relations),None)
        self._hierarchies()
        for key,choice in base.choices.items():
            if choice.kind=="zero_denominator_policy":
                self.policies[key] = Policy(choice.kind)
                self._control(key[:-5]+":range",control("interval_boundary"))
        for key in base.links:
            self._join_policy(key)
        for plan in docs.plans:
            if plan.filters:
                self._join_policy(plan.key,include_null=False)
            if plan.body["ratio_definitions"]:
                self._control(plan.key,control("zero_denominator_policy"))
        for event in docs.findings:
            if event.key.startswith("membership:"):
                evidence = (*event.docs,event.evidence)
                self._control(event.key,control("empty_collection_policy",evidence,
                                                **docs.empty_conditions(event.field)),key=event.key)
                declared_null = wildcard(event.docs,"null_policy")
                self._control(event.key,control("null_policy",event.docs,
                                                fixed="WILDCARD" if declared_null else None))
                if event.peer:
                    self._join_policy(event.key,include_null=False)
            if event.key.startswith("scalar:"):
                self._control(event.key,control("null_policy",event.docs,fixed="WILDCARD"))
            if event.report["status"]=="ENUM_CONFLICT":
                self._control(event.key,control("domain",event.docs,fixed="UNRESOLVED"))
        for concept,alternatives in conflicts.items():
            key = "definition:"+concept
            evidence = tuple(programs[a[0]].origin for a in alternatives.values())
            self._add(key,"definition",(*alternatives,"UNRESOLVED"),evidence)
            self.policies[key] = Policy("definition",evidence)
            for ids in alternatives.values():
                for origin in ids:
                    self.declarations[origin] = key
        for origin,program in programs.items():
            slots = {}
            for expr,roles in program.controls.items():
                for kind,c in roles.items():
                    key = "clause:"+digest((origin,expr,kind))
                    slots[expr,kind] = self._control(key,c,key=key)
            self.controls[origin] = slots
            active = "program:"+origin
            self._add(active,"program",("ON","OFF"),(program.origin,))
            self._prefer(active,"ON")
            if enabled("me") and origin not in self.declarations:
                from ..candidates.metrics import certified_program
                if certified_program(program,observations[origin],self.by_source,docs.objects):
                    self.policies[active] = Policy("program",(program.origin,))
                    self.pool.factors.append(Factor((active,),{("ON",):score(s=1),("OFF",):ZERO},origin))
            self._program_check(active,program,observations[origin],slots)

    def _program_check(self,active,program,observation,slots):
        replayable = {"empty_collection_policy","null_policy","interval_boundary","zero_denominator_policy"}
        inputs = {pair:k for pair,k in slots.items() if pair[1] in replayable and len(self.pool.domains[k])>1}
        def check(h):
            if h[active]=="OFF":
                return Verification("PASS","P8")
            selected = {p:h[k] for p,k in inputs.items() if h[k]!="UNRESOLVED"}
            v = observation
            if selected and v.status=="OBSERVED":
                try:
                    v = replay(program,self.by_source,self.docs.objects,selected)
                except ValueError:
                    return Verification("UNKNOWN","P8")
            signature = tuple((k,h[k]) for k in inputs.values())
            self._observed_choices[program.origin.id,signature] = v
            return Verification(v.status,"P8",v.rows)
        self.pool.checks.append(Check(active,(active,*inputs.values()),(self.scope,"P8"),check))

    def _hierarchies(self):
        # A collection of individually valid PK references can still form a subtype cycle.
        links = {}
        for name in self.pool.topology:
            if "PK_INHERITANCE" in self.pool.domains[name]:
                key, = self.pool.topology[name]
                join = next(j for j in self.pool.choices[key].values.values() if j)
                links[name] = join.left,join.right
        def cycle(assignment):
            order = TopologicalSorter()
            for name,(left,right) in links.items():
                if assignment[name]=="PK_INHERITANCE":
                    order.add(left,right)
            try:
                order.prepare()
            except CycleError as exc:
                return "acyclic inheritance",exc.args[1]
        if links and cycle(dict.fromkeys(links,"PK_INHERITANCE")):
            self.pool.obligation(self.pool.relations[0],tuple(links),"hierarchy","G6",cycle)

    def _join_policy(self,key,include_null=True):
        for kind in ("multiplicity","deduplication","multi_match_reducer","null_policy"):
            if kind!="null_policy" or include_null:
                self._control(key,control(kind))

    def _add(self,key,kind,domain,evidence):
        if key in self.pool.domains:
            raise ValueError("duplicate local decision")
        self.pool.domains[key] = tuple(domain)
        self.pool.choices[key] = Choice(kind,"",dict(zip(domain,domain)),tuple(evidence))

    def _control(self,target,c,key=None):
        kind = c.policy.kind
        key = key or target+":"+kind
        self._add(key,kind,c.domain,c.policy.evidence)
        self.policies[key] = c.policy
        self.attached[target][kind] = key
        if "UNRESOLVED" in c.domain:
            self._prefer(key,"UNRESOLVED")
        return key

    def _prefer(self,key,value,weight=1):
        self.pool.factors.append(Factor((key,),{(v,):score(utility=weight if v==value else 0)
                                                for v in self.pool.domains[key]}))

    def _check(self,key,plan,fn):
        self.pool.checks.append(Check(key,(key,),(self.scope,plan),fn))

    def propose(self,task,patch,evidence):
        prefer = True
        if patch.slot:
            if patch.value not in self.pool.domains[patch.slot]:
                raise ValueError("proposal outside original finite domain")
            choice = self.pool.choices[patch.slot]
            if (enabled("mc") and choice.kind=="entity_layout" and patch.slot+":explanation" in self.pool.domains
                    and patch.value!="LOCAL"):
                # Do not turn an unconstrained model preference into shared identity.
                if not any(e.test=="ROLE_SPECIALIZATION" for e in choice.evidence) and (
                        patch.value!="PK_INHERITANCE" or not any(e.test=="DECLARED_SUBSET_ROLES" for e in choice.evidence)):
                    if not (task.distinction and task.distinction[1].test=="SUBSET_DESCRIPTION"
                            and task.distinction[1] in evidence):
                        return
            # _bridge offers COLLAPSE only for an unreferenced, key-covered
            # pair of endpoints with no payload. Neither a vote nor the bonus
            # for its label distinguishes a separate association occurrence.
            if (choice.kind=="association" and "COLLAPSE" in choice.values
                    and patch.value=="REIFY" and not choice.declared):
                prefer = False
            if task.distinction and patch.value==task.distinction[0]:
                # Only an independent, candidate-specific test performed by
                # the review planner earns a new evidence coordinate.
                witness = task.distinction[1]
                trace = self.pool.traces.get(patch.slot)
                if (witness in evidence and witness not in choice.evidence
                        and not (trace and witness.id in trace.new_evidence)):
                    prefer = True
                    if trace:
                        test = "T4" if witness.scope=="DOCUMENT" else witness.test
                        trace.attempt(test)
                        trace.passed.append(test)
                        trace.new_evidence.append(witness.id)
                        trace.stages.append("Discriminated")
                    values = dict(choice.values)
                    if choice.kind=="join_key":
                        j = values[patch.value]
                        values[patch.value] = replace(j,evidence=(witness,*j.evidence))
                        self.pool.contested.pop(patch.slot,None)
                    self.pool.choices[patch.slot] = replace(choice,values=values,
                                                          evidence=(*choice.evidence,witness))
                    self.pool.factors.append(Factor((patch.slot,),{
                        (v,):score(s=int(v==patch.value)) for v in values},witness.id))
            # A vote or a citation of an existing fact is a preference only.
            # In a tie it may order candidates below OFF, but neither that
            # preference nor the utility of attaching a label can open a link.
            if patch.slot in self.pool.contested and patch.value!="OFF":
                self._prefer(patch.slot,patch.value,Fraction(1,2))
                return
            if prefer:
                self._prefer(patch.slot,patch.value,2)
        if patch.metadata is None:
            return
        key = "annotation:"+task.key
        text = canonical_json(patch.metadata)
        self._add(key,"annotation",("OFF",text),evidence)
        self.annotations[task.target].append(key)
        if prefer:
            self._prefer(key,text)
        if patch.slot:
            self.pool.factors.append(tabulate(self.pool.domains,(key,patch.slot),
                       lambda label,v: ZERO if label=="OFF" or v==patch.value else None))
        # Reject an unsupported assertion with an ordinary certified counterexample.
        fields = patch.metadata.get("fields",{})
        if fields:
            rel = self.by_source[self.docs.objects[next(iter(fields))].owner]
            def observe(h):
                if h[key]=="OFF":
                    return None
                for fid,meta in fields.items():
                    f = self.docs.objects[fid]
                    if f.owner!=rel.context.root:
                        return "local field",f.name
                    if enabled("mb") and "value_labels" in meta:
                        facts = rel.attributes[f.name]
                        known = facts.items.get("value_labels",{})
                        documented = self.docs.dictionary.get(fid,({},))[0]
                        if ("value_labels" in facts.conflict or fid in self.docs.dictionary_conflicts
                                or any(k not in facts.domain or v not in (known.get(k),documented.get(k))
                                       for k,v in meta["value_labels"].items())):
                            return "unverified decoder",f.name
                    if "enum" in meta or "compare" in meta:
                        from .documents import check_constraint
                        if not check_constraint(rel,f,meta):
                            return "declared domain",f.name
            self.pool.obligation(rel,(key,),key,"P8",observe,anchors=tuple(fields))
        else:
            def check_label(h):
                if h[key]!="OFF" and not all(e.anchors for e in evidence):
                    return Verification("UNKNOWN","G1")
                return Verification("PASS","G1")
            self._check(key,"G1",check_label)

    def solve(self,mode):
        solver = WitnessCEGIS(self.pool.domains,self.pool.factors,self.pool.verifier())
        best = solver.solve()
        if best.status!=Status.OPTIMAL_VERIFIED:
            raise TimeoutError(f"unverified epoch: {best.status}")
        self.joint = apply_policies(solver,best,self.policies,mode)
        # Record the observation of the chosen replay, not a probe under a
        # different alternative encountered while proving the backbone.
        selected = self.joint.solution.assignment
        for (origin,settings),obs in self._observed_choices.items():
            if all(selected[k]==v for k,v in settings):
                self.observations[origin] = obs
        return self.joint.solution

    def decision(self,key):
        return decision(key,self.pool.domains[key],self.policies[key],self.joint)

    def decorate(self,p,bindings):
        items = list(bindings)
        if bindings:
            target = bindings[0][1]
            if self._labels is None:
                self._labels = {p.slots[n]:keys for n,keys in self.annotations.items()}
            items.extend((f"annotation{i}",p.slots[k]) for i,k in enumerate(self._labels.get(target,()))
                         if p.chosen[k]!="OFF")
        return items

    def bindings(self,p,target):
        return tuple((role,p.slots[k]) for role,k in self.attached.get(target,{}).items())

    def _finding(self,p,event):
        f = event.field
        rel = self.by_source[f.owner]
        col = p.col(rel,f.name)
        roles, sources = [("field",col)],[f.owner]
        kind, q = "domain_review",rel.view.q
        evidence = (event.evidence,*event.docs)
        for ev in evidence:
            p.add(ev)
        p.checks.append((event.evidence.id,"OBSERVED",self.scope))
        slots = self.bindings(p,event.key)
        if event.key.startswith("scalar:"):
            kind = "scalar_rule"
            # The permission belongs only to the rule operand. A NULL fact
            # must not make a non-NULL rule match.
            unrestricted = p.expr("IS_NULL",(col,),"BOOL")
            roles.append(("unrestricted",unrestricted))
            encoded = any(f in plan.fields and f.name in plan.body["intervals"] for plan in self.docs.plans)
            if event.peer and not encoded:
                peer = self.by_source[event.peer.owner]
                value = p.col(peer,event.peer.name)
                for field,expr in ((f,col),(event.peer,value)):
                    dtype = self.docs.logical[field.id][0]
                    if dtype!=field.dtype:
                        cast = p.expr("CAST",(expr,p.atom(rel,dtype,"TYPE")),dtype)
                        if field==f:
                            col = cast
                        else:
                            value = cast
                pred = p.expr("OR",(unrestricted,p.expr("EQ",(value,col),"BOOL")),"BOOL")
                sources.insert(0,event.peer.owner)
                roles.extend((("value",value),("predicate",pred)))
                q = p.expr("JOIN",(p.atom(rel,"INNER"),peer.view.q,q,pred))
        if event.key.startswith("membership:"):
            kind = "collection_rule"
            policies = tuple((k,s) for k,s in slots if k in ("empty_collection_policy","null_policy"))
            slots = tuple((k,s) for k,s in slots if (k,s) not in policies)
            if event.peer:
                src = self.by_source[event.peer.owner]
                value = p.col(src,event.peer.name)
                sources.insert(0,event.peer.owner)
            else:
                match = re.search(r"<(?:[^:>]+:\s*)?([^>]+)>",f.dtype)
                dtype = match[1] if match else "UNKNOWN"
                value = p.expr("PARAM",(p.atom(rel,f.name,dtype,"PARAM",f.id),),dtype)
            pred = p.expr("MEMBER_OF",(value,col),"BOOL",slots=policies)
            roles.extend((("value",value),("predicate",pred)))
            if event.peer:
                q = p.expr("JOIN",(p.atom(rel,"INNER"),src.view.q,q,pred),slots=slots)
                slots = ()
            else:
                q = p.expr("FILTER",(q,pred))
        root = p.view(rel,kind,q,roles=roles,sources=tuple(sources),bindings=slots,evidence=evidence,
                      grain=tuple(dict.fromkeys(k for s in sources for k in self.by_source[s].view.g)))
        if kind=="scalar_rule" and encoded:
            p.checks.append((root,"UNOBSERVABLE",self.scope))
            p.explanations.append((root,"NULL rule known, interval transformation requires replay"))

    def _blueprint(self,p,plan):
        """Freeze the actual selected policies and their evidence with the plan.
        A non-primitive dependency is a visible replay obligation, never a PASS.
        """
        fields = {f.id for f in plan.filters}
        policies = defaultdict(list)
        def choice(sid):
            slot = p.ids[sid]
            return dict(selected=slot.selected if slot.exposure not in ("BLOCKED","CANDIDATE") else "UNRESOLVED",
                        assumption_tag=slot.assumption_tag,exposure=slot.exposure.value,param=slot.param.value)
        dependencies = []
        for event in self.docs.findings:
            if event.field.id not in fields:
                continue
            for role,sid in self.bindings(p,event.key):
                if role in ("null_policy","empty_collection_policy"):
                    dependencies.append(sid)
                    policies[role].append(dict(field=event.field.name,**choice(sid)))
        controls = dict(self.bindings(p,plan.key))
        bag = {role:choice(sid) for role,sid in controls.items() if role!="zero_denominator_policy"}
        if "zero_denominator_policy" in controls:
            policies["zero_denominator_policy"].append(choice(controls["zero_denominator_policy"]))
        body = dict(plan.body,active_policies=dict(policies),multi_match_policy=bag,executable=False)
        evidence = tuple(ev for c,ev in plan.citations)
        anchors = [p.add(ev) for ev in evidence]+[f.id for f in plan.fields]
        atom = p.add(make(Atom,kind="DEPENDENCY_PLAN",dtype="PLAN",value_json=canonical_json(body),
                          anchors=tuple(dict.fromkeys(anchors))))
        p.edges.update((atom,sid) for sid in (*dependencies,*controls.values()))
        sources = tuple(dict.fromkeys([plan.owner.context.root,*(f.owner for f in plan.fields)]))
        root = p.view(plan.owner,"computation_steps",plan.owner.view.q,roles=[("plan",atom)],
                      sources=sources,evidence=evidence,grain=())
        p.checks.append((root,"UNOBSERVABLE",self.scope))
        p.explanations.append((root,"documented steps require external transformation and grain replay"))

    def extend(self,p):
        for event in self.docs.findings:
            self._finding(p,event)
        for plan in self.docs.plans:
            self._blueprint(p,plan)
        for origin,program in self.programs.items():
            active = "program:"+origin
            if p.chosen[active]=="OFF":
                continue
            def bind_slot(expr,role,ids):
                name = self.controls[origin][expr,role]
                sid = p.slots[name]
                slot = p.ids[sid]
                if role in ("ratio_denominator","multi_match_reducer"):
                    domain = tuple(ids.get(k,k) for k in slot.domain)
                    if domain!=slot.domain:
                        value = ids.get(slot.selected,slot.selected)
                        rebound = make(DecisionSlot,kind=role,domain=domain,
                                       selected=value,backbone=slot.backbone,state=slot.state,param=slot.param,
                                       exposure=slot.exposure,evidence=slot.evidence,assumption_tag=slot.assumption_tag,
                                       proof=digest((slot.proof,domain,value)))
                        del p.ids[sid]
                        sid = p.slots[name] = p.add(rebound)
                return sid
            extra = [("program",p.slots[active])]
            if origin in self.declarations:
                extra.append(("definition",p.slots[self.declarations[origin]]))
            view,edges = program.emit(p.add,bind_slot,extra=extra)
            if self.observations[origin].rowwise_verified:
                p.checks.append((view.id,"PASS",self.scope))
            p.edges.update(edges)
            p.edges.add((view.id,origin))
