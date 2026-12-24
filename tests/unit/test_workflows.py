"""The files that n8n loads. What the workflows do is tested on a real n8n: tests/stack."""

import json
import re
import runpy
from pathlib import Path
from typing import Any

import pytest

N8N = Path(__file__).parents[2] / "n8n"
BUILT: dict[str, dict[str, Any]] = runpy.run_path(str(N8N / "build_workflows.py"))["build"]()
EACH = pytest.mark.parametrize("name", sorted(BUILT))


def test_the_files_are_what_the_generator_writes() -> None:
    files = {path.stem: path.read_text("utf-8") for path in (N8N / "workflows").glob("*.json")}
    assert {name: json.loads(text) for name, text in files.items()} == BUILT


@EACH
def test_every_node_is_connected(name: str) -> None:
    workflow = BUILT[name]
    names = [node["name"] for node in workflow["nodes"]]
    assert len(names) == len(set(names))
    links = workflow["connections"]
    fed = {to["node"] for link in links.values() for output in link["main"] for to in output}
    assert set(links) <= set(names)
    starts = {node["name"] for node in workflow["nodes"] if node["type"].endswith(
        ("Trigger", ".webhook"))}  # fmt: skip
    assert fed | starts == set(names)


@EACH
def test_a_failure_reaches_the_team(name: str) -> None:
    alert = BUILT["error-alert"]["id"]
    assert BUILT[name]["settings"].get("errorWorkflow") == (
        None if name == "error-alert" else alert
    )


@EACH
def test_the_setup_knows_every_key_and_every_word_to_fill_in(name: str) -> None:
    setup = (N8N / "setup.mjs").read_text("utf-8")
    keys = {key["id"] for node in BUILT[name]["nodes"]
            for key in node.get("credentials", {}).values()}  # fmt: skip
    words = set(re.findall(r"<<([A-Z_]+)>>", json.dumps(BUILT[name])))
    assert {key for key in keys if f"'{key}'" not in setup} == set()
    assert {word for word in words if f"\t\t{word}: setting(" not in setup} == set()
