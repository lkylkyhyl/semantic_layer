"""WG-SPEC-1.0 §14. Defaults are joint execution choices below the evidence optimum."""
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import re

from ..canonical import canonical_json, digest
from ..ir import (Backbone, DecisionSlot, Evidence, EvidenceState as State, ExposurePolicy as X,
                  ObservationScope, ParamPolicy as P, make)
from ..solver.cegis import Status, WitnessCEGIS
from ..verify.dispatch import AdaptiveWitnessVerify

# (condition, assignments in application order). Earlier, more specific rows have priority.
RULES = (
    ("RULE_TABLE_VACUOUS_EMPTY_WILDCARD_V2",
     "positive conjunctive rule filter, vacuous empty rows and same-section unrestricted NULL, no veto",
     (("empty_collection_policy","WILDCARD"),)),
    ("OPTIONAL_FILTER_EMPTY_ANY_V1","independent optional and unrestricted default declarations",
     (("empty_collection_policy","WILDCARD"),)),
    ("EMPTY_SET_V1","ordinary membership",(("empty_collection_policy","EMPTY_SET"),)),
    ("INTERVAL_CO_V1","ordered continuous shared boundaries",(("interval_boundary","CO"),)),
    ("PRESERVE_MATCH_BAG_V1","retain all matches",
     (("multiplicity","ALL_MATCHES"),("deduplication","NONE"),("multi_match_reducer","KEEP_BAG"))),
    ("ADDITIVE_SUM_ALL_V1","declared additive total and compatible units",(("multi_match_reducer","SUM"),)),
    ("REDUCER_REQUIRED_V1","scalar without additive proof",(("multi_match_reducer","REQUIRED"),)),
    ("DIV_ZERO_NULL_V1","zero denominator with undefined flag",(("zero_denominator_policy","NULL"),)),
    ("SQL_NULL_V1","relational comparison",(("null_policy","SQL3VL"),)),
    ("NO_IMPLICIT_ROUND_V1","exact intermediates",(("rounding","EXACT"),)),
)
POLICY_VERSION = "automatic-v2"
REGISTRY = dict(policy_version=POLICY_VERSION, registration_time="2026-12-16T13:27:00Z",
                applicability_conditions={k:c for k,c,_ in RULES},
                alternative_order={k:values for k,_,values in RULES})
CANONICAL_POLICY_JSON = canonical_json(REGISTRY)
POLICY_SHA256 = sha256(CANONICAL_POLICY_JSON.encode()).hexdigest()


@dataclass(frozen=True,slots=True)
class Policy:
    kind: str
    evidence: tuple = ()
    continuous: bool = False
    additive: bool = False
    same_unit: bool = False
    scalar: bool = False
    sum_node: str | None = None
    vacuous_rows: int = 0
    empty_veto: bool = False


def normative(evidence):
    for ev in evidence:
        if (isinstance(ev, Evidence) and ev.anchors and ev.state == State.DECLARED
                and ev.scope == ObservationScope.DOCUMENT):
            try:
                item = json.loads(ev.claim)
            except ValueError:
                item = {}
            if isinstance(item, dict) and item.get("classification") != "EXAMPLE":
                yield item.get("text", ev.claim).casefold()


def optional_unrestricted(evidence):
    text = tuple(normative(evidence))
    return (any(re.search(r"\boptional\b|\bnot required\b", t) and
                not re.search(r"\bnot optional\b",t) for t in text)
            and any(re.search(r"\b(default|omitted|absent|unspecified|no restriction supplied)\b", t)
                    and re.search(r"\b(unrestricted|no restrictions?|match(?:es)? (?:all|any)|allow all)\b", t)
                    and not re.search(r"\bnot (?:unrestricted|match|allow)",t) for t in text))


def wildcard(evidence,kind):
    item = r"\bnull\b" if kind=="null_policy" else r"\bempty\b|\[\]"
    for text in normative(evidence):
        for t in re.split(r"[.;\n]|\b(?:but|whereas|while)\b",text):
            if not re.search(item,t) or re.search(r"\b(?:not|never|unless|except|nothing|none|deny)\b",t):
                continue
            if re.search(r"\b(?:all (?:possible )?values|unrestricted|no restrictions?|"
                         r"(?:match(?:es)?|appl(?:y|ies) to|allow(?:s)?) (?:any|all|everything)|wildcard)\b",t):
                return True
    return False


def rule_veto(text, filters=()):
    """Veto an inferred relaxation, not ordinary alternatives in descriptions."""
    lower = text.casefold().replace("_"," ")
    if re.search(r"\b(?:disabled?|inactive|archived?|reserved|deactivated|suspended|deny|denies|"
                 r"denied|forbidden|blacklist|blocklist|exclusions?|negated|disjunctive|"
                 r"mutually exclusive|exclusive|priority|precedence|first match|exactly one|"
                 r"at most one|only one|never match\w*|not (?:be )?(?:in|allowed|match\w*|applicable|"
                 r"contain\w*|a member|include\w*|equal|one of)|except when|exclud\w*|"
                 r"intentionally (?:unmatched|unmatchable)|no match (?:is )?(?:intended|required)|"
                 r"deny all|reject all|allow none)\b",lower):
        return "negative, inactive or exclusive rule"
    if re.search(r"(?:\bempty\b|\[\])[^\n.;]*(?:no (?:values?|matches?|one)|match\w* (?:nothing|none)|"
                 r"reject\w*|block\w*|exclude\w*|not\b|zero|no access|no items|invalid|no effect|never|false|"
                 r"nothing|nobody|no input|no element|matches? no\b)",lower):
        return "explicit empty restriction"
    if re.search(r"\bOR\b|\|\|",text) or re.search(r"\b(?:disjunction|(?:either|any (?:one )?of) (?:the |these )?"
                 r"(?:filters?|conditions?|criteria)|at least one (?:filter|condition)|"
                 r"either [^.;\n]* (?:applies|matches|suffices|holds))\b",lower):
        return "disjunctive applicability"
    if re.search(r"\b(?:conditions?|criteria|filters?|rules?)\b[^\n.;]*\b(?:joined|combined|connected|"
                 r"linked|separated|use[ds]?|using|with)\s+(?:by\s+|with\s+)?or\b",lower):
        return "disjunctive applicability"
    names = [re.escape(s) for s in filters if s]
    if names:
        field = r"\b(?:"+"|".join(names)+r")\b"
        if re.search(field+r"[^.;\n]*\bor\b[^.;\n]*"+field,lower):
            return "disjunctive filters"
    return None


