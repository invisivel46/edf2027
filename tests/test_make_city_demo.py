from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from make_city_demo import STREET_PROPS, safe_model_index, street_prop_indices


def test_city_demo_selects_clearable_props_by_model_and_nearby_position():
    objects = [SimpleNamespace(index=i, x=x + .5, z=z - .5, extra=0xFFFFFFFF)
               for i, (_, x, z) in enumerate(STREET_PROPS)]
    models = [name.upper() for name, _, _ in STREET_PROPS]
    assert street_prop_indices(objects, models) == list(range(len(STREET_PROPS)))
    objects[0].extra = 0x1234
    with pytest.raises(ValueError, match="clearable tree5"):
        street_prop_indices(objects, models)


def test_city_demo_uses_only_safe_nearby_car_templates():
    objects = [SimpleNamespace(index=0, x=340, z=-150, extra=0x1234),
               SimpleNamespace(index=1, x=350, z=-150, extra=0xFFFFFFFF)]
    models = ["kuruma_01.Dxm", "KURUMA_01.DXM"]
    assert safe_model_index(objects, models, "kuruma_01.dxm", 355, -150) == 1
    objects[1].extra = 0x1234
    with pytest.raises(ValueError, match="safe kuruma_01"):
        safe_model_index(objects, models, "kuruma_01.dxm", 355, -150)
