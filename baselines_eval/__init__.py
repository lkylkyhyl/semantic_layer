"""Isolated unified 3-baseline evaluation suite for WitnessGraph (DABstep, Burr, OntologyBench).

Strictly isolated from legacy `dabstep_eval/` core modules and `external/` repositories.
Never reads or mounts `heldout_195_frozen.jsonl` or any benchmark ground-truth artifact during building.
"""