def preferred(policy):
    kind = policy.kind
    if kind=="empty_collection_policy":
        if policy.empty_veto:
            return "EMPTY_SET","EMPTY_SET_V1"
        if policy.vacuous_rows>0 and wildcard(policy.evidence,"null_policy"):
            return "WILDCARD","RULE_TABLE_VACUOUS_EMPTY_WILDCARD_V2"
    if kind == "interval_boundary" and not policy.continuous:
        return None
    if kind == "multi_match_reducer":
        if policy.additive and policy.same_unit and policy.sum_node:
            return policy.sum_node, "ADDITIVE_SUM_ALL_V1"
        if policy.scalar:
            return None, "REDUCER_REQUIRED_V1"
    for tag, _, values in RULES:
        if tag=="RULE_TABLE_VACUOUS_EMPTY_WILDCARD_V2":
            continue
        for role, value in values:
            if kind == role:
                if tag == "OPTIONAL_FILTER_EMPTY_ANY_V1" and not optional_unrestricted(policy.evidence):
                    continue
                return value, tag
    return None


@dataclass(frozen=True,slots=True)
class JointDecision:
    solution: object
    tags: dict
    compatible: bool
    pins: tuple


def apply_policies(solver, solution, policies, mode="strict"):
    """Condition on all applicable defaults at once. Never use a pinned Backbone proof."""
    if solution.status != Status.OPTIMAL_VERIFIED:
        raise ValueError("policies require an optimal verified solution")
    if mode in ("strict","wg_27b_strict"):
        return JointDecision(solution,{},True,())
    if mode not in ("auto","wg_27b_auto"):
        raise ValueError("unknown policy version")
    tags, pins = {}, []
    for key, policy in sorted(policies.items()):
        if solution.proofs[key].state != Backbone.UNDERDETERMINED:
            continue
        choice = preferred(policy)
        if not choice:
            continue
        value, tag = choice
        if value is None:
            tags[key] = tag
        elif value in solver.domains[key]:
            tags[key] = tag
            pins.append((key,value))
    if not pins:
        return JointDecision(solution,tags,True,())
    separate = solver.separate
    if isinstance(separate, AdaptiveWitnessVerify):
        # A fresh verifier forces all affected hard obligations to replay.
        separate = AdaptiveWitnessVerify(separate.checks.values(), batches=separate.batches)
    retry = WitnessCEGIS(solver.domains,solver.factors,separate)
    answer = retry.solve(pins=tuple(pins), compute_backbone=False)
    if answer.status != Status.OPTIMAL_VERIFIED or answer.score[:4] != solution.score[:4]:
        return JointDecision(solution,{},False,tuple(pins))
    proofs = dict(solution.proofs)
    for key, proof in proofs.items():
        if answer.assignment[key] != solution.assignment[key]:
            if proof.state != Backbone.UNDERDETERMINED:
                return JointDecision(solution,{},False,tuple(pins))
            proofs[key] = replace(proof,alternative=solution.assignment)
    # Conditional search cuts must not become unconditional evidence.
    final = replace(solution,assignment=answer.assignment,score=answer.score,proofs=proofs)
    return JointDecision(final,tags,True,tuple(pins))


def decision(key, domain, policy, joint):
    solution = joint.solution
    proof, tag = solution.proofs[key], joint.tags.get(key)
    value = solution.assignment[key]
    required = tag == "REDUCER_REQUIRED_V1"
    determined = proof.state == Backbone.DETERMINED and value != "UNRESOLVED"
    declared = determined and any(e.state == State.DECLARED for e in policy.evidence)
    state = (State.DECLARED if declared else State.SUPPORTED if determined else
             State.UNDERDETERMINED if proof.state == Backbone.UNDERDETERMINED else State.UNOBSERVABLE)
    if state == State.UNOBSERVABLE and proof.state != Backbone.UNKNOWN:
        state = State.SUPPORTED
    exposure = X.DIRECT if declared else X.CONDITIONAL if determined or tag and not required else X.CANDIDATE
    param = P.FIXED if determined else P.OVERRIDABLE if tag and not required else P.REQUIRED
    certificate = digest((key,solution.score[:4],proof.state,
                          proof.alternative and proof.alternative[key],proof.reason))
    return make(DecisionSlot,kind=policy.kind,domain=tuple(domain),selected=value,backbone=proof.state,
                state=state,param=param,exposure=exposure,evidence=tuple(e.id for e in policy.evidence),
                proof=certificate,assumption_tag=tag)
