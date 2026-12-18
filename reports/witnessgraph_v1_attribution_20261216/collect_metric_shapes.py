"""Read generated OB models only. Run in dev_eval_27b/ with python3 -B -."""

import re, yaml, json
from pathlib import Path

rows = []
for arm in ("wg_l0_full", "wg_27b_auto"):
    paths = sorted(Path("ob_dev18_v3", arm, "runs").glob("*/*/eob/*.semantic_model.yaml"))
    assert len(paths) == 18
    for p in paths:
        part = p.read_text().rpartition("\nmetrics:")[-1]
        obj = yaml.load("metrics:" + part, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        expr = [m["expression"]["dialects"][0]["expression"] for m in (obj["metrics"] or [])]
        quoted = [s for s in expr if re.search(r'"[^"]+"\."[^"]+"', s)]
        rows.append(
            dict(
                arm=arm,
                unit=p.name.split(".semantic_model")[0],
                metrics=len(expr),
                quoted=len(quoted),
                counts=sum(s.startswith("COUNT(") for s in expr),
                avgs=sum(s.startswith("AVG(") for s in expr),
                unquoted_prefix=sum(bool(re.search(r"[a-zA-Z0-9_]\.", s)) for s in expr),
            )
        )
print(json.dumps(rows))
