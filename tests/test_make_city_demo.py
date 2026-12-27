from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from make_city_demo import STREET_PROPS, street_prop_indices


def test_city_demo_selects_clearable_props_by_model_and_nearby_position():
    objects = [SimpleNamespace(index=i, x=x + .5, z=z - .5, extra=0xFFFFFFFF)
               for i, (_, x, z) in enumerate(STREET_PROPS)]
    models = [name.upper() for name, _, _ in STREET_PROPS]
    assert street_prop_indices(objects, models) == list(range(len(STREET_PROPS)))
    objects[0].extra = 0x1234
    with pytest.raises(ValueError, match="clearable tree5"):
        street_prop_indices(objects, models)
