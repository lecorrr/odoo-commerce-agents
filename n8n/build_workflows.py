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
FORM_KEY = {"httpHeaderAuth": {"id": "LeadFormToken001", "name": "Токен форми на сайті"}}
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


def is_true(name: str, x: int, y: int, value: str) -> dict[str, Any]:
    operator = {"type": "boolean", "operation": "true", "singleValue": True}
    rule = {"id": "is-true", "leftValue": value, "rightValue": "", "operator": operator}
    options = {"caseSensitive": True, "typeValidation": "strict", "version": 2}
    conditions = {"options": options, "conditions": [rule], "combinator": "and"}
    return node(name, "if", 2.2, x, y, parameters={"conditions": conditions})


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


def respond(name: str, x: int, y: int, status: int, body: str) -> dict[str, Any]:
    options = {"responseCode": status}
    parameters = {"respondWith": "json", "responseBody": body, "options": options}
    return node(name, "respondToWebhook", 1.4, x, y, parameters=parameters)


def stop(name: str, x: int, y: int, message: str) -> dict[str, Any]:
    return node(name, "stopAndError", 1, x, y, parameters={"errorMessage": message})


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


def lead_form() -> dict[str, Any]:
    form = "$('Website form').item.json.body"
    body = f"{{ form: {{ name: {form}.name, phone: {form}.phone, message: {form}.message, page: {form}.page }} }}"
    whole = {"response": {"response": {"fullResponse": True, "neverError": True}}}
    nodes = [
        webhook("Website form", "lead", FORM_KEY, "responseNode"),
        odoo("Create the lead", 220, 0, "crm.lead/automation_create_lead", body, options=whole),
        is_true("Is it accepted", 440, 0, "={{ $json.statusCode === 200 }}"),
        respond("Thank the visitor", 660, -100, 201, "={{ JSON.stringify({ created: $json.body.created }) }}"),
        code("Write the message", 880, -100, "lead"),
        # The lead is in Odoo already, so the visitor is not asked to try again.
        tell_team("Tell the team", 1100, -100),
        is_true("Is it the visitor's mistake", 660, 120, "={{ $json.statusCode === 422 }}"),
        respond("Ask to correct", 880, 60, 422, "={{ JSON.stringify({ error: $json.body.message }) }}"),
        respond("Ask to try later", 880, 220, 502, '{"error": "Odoo does not answer"}'),
        stop("Odoo refused", 1100, 220,
             "={{ 'Odoo: ' + $('Create the lead').item.json.statusCode + ' ' + JSON.stringify($('Create the lead').item.json.body).slice(0, 300) }}"),
    ]  # fmt: skip
    links = {
        "Website form": link("Create the lead"),
        "Create the lead": link("Is it accepted"),
        "Is it accepted": link("Thank the visitor", "Is it the visitor's mistake"),
        "Thank the visitor": link("Write the message"),
        "Write the message": link("Tell the team"),
        "Is it the visitor's mistake": link("Ask to correct", "Ask to try later"),
        "Ask to try later": link("Odoo refused"),
    }
    return workflow("LeadForm00000001", "Заявка з сайту в CRM", nodes, links)


def uncollected_parcels() -> dict[str, Any]:
    parcel = "$('Parcels that wait').item.json"
    fields = "number: p.number, state: p.state, status: p.status, city: p.city, branch: p.branch, free_until: p.free_until"
    reminder = (
        f"((p) => ({{ kind: 'parcel_waits', conversation: p.conversation, order: p.order, parcel: {{ {fields} }} }}))"
        f"({parcel})"
    )
    done = "{{ picking_id: {0}.id, reached: {1} }}"
    nodes = [
        every("Every day at 10:07", 0, 0, "7 10 * * *"),
        by_hand(0, 180),
        odoo("Parcels that wait", 220, 0, "stock.picking/automation_uncollected", "{ days: 3 }"),
        is_true("Did they buy in a chat", 440, 0, "={{ Boolean($json.conversation) }}"),
        hub("Remind the customer", 660, -100, "/automation/notify", reminder,
            onError="continueErrorOutput"),
        odoo("Note the reminder", 900, -140, "stock.picking/automation_reminded",
             done.format(parcel, "$json.reached")),
        odoo("Ask a person to call", 660, 140, "stock.picking/automation_reminded",
             done.format(parcel, "false")),
        # The others got theirs. This one is tried again tomorrow.
        stop("Some were not reminded", 900, 40, "={{ 'Не вдалося нагадати: ' + ($json.error?.message ?? $json.error) }}"),
    ]  # fmt: skip
    links = {
        "Every day at 10:07": link("Parcels that wait"),
        "Run by hand": link("Parcels that wait"),
        "Parcels that wait": link("Did they buy in a chat"),
        "Did they buy in a chat": link("Remind the customer", "Ask a person to call"),
        "Remind the customer": link("Note the reminder", "Some were not reminded"),
    }
    return workflow("UncollectedParc1", "Нагадати про посилку на відділенні", nodes, links)


def review_request() -> dict[str, Any]:
    order = "$('Orders to ask about').item.json"
    question = f"{{ kind: 'review', conversation: {order}.conversation, order: {order}.order }}"
    nodes = [
        every("Every day at 12:12", 0, 0, "12 12 * * *"),
        by_hand(0, 180),
        odoo("Orders to ask about", 220, 0, "sale.order/automation_reviews_due", "{ days: 7 }"),
        hub("Ask the customer", 440, 0, "/automation/notify", question,
            onError="continueErrorOutput"),
        # Also when the chat is closed for us: nobody is asked twice, and nobody is chased.
        odoo("Note the question", 680, -60, "sale.order/automation_review_asked",
             f"{{ order_id: {order}.id }}"),
        stop("Some were not asked", 680, 120, "={{ 'Не вдалося запитати: ' + ($json.error?.message ?? $json.error) }}"),
    ]  # fmt: skip
    links = {
        "Every day at 12:12": link("Orders to ask about"),
        "Run by hand": link("Orders to ask about"),
        "Orders to ask about": link("Ask the customer"),
        "Ask the customer": link("Note the question", "Some were not asked"),
    }
    return workflow("ReviewRequest001", "Попросити відгук через тиждень", nodes, links)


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
        "lead-form": lead_form(),
        "low-stock": low_stock(),
        "morning-digest": morning_digest(),
        "review-request": review_request(),
        "team-notice": team_notice(),
        "uncollected-parcels": uncollected_parcels(),
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, content in build().items():
        text = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
        (OUT / f"{name}.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
