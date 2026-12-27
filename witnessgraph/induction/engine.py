"""Three synthesis epochs. A response only proposes an option or a new typed program."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from time import perf_counter

from ..candidates.contracts import synthesize
from ..evidence.scopes import evidence_key
from ..ir import Backbone, Evidence
from ..runtime.gates import Gates
from .attributes import selections
from .client import COUNTERS, INVALID_PROPOSAL, QwenClient, REJECTIONS
from .documents import Documents
from .enrichment import Enrichment
from .policies import POLICY_SHA256
from .reconcile import definition_conflicts, lower_doc
from .replay import compare_definitions, replay
from .review import finish_review, review_telemetry
from .router import apply_program_decision, load_config, plan, summary
from .schemas import bind, error_location
from .tasks import presentation, structural


@dataclass(frozen=True,slots=True)
class Epoch:
    index: int
    graph: object
    telemetry: dict


def _usage(client):
    value = getattr(client,"usage",{})
    return dict(value() if callable(value) else value)


def _evidence(graph):
    return {evidence_key(o) for o in graph.objects if isinstance(o,Evidence)}


def _base(index):
    return dict(epoch=index,new_candidates=0,effective_evidence_delta=0,resolved_slots=0,new_conflicts=0,
                invalid_proposals=0,auto_reject_rate=0.0,proposals=0,abstains=0,errors=[],tasks={},
                llm_usage=dict.fromkeys(COUNTERS,0)|dict(endpoint_used=None),**dict.fromkeys(REJECTIONS,0))


def _proposals(tasks,client,workers,telemetry,*,docs=None,actions=None):
    start = _usage(client)
    call = getattr(client,"propose",client)
    can_validate = bool(getattr(client,"supports_validator",False))
    telemetry["tasks"] = dict(Counter(t.registry.task for t in tasks))
    def run(task):
        try:
            req = task.registry.request()
            kwargs = {} if actions is None else {"action": actions[task.key]}
            if can_validate and docs is not None and getattr(task,"document",None):
                def _check(res,_t=task):
                    prog = lower_doc(_t.registry,res,name=_t.document.concept,logical=_t.logical)
                    docs.reconcile(prog)
                response = call(req,validator=_check,**kwargs)
            else:
                response = call(req,**kwargs)
            if response == INVALID_PROPOSAL:
                return None,(getattr(client,"rejection",None) or "schema_invalid",INVALID_PROPOSAL)
            # Re-bind even a mock or an already validated transport against the original table.
            bind(task.registry.request(),response)
            return response,None
        except Exception as exc:
            category = "transport_errors" if isinstance(exc,OSError) else "schema_invalid"
            return None,(category,error_location(exc) or type(exc).__name__)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for t,(response,error) in zip(tasks,executor.map(run,tasks),strict=True):
            if error is not None:
                category,reason = error
                telemetry[category] += 1
                telemetry["errors"].append([t.key,reason])
            elif "abstain" in response:
                telemetry["abstains"] += 1
            else:
                yield t,response
    usage = _usage(client)
    delta = {k:usage.get(k,0)-start.get(k,0) for k in COUNTERS}
    if "calls" not in usage:
        delta.update(calls=len(tasks))
    telemetry["llm_usage"] = dict(delta,endpoint_used=usage.get("endpoint_used") if delta["calls"] else None)
    telemetry["proposals"] = len(tasks)-telemetry["abstains"]


def _selection(task,res):
    reg = task.registry
    option = reg.options[res["pick"]]
    citations = tuple(reg.evidence[k] for k in res["cite"])
    if task.distinction and option.patch.value==task.distinction[0] and task.distinction[1] not in citations:
        raise ValueError("review omitted distinguishing evidence")
    if not citations or (all(e.state=="CONTRADICTED" for e in citations) and task.registry.task!="L2ConflictArbitration"):
        raise ValueError("no supporting evidence")
    if option.patch.metadata:
        # Never drop the original supporting declarations when only a header was cited.
        citations = tuple(dict.fromkeys((*citations,*(e for e in reg.evidence.values()
                                                       if e.state=="DECLARED"))))
    return task,option.patch,citations


def _finish(info,start):
    # The terminal outcome of each proposal is counted once. The transport
    # counters are a subset, not additional rejected proposals.
    info["invalid_proposals"] = sum(info[k] for k in REJECTIONS)
    info["llm_usage"].update({k:info[k] for k in (*REJECTIONS,"abstains","invalid_proposals")})
    info["auto_reject_rate"] = info["invalid_proposals"]/max(1,info["proposals"])
    info["elapsed_s"] = perf_counter()-start


def induce(direct,full,mode,client,workers):
    client = QwenClient(workers=workers) if client is None else client
    workers = max(1,min(workers,getattr(client,"workers",workers)))
    epoch0 = _base(0)
    epoch0["elapsed_s"] = sum(full.timings.values())
    epoch0["review_trace"] = review_telemetry(full.pool)
    epoch0["shadow"] = full.shadow_telemetry
    Gates(full.graph,full.registry).native()
    epochs = [Epoch(0,full.graph,epoch0)]
    objects = {o.id:o for o in full.graph.objects}
    relations = {rel.context.root:rel for rel in full.pool.relations}
    previous, pool, solutions = full.graph,full.pool,full.solver
    picked, programs, observations = {},{},{}
    conflicts, sensitivities = {},{}
    fallback = False
    cfg = load_config()
    for level in (1,2):
        start = perf_counter()
        info = _base(level)
        labels = []
        if level==1:
            docs = Documents(full,objects)
            tasks = [*presentation(pool,objects,docs.dictionary,docs.units),*structural(pool,solutions,objects),
                     *docs.tasks()]
            # Empty attribute batches have no proposals to arbitrate. Derive
            # their display labels from the approved entity naming choice.
            labels = [t for t in tasks if t.attributes=={}]
            tasks = [t for t in tasks if t.attributes!={}]
            info["document_clauses"] = len(docs.clauses)
            info["drift"] = dict(Counter(f.report["status"] for f in docs.findings))
        else:
            tasks = [] if fallback else [
                *structural(full.pool,solutions,objects,high_only=True,docs=docs),
                *docs.review(programs,conflicts,observations)]
            info["policy_sha256"] = POLICY_SHA256
            info["structural_reviews"] = sum(t.distinction is not None for t in tasks)
        info["attribute_items"] = dict(candidates=sum(len(c.facts)+bool(c.codes)+bool(c.unit_symbol) for t in tasks
            for c in (t.attributes or {}).values()),proposed=0,accepted=0,rejected=0)
        current = {}
        model_tasks, actions = tasks, None
        if cfg is not None:
            decisions = plan(tasks, pool if level == 1 else full.pool, solutions, epoch=level,
                             programs=programs, observations=observations, cfg=cfg)
            info["m2_router"] = summary(cfg, decisions)
            model_tasks, actions = [], {}
            for task, dec in zip(tasks, decisions, strict=True):
                if dec.action == "Program":
                    current[task.key] = apply_program_decision(task, dec)
                elif dec.action in ("D2", "27B"):
                    model_tasks.append(task)
                    actions[task.key] = dec.action
        for task,response in _proposals(model_tasks,client,workers,info,docs=docs,actions=actions):
            category = "lowering_errors"
            try:
                if task.document:
                    program = lower_doc(task.registry,response,name=task.document.concept,logical=task.logical)
                    category = "verification_rejected"
                    program = docs.reconcile(program)
                    origin = program.origin.id
                    observations[origin] = replay(program,relations,objects)
                    programs[origin] = program
                elif task.attributes is not None:
                    category = "verification_rejected"
                    for item,patch,ev in selections(task,response,info):
                        current[item.key] = item,patch,ev
                else:
                    category = "verification_rejected"
                    current[task.key] = _selection(task,response)
            except (ValueError,KeyError,TypeError,IndexError,ArithmeticError,AttributeError) as exc:
                info[category] += 1
                info["errors"].append([task.key,str(exc)[:200]])
        if level==1:
            named = {t.target for t,p,_ in current.values() if t.key.startswith("entity:") and p.metadata}
            for t in labels:
                if t.target in named:
                    current[t.key] = t,t.registry.options["o0"].patch,(t.registry.evidence["e0"],)
            info["label_only_batches"] = len(labels)
            conflicts = definition_conflicts((p.name,p.signature,k,p.view.sources) for k,p in programs.items())
            sensitivities = compare_definitions(programs,observations,conflicts)
            boundaries = [stat for obs in observations.values() for stat in obs.boundaries]
            high = sum(stat["Sens_match"]>=.01 for stat in boundaries)
            if high:
                info["drift"]["HIGH_IMPACT_AMBIGUITY"] = info["drift"].get("HIGH_IMPACT_AMBIGUITY",0)+high
            info.update(accepted_documents=len(programs),replays=dict(Counter(v.status for v in observations.values())),
                        new_conflicts=len(conflicts)+sum(f.high for f in docs.findings)+high,
                        sensitivity=[dict(name=k[0],**v) for k,v in sensitivities.items()]+boundaries)
            fallback = bool(tasks and not current and not programs and info["errors"])
        if not fallback:
            picked.update(current)
            layer = Enrichment(full.pool,docs,programs,observations,conflicts,sensitivities)
            for key,(task,patch,ev) in picked.items():
                layer.propose(task,patch,ev)
            try:
                solved = layer.solve(mode if level==2 else "strict")
                graph = synthesize(direct,layer.pool,solved,layer)
                Gates(graph,full.registry).native()
            except (TimeoutError, ValueError) as exc:
                info["fallback"] = str(exc)
                info["errors"].append(["epoch verification",str(exc)[:200]])
                fallback = True
            else:
                for key,(task,patch,ev) in current.items():
                    field_item = bool(patch.item)
                    if ((patch.slot and solved.assignment[patch.slot]!=patch.value)
                            or (patch.metadata and solved.assignment["annotation:"+task.key]=="OFF")):
                        if field_item:
                            info["attribute_items"]["rejected"] += 1
                        else:
                            info["verification_rejected"] += 1
                        info["errors"].append([key,"rejected by joint verification"])
                    elif patch.slot or patch.metadata:
                        info["new_candidates"] += 1
                        if field_item:
                            info["attribute_items"]["accepted"] += 1
                info["new_candidates"] += len(programs) if level==1 else 0
                info["effective_evidence_delta"] = len(_evidence(graph)-_evidence(previous))
                if level==2:
                    info["review_changes"] = sum(t.distinction is not None and
                        solutions.assignment[p.slot]!=solved.assignment[p.slot] for t,p,_ in current.values())
                backbone = solved.backbone
                info["resolved_slots"] = sum(v==Backbone.UNDERDETERMINED and backbone[k]==Backbone.DETERMINED
                                             for k,v in solutions.backbone.items())
                info["policy_compatible"] = layer.joint.compatible
                info["assumptions"] = dict(Counter(layer.joint.tags.values()))
                info["new_conflicts"] += len(set(solved.cuts)-set(solutions.cuts))
                previous,pool,solutions = graph,layer.pool,solved
        else:
            info["fallback"] = "no valid model proposals"
        if level==2:
            finish_review(pool,solutions)
            info["review_trace"] = review_telemetry(pool)
        _finish(info,start)
        epochs.append(Epoch(level,previous,info))
    usage = {k:sum(e.telemetry["llm_usage"][k] for e in epochs) for k in COUNTERS}
    usage["endpoint_used"] = next((e.telemetry["llm_usage"]["endpoint_used"] for e in reversed(epochs)
                                   if e.telemetry["llm_usage"]["endpoint_used"]),None)
    timings = full.timings | {f"epoch{e.index}":e.telemetry["elapsed_s"] for e in epochs[1:]}
    return replace(full,graph=previous,solver=solutions,pool=pool,mode=mode,epochs=tuple(epochs),
                   timings=timings,llm_usage=usage)
