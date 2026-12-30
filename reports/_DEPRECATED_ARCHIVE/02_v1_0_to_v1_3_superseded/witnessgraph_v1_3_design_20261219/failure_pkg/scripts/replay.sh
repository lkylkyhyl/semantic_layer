#!/bin/bash
set -eu
export T="$(mktemp -d /tmp/wg_diag.XXXXXXXX)"
export R=wg_experiments/results/v1_2_eval
export PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export TMPDIR="$T"
P="$(cd "$(dirname "$0")" && pwd)"
py="$(cd ../witnessgraph_baselines_20261213 && pwd)/.venv/bin/python"
ln -s "$(realpath "$1")" "$T/wg_v12_logs_and_io_20261218.zip"
export B="$T"
echo "$T"
for variant in base cap32 burr; do
  "$py" -B "$P/probe.py" "$variant" >"$T/$variant.log"
done
"$py" -B "$P/year.py" >"$T/year.log"
"$py" -B "$P/aux.py"
"$py" -B "$P/reference.py" >"$T/reference.log"
cd "$T"
"$py" -B "$P/astro.py"
"$py" -B "$P/analyse.py" >stats.txt
"$py" -B "$P/check.py" | tee replay_check.txt

