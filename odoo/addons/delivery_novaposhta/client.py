"""Nova Poshta's API: one address, a JSON body that names a model and a method.

A refusal comes back as HTTP 200 with "success": false, so the status code alone says nothing.
"""

import logging

import requests

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

URL = "https://api.novaposhta.ua/v2.0/json/"
TIMEOUT_SECONDS = (5, 20)  # to connect, to answer


class NovaPoshtaError(UserError):
    """Nova Poshta refused, did not answer, or cannot be asked before the shop has set it up."""


class NovaPoshtaClient:
    def __init__(self, env, url, key):
        self.env = env
        self.url = url or URL
        self.key = key

    def call(self, model, method, **properties):
        """The "data" list of the reply."""
        body = {"apiKey": self.key, "modelName": model, "calledMethod": method, "methodProperties": properties}
        try:
            response = requests.post(self.url, json=body, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            reply = response.json()
        except (requests.RequestException, ValueError) as error:
            _logger.warning("Nova Poshta %s.%s failed: %s", model, method, type(error).__name__)
            raise NovaPoshtaError(self.env._("Nova Poshta does not answer. Try again in a few minutes.")) from error
        if not isinstance(reply, dict) or not reply.get("success"):
            reasons = "; ".join(map(str, (isinstance(reply, dict) and reply.get("errors")) or ["?"]))
            raise NovaPoshtaError(self.env._("Nova Poshta: %s", reasons))
        return reply.get("data") or []
