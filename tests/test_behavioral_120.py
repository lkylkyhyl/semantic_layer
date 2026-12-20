"""Every labeled case produces an independent pytest and JUnit result."""
import pytest

from wg_experiments.validation.behavior import inventory, DIFFERENTIAL
from wg_experiments.validation.cases import differential

SCENARIOS = inventory()


@pytest.mark.parametrize("label",sorted(SCENARIOS))
def test_behavior(label,tmp_path):
    SCENARIOS[label](tmp_path)


@pytest.mark.parametrize("oracle",DIFFERENTIAL)
def test_differential(oracle,tmp_path):
    getattr(differential,oracle)(tmp_path)
