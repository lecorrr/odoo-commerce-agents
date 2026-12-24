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

HUB = "http://api:8060"
ODOO = "http://odoo:8069"
TEAM_CHAT = "<<TEAM_CHAT_ID>>"
TIME_ZONE = "<<TIME_ZONE>>"
ALERT_ID = "ErrorAlert000001"

ODOO_KEY = {"httpHeaderAuth": {"id": "OdooAutomation01", "name": "Odoo: обліковий запис n8n"}}
HUB_KEY = {"httpHeaderAuth": {"id": "HubAutomation001", "name": "Хаб: токен автоматизацій"}}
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


def every(name: str, x: int, y: int, cron: str) -> dict[str, Any]:
    rule = {"interval": [{"field": "cronExpression", "expression": cron}]}
    return node(name, "scheduleTrigger", 1.2, x, y, parameters={"rule": rule})


def by_hand(x: int, y: int) -> dict[str, Any]:
    return node("Run by hand", "manualTrigger", 1, x, y)


def odoo(name: str, x: int, y: int, method: str, body: str, **more: Any) -> dict[str, Any]:
    parameters = {
        "method": "POST",
        "url": f"{ODOO}/json/2/{method}",
        "authentication": "genericCredentialType",
        "genericAuthType": "httpHeaderAuth",
        "sendHeaders": True,
        "headerParameters": {"parameters": [{"name": "X-Odoo-Database", "value": "odoo"}]},
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": f"={{{{ JSON.stringify({body}) }}}}",
        "options": {"timeout": 60000, **more.pop("options", {})},
    }
    return node(name, "httpRequest", 4.2, x, y, parameters=parameters, credentials=ODOO_KEY,
                **{**PATIENT, **more})  # fmt: skip


def hub(name: str, x: int, y: int, path: str, body: str = "", **more: Any) -> dict[str, Any]:
    parameters: dict[str, Any] = {
        "method": "POST" if body else "GET",
        "url": f"{HUB}{path}" if path.startswith("/") else path,
        "authentication": "genericCredentialType",
        "genericAuthType": "httpHeaderAuth",
        "options": {"timeout": 30000},
    }
    if body:
        send = {
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": f"={{{{ JSON.stringify({body}) }}}}",
        }
        parameters.update(send)
    return node(name, "httpRequest", 4.2, x, y, parameters=parameters, credentials=HUB_KEY,
                **{**PATIENT, **more})  # fmt: skip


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


def low_stock() -> dict[str, Any]:
    nodes = [
        every("Weekdays at 9:04", 0, 0, "4 9 * * 1-5"),
        by_hand(0, 180),
        odoo("What runs out", 220, 0, "product.product/automation_low_stock", "{ days: 7 }"),
        code("Write the message", 440, 0, "low-stock"),
        tell_team("Tell the team", 660, 0),
    ]
    links = {
        "Weekdays at 9:04": link("What runs out"),
        "Run by hand": link("What runs out"),
        "What runs out": link("Write the message"),
        "Write the message": link("Tell the team"),
    }
    return workflow("LowStock00000001", "Що закінчується на складі", nodes, links)


def morning_digest() -> dict[str, Any]:
    today = f"$now.setZone('{TIME_ZONE}').startOf('day')"
    since, until = f"{today}.minus({{ days: 1 }}).toUTC()", f"{today}.toUTC()"
    in_odoo = "toFormat('yyyy-MM-dd HH:mm:ss')"
    day = f"{{ since: {since}.{in_odoo}, until: {until}.{in_odoo} }}"
    url = (
        f"={HUB}/automation/digest?since={{{{ encodeURIComponent({since}.toISO()) }}}}"
        f"&until={{{{ encodeURIComponent({until}.toISO()) }}}}"
    )
    nodes = [
        every("Every day at 8:33", 0, 0, "33 8 * * *"),
        by_hand(0, 180),
        odoo("Yesterday in Odoo", 220, 0, "sale.order/automation_digest", day),
        hub("Yesterday in the hub", 440, 0, url),
        code("Write the message", 660, 0, "morning-digest"),
        tell_team("Tell the team", 880, 0),
    ]
    links = {
        "Every day at 8:33": link("Yesterday in Odoo"),
        "Run by hand": link("Yesterday in Odoo"),
        "Yesterday in Odoo": link("Yesterday in the hub"),
        "Yesterday in the hub": link("Write the message"),
        "Write the message": link("Tell the team"),
    }
    return workflow("MorningDigest001", "Вчорашній день за хвилину", nodes, links)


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
        "low-stock": low_stock(),
        "morning-digest": morning_digest(),
        "team-notice": team_notice(),
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, content in build().items():
        text = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
        (OUT / f"{name}.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
