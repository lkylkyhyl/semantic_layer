#!/usr/bin/env bash
# Execute the offline analyses from the original report directory on aizoo-4090.
set -euo pipefail
cd -- "$(dirname -- "$0")"
export TMPDIR="$PWD" TEMP="$PWD" TMP="$PWD" PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME="$PWD"
python_bin="$PWD/../../.venv/bin/python"
for script in sizes ob ob_diagnostics projection burr burr_predicates dab rules rule_extensions sensitivity artifacts catalog_probe verify tables slices; do
    printf 'Running %s\n' "$script"
    "$python_bin" -B "$script.py" > "$script.replay.log"
done
/usr/bin/python3 -B heatmap.py
"$python_bin" -B assemble.py
