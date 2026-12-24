import json
from typing import Any

import pytest
from pydantic import ValidationError

from commerce_hub.core.toolbox import (
    TOOLS,
    TOOLS_WITHOUT_BRANCHES,
    Arguments,
    description,
    schema,
)

EVERY_TOOL = {
    **TOOLS_WITHOUT_BRANCHES,
    **{f"{name}, with branches": t for name, t in TOOLS.items()},
}


def objects(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, list):
        return [found for item in node for found in objects(item)]
    if not isinstance(node, dict):
        return []
    own = [node] if node.get("type") == "object" else []
    return own + [found for item in node.values() for found in objects(item)]


@pytest.mark.parametrize("tool", EVERY_TOOL.values(), ids=EVERY_TOOL)
def test_every_schema_fits_the_strict_mode_of_both_providers(tool: type[Arguments]) -> None:
    found = objects(schema(tool))
    assert found
    for item in found:
        assert item["additionalProperties"] is False
        assert set(item["required"]) == set(item["properties"])
    text = json.dumps(schema(tool))
    for unknown in ("$ref", "$defs", "minLength", "maximum", "minItems", '"title"'):
        assert unknown not in text
    assert len(description(tool)) > 40


def test_limits_left_out_of_the_schema_are_checked_in_code() -> None:
    order = TOOLS["calculate_order"]
    good = {"items": [{"sku": "TENT-2", "quantity": 1}], "city_ref": None, "branch_ref": None}
    assert order.model_validate(good)
    for items in ([], [{"sku": "TENT-2", "quantity": 0}], [{"sku": "", "quantity": 1}]):
        with pytest.raises(ValidationError):
            order.model_validate({**good, "items": items})
    with pytest.raises(ValidationError, match="discount"):
        order.model_validate({**good, "discount": 10})


def test_a_shop_without_branches_takes_an_address_in_words() -> None:
    assert "find_branch" not in TOOLS_WITHOUT_BRANCHES
    text = json.dumps([schema(tool) for tool in TOOLS_WITHOUT_BRANCHES.values()])
    text += "".join(description(tool) for tool in TOOLS_WITHOUT_BRANCHES.values())
    assert "branch" not in text
    assert "address" in schema(TOOLS_WITHOUT_BRANCHES["propose_order"])["required"]
    assert "branch_ref" in schema(TOOLS["propose_order"])["required"]
