"""Writes the workflow files, so that ids, names and positions stay consistent.

Run it after a change: uv run python n8n/build_workflows.py
Words in double angle brackets are filled in by setup.mjs when it loads the workflows.
"""

import json
import re
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
OUT = HERE / "workflows"

TEAM_CHAT = "<<TEAM_CHAT_ID>>"
TIME_ZONE = "<<TIME_ZONE>>"
ALERT_ID = "ErrorAlert000001"

NOTICE_KEY = {
    "httpHeaderAuth": {"id": "TeamNoticeToken1", "name": "Токен, з яким хаб приходить у n8n"}
}
TELEGRAM = {"telegramApi": {"id": "TeamTelegram0001", "name": "Telegram: чат команди"}}

# A server that restarts, or a short break in the network.
PATIENT = {"retryOnFail": True, "maxTries": 3, "waitBetweenTries": 5000}


def node(name: str, kind: str, version: float, x: int, y: int, **more: Any) -> dict[str, Any]:
    parameters = more.pop("parameters", {})
    identity = {"id": re.sub(r"\W+", "-", name.lower()), "name": name}
    where = {"type": f"n8n-nodes-base.{kind}", "typeVersion": version, "position": [x, y]}
    return {**identity, **where, "parameters": parameters, **more}


def link(*outputs: str | tuple[str, ...]) -> dict[str, Any]:
    """One entry for each output of the node, with the nodes that it feeds."""
    return {
        "main": [
            [
                {"node": name, "type": "main", "index": 0}
                for name in ((output,) if isinstance(output, str) else output)
                if name
            ]
            for output in outputs
        ]
    }


def workflow(
    key: str, name: str, nodes: list[dict[str, Any]], links: dict[str, Any]
) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "executionOrder": "v1",
        "timezone": TIME_ZONE,
        # What went well holds names and phones, and nobody needs it later.
        "saveDataSuccessExecution": "none",
        "saveDataErrorExecution": "all",
        "executionTimeout": 300,
    }
    if key != ALERT_ID:
        settings["errorWorkflow"] = ALERT_ID
    return {"id": key, "name": name, "nodes": nodes, "connections": links, "settings": settings}


def script(name: str) -> str:
    """The code is kept in files of its own, where an editor understands it."""
    files = [HERE / "code" / f"{part}.js" for part in ("shared", name)]
    return "\n".join(file.read_text(encoding="utf-8").strip() for file in files)


def code(name: str, x: int, y: int, file: str, *, each: bool = False) -> dict[str, Any]:
    mode = {"mode": "runOnceForEachItem"} if each else {}
    return node(name, "code", 2, x, y, parameters={**mode, "jsCode": script(file)})


def tell_team(name: str, x: int, y: int, **more: Any) -> dict[str, Any]:
    parameters = {
        "chatId": TEAM_CHAT,
        "text": "={{ $json.text }}",
        "additionalFields": {
            "appendAttribution": False,
            "disable_web_page_preview": True,
            "parse_mode": "HTML",
        },
    }
    return node(name, "telegram", 1.2, x, y, parameters=parameters, credentials=TELEGRAM,
                **{**PATIENT, **more})  # fmt: skip


def webhook(name: str, path: str, key: dict[str, Any], answers: str) -> dict[str, Any]:
    parameters = {
        "httpMethod": "POST",
        "path": path,
        "authentication": "headerAuth",
        "responseMode": answers,
        "options": {},
    }
    return node(name, "webhook", 2, 0, 0, parameters=parameters, webhookId=path, credentials=key)


def team_notice() -> dict[str, Any]:
    """The answer waits for Telegram: without it the hub would think that somebody was told."""
    nodes = [
        webhook("News from the hub", "team-notice", NOTICE_KEY, "lastNode"),
        code("Write the message", 220, 0, "team-notice"),
        tell_team("Tell the team", 440, 0),
    ]
    links = {
        "News from the hub": link("Write the message"),
        "Write the message": link("Tell the team"),
    }
    return workflow("TeamNotice000001", "Новини хаба в чат команди", nodes, links)


def error_alert() -> dict[str, Any]:
    nodes = [
        node("When a workflow fails", "errorTrigger", 1, 0, 0),
        code("Write the message", 220, 0, "error-alert"),
        tell_team("Tell the team", 440, 0),
    ]
    links = {
        "When a workflow fails": link("Write the message"),
        "Write the message": link("Tell the team"),
    }
    return workflow(ALERT_ID, "Автоматизація зламалася", nodes, links)


def build() -> dict[str, dict[str, Any]]:
    return {
        "error-alert": error_alert(),
        "team-notice": team_notice(),
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, content in build().items():
        text = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
        (OUT / f"{name}.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
