"""Deterministic, epoch-local value/cost routing for semantic induction."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
import json
import math
import os
import random

from ..ir import Backbone, SourceRef
from .schemas import ITEM_PROTOCOL


def _profile():
    """Smoothed development estimates. No source identifiers are needed."""
    def row(p, t, c, *, program=False, d2=(0., .45, .25)):
        return {
            "Program": dict(feasible=program, p=0., t=.01, c=0.),
            "D2": dict(feasible=d2[0] > 0, p=d2[0], t=d2[1], c=d2[2]),
            "27B": dict(feasible=True, p=p, t=t, c=c),
            "Stop": dict(feasible=True, p=0., t=0., c=0.),
        }
    return dict(meta=dict(source="dev_only_smoothed_v13_v14"),
                default_lambda=.08, default_mu=.05, tasks={
        "DocClauseToAST": row(.88, 3.5, 1.8),
        "AttrSemanticsExtraction": row(.82, 1.6, 1.1, d2=(.72, .55, .3)),
        "EntityBundleLabeling_entity": row(.85, 1.1, .65),
        "EntityBundleLabeling_structure": row(.52, 1.25, .75, program=True),
        "ConditionalRoleJudgment": row(.62, 1.2, .7, program=True, d2=(.58, .45, .25)),
        "RelationTopologyChoice": row(.38, 1.35, .85, program=True),
        "L2ConflictArbitration": row(.25, 1.8, 1., d2=(0., .5, .3)),
    })


@dataclass(frozen=True, slots=True)
class RouterConfig:
    profile: dict = field(default_factory=_profile)
    lam: float = .08
    mu: float = .05
    budget_ratio: float | None = None
    policy: str = "m2"
    seed: int = 42
    mixed: bool = False
    prune_contested: bool = False
    program_entity: bool = False
    protect_structure: bool = False

    def __post_init__(self):
        if self.policy not in ("m2", "skip_det", "random", "u_only"):
            raise ValueError("invalid WG_M2_POLICY")
        if self.budget_ratio is not None and not 0 <= self.budget_ratio <= 1:
            raise ValueError("WG_M2_BUDGET_RATIO must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class Decision:
    key: str
    task_class: str
    I: float
    U: float
    scores: dict
    action: str
    reason: str
    option_id: str | None = None


def load_config() -> RouterConfig | None:
    env = os.environ
    if env.get("WG_M2") != "1":
        return None
    if path := env.get("WG_M2_PROFILE"):
        with open(path, encoding="utf-8") as src:
            profile = json.load(src)
    else:
        profile = _profile()

    def enabled(name):
        override = env.get("WG_M2_" + name.upper())
        return override == "1" if override is not None else profile.get(name) is True

    ratio = env.get("WG_M2_BUDGET_RATIO")
    return RouterConfig(
        profile=profile,
        lam=float(env.get("WG_M2_LAMBDA", profile["default_lambda"])),
        mu=float(env.get("WG_M2_MU", profile["default_mu"])),
        budget_ratio=None if ratio is None else float(ratio),
        policy=env.get("WG_M2_POLICY", "m2"),
        seed=int(env.get("WG_M2_SEED", 42)),
        mixed=env.get("WG_M2_MIXED") == "1",
        prune_contested=enabled("prune_contested"),
        program_entity=enabled("program_entity"),
        protect_structure=enabled("protect_structure"),
    )


def _task_class(task, epoch):
    if task.document:
        return "DocClauseToAST"
    if task.attributes is not None:
        return "AttrSemanticsExtraction"
    if task.key.startswith("entity:"):
        return "EntityBundleLabeling_entity"
    if task.key.startswith("publication:"):
        return "ConditionalRoleJudgment"
    if epoch == 2 or task.registry.task == "L2ConflictArbitration":
        return "L2ConflictArbitration"
    if task.registry.task == "EntityBundleLabeling":
        return "EntityBundleLabeling_structure"
    return task.registry.task


def _degrees(pool, solution):
    degree = Counter()
    for key in pool.links:
        link = pool.choices[key].values.get(solution.assignment.get(key))
        if link:
            degree.update({link.left, link.right})
    return degree


def _sensitivity(task, observations):
    # Review keys are digests. The registry retains the original document evidence.
    return max((stat.get("Sens_match", 0.) for ev in task.registry.evidence.values()
                if (obs := observations.get(ev.id)) is not None
                for stat in obs.boundaries), default=0.)


def _voi(trace, diagnostic):
    def fields(name, default=None):
        return trace.get(name, default) if isinstance(trace, dict) else getattr(trace, name, default)
    comparisons = fields("comparisons", ())
    values = [row.get("voi") for row in comparisons if isinstance(row, dict)]
    for item in (fields("t4_voi"), diagnostic):
        if isinstance(item, dict):
            item = item.get("voi")
        elif isinstance(item, (list, tuple)) and len(item) >= 3:
            item = item[2]
        values.append(item)
    return max((float(v) for v in values if isinstance(v, (int, float)) and 0 < v <= 1),
               default=1.)


_NEUTRAL = {"join_key": "OFF", "association": "UNRESOLVED",
            "entity_bundle": "SINGLE", "guard": "TRUE"}


def _citations(task):
    return [k for k, ev in task.registry.evidence.items()
            if ev.state != "CONTRADICTED" and ev.anchors]


def _entity_option(reg):
    # presentation() binds the source header first, then orders names by preference.
    header = reg.evidence.get("e0")
    if (not header or header.test != "HEADER" or not header.anchors
            or header.state not in ("DECLARED", "VERIFIED_INSTANCE", "SUPPORTED")):
        return None
    for oid, opt in reg.options.items():
        patch = opt.patch
        if (opt.kind != "SINGLE" or patch.slot or patch.item or not opt.refs
                or not isinstance(reg.symbols.get(opt.refs[0]), SourceRef)):
            continue
        match patch.metadata:
            case {"label": str(name), "description": str(desc)} if name.strip() and desc.strip():
                return oid


_STRUCTURAL_TASKS = {"RelationTopologyChoice", "EntityBundleLabeling_structure",
                     "ConditionalRoleJudgment", "DocClauseToAST"}
_FIELD_FACTS = {"enum", "compare", "unit", "na_values", "value_labels"}


def _protected(task, cls):
    if cls == "AttrSemanticsExtraction":
        return any(item.codes or item.unit_symbol or not _FIELD_FACTS.isdisjoint(item.facts)
                   for item in task.attributes.values())
    return cls in _STRUCTURAL_TASKS


def _determined(task, cls, impact, choice, value):
    stop = Decision(task.key, cls, impact, 0., {"Stop": 0.}, "Stop", "determined_no_meta")
    if not choice or choice.kind not in _NEUTRAL or value in (None, _NEUTRAL[choice.kind]):
        return stop
    if _citations(task):
        for oid, opt in task.registry.options.items():
            patch = opt.patch
            if patch.slot == task.target and patch.value == value and patch.metadata is not None:
                return replace(stop, action="Program", option_id=oid, reason="determined_program")
    return replace(stop, reason="determined_no_safe_option")


def apply_program_decision(task, decision):
    from .engine import _selection
    if decision.action != "Program" or decision.key != task.key:
        raise ValueError("expected matching Program decision")
    return _selection(task, {"pick": decision.option_id, "cite": _citations(task)})


def _can_d2(task, cls):
    if cls == "ConditionalRoleJudgment":
        return True
    return (cls == "AttrSemanticsExtraction"
            and all(not (item.codes or item.unit_symbol) for item in task.attributes.values())
            and task.registry.request().get("protocol") == ITEM_PROTOCOL)


def _cost(model, cfg):
    return cfg.lam * model["t"] + cfg.mu * model["c"]


def _rank(decision, cfg):
    model = cfg.profile["tasks"][decision.task_class][decision.action]
    gain = decision.I * decision.U * model["p"]
    return -gain / max(1e-6, _cost(model, cfg)), decision.key


def plan(tasks, pool, solution, *, epoch, programs=None, observations=None, cfg=None) -> list[Decision]:
    cfg = cfg if cfg is not None else load_config()
    if cfg is None:
        raise ValueError("M2 routing requires a configuration")
    degree = _degrees(pool, solution)
    backbone = solution.backbone
    diagnostics = {r.id: getattr(r, "diagnostics", {}).get("t4_voi", {})
                   for r in getattr(pool, "relations", ())}
    budgeted = cfg.budget_ratio is not None and cfg.policy != "skip_det"
    decisions, eligible = [], []
    for task in tasks:
        cls = _task_class(task, epoch)
        key = task.target
        choice = pool.choices.get(key)
        owner = choice.owner if choice else key.removesuffix(":identity")
        tier = float(cfg.profile.get("tier_weights", {}).get(cls, 1.))
        impact = tier * (1. + math.log1p(degree[owner]))
        if epoch == 2 and observations and not task.key.startswith("structure:"):
            impact += tier * _sensitivity(task, observations)
        if (cfg.program_entity and cls == "EntityBundleLabeling_entity"
                and (oid := _entity_option(task.registry))):
            decisions.append(Decision(task.key, cls, impact, 0., {"Program": 0.},
                                      "Program", "program_entity_name", oid))
            continue
        uncertainty = 1.
        if task.key.startswith("structure:"):
            if key in pool.contested:
                if (cfg.prune_contested and epoch == 1 and task.distinction is None
                        and choice is not None and choice.kind == "join_key"
                        and solution.assignment.get(key) == "OFF"):
                    decisions.append(Decision(task.key, cls, impact, 0., {"Stop": 0.},
                                              "Stop", "protocol_invalid_contested"))
                    continue
                uncertainty = _voi(pool.traces.get(key), diagnostics.get(owner, {}).get(key))
            elif backbone.get(key) == Backbone.DETERMINED:
                decisions.append(_determined(task, cls, impact, choice, solution.assignment.get(key)))
                continue
        elif task.attributes is not None:
            n = len(task.attributes)
            uncertainty = n / (1 + n)

        row = cfg.profile["tasks"][cls]
        scores = {"Stop": 0.}
        for name in ("27B", "D2"):
            if name == "D2" and not cfg.mixed:
                continue
            model = row.get(name)
            if not model or not model["feasible"] or (name == "D2" and not _can_d2(task, cls)):
                continue
            scores[name] = impact * uncertainty * model["p"] - _cost(model, cfg)
        # Preserve 27B on a model tie. Budget ranking must ignore the Stop score.
        action = max((a for a in scores if a != "Stop"), key=scores.get, default="Stop")
        reason = "best_model"
        if action == "Stop":
            reason = "no_feasible_model"
        elif cfg.policy == "m2" and cfg.budget_ratio is None and scores[action] <= 0:
            action, reason = "Stop", "nonpositive_utility"
        elif budgeted and cfg.protect_structure and _protected(task, cls):
            reason = "protected_structure"
        elif budgeted:
            eligible.append(len(decisions))
        decisions.append(Decision(task.key, cls, impact, uncertainty, scores, action, reason))

    if budgeted:
        k = round(cfg.budget_ratio * len(eligible))
        if cfg.policy == "random":
            eligible.sort(key=lambda i: decisions[i].key)
            random.Random(cfg.seed + epoch).shuffle(eligible)
        elif cfg.policy == "u_only":
            eligible.sort(key=lambda i: (decisions[i].U, decisions[i].key), reverse=True)
        else:
            eligible.sort(key=lambda i: _rank(decisions[i], cfg))
        for i in eligible[k:]:
            decisions[i] = replace(decisions[i], action="Stop", reason="budget_cut_" + cfg.policy)
    return decisions


def summary(cfg, decisions):
    by_class = defaultdict(Counter)
    for d in decisions:
        by_class[d.task_class][d.action] += 1
    return dict(policy=cfg.policy, budget_ratio=cfg.budget_ratio, mixed=cfg.mixed,
                lam=cfg.lam, mu=cfg.mu, seed=cfg.seed,
                counts_by_action=dict(Counter(d.action for d in decisions)),
                counts_by_task_action={k: dict(v) for k, v in by_class.items()},
                decisions=[asdict(d) for d in decisions])
