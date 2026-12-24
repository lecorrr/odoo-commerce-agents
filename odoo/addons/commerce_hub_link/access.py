"""Which methods the hub and n8n may call, and how those methods read what they are sent."""

import functools
import inspect
import re

from psycopg2.errors import UniqueViolation

from odoo.exceptions import AccessError, ConcurrencyError, ValidationError

HUB_GROUP = "commerce_hub_link.group_hub_account"
AUTOMATION_GROUP = "commerce_hub_link.group_automation_account"
# JSON-2 keeps these arguments for itself, and a method would never get them.
RESERVED = {"ids", "context"}
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def _only_for(group):
    """Open a model method to one integration account over the JSON-2 API, and to nobody else.

    Such an account is a portal user with no rights of its own. The method checks what it is given
    and then works with full rights, so a stolen key can do these few things and nothing besides.
    """

    def decorate(method):
        if taken := RESERVED & inspect.signature(method).parameters.keys():
            raise TypeError(f"{method.__name__} needs another name for {', '.join(taken)}")

        @functools.wraps(method)
        def checked(self, *args, **kwargs):
            user = self.env.user
            if not self.env.su and not user.has_group(group):
                raise AccessError(self.env._("%s is for an integration account only.", method.__name__))
            # With the language of the account, which JSON-2 does not set, and without the context
            # of the caller: a "default_state" in it would get into new orders.
            own = self.with_context(user.context_get()).sudo()  # pylint: disable=context-overridden
            try:
                result = method(own, *args, **kwargs)
                own.env.flush_all()
            except UniqueViolation as error:
                # The same request came twice, and the first one stored its row after this transaction
                # had begun and stopped seeing news. Odoo begins such a transaction again, and then the
                # method finds the row.
                raise ConcurrencyError(f"{method.__name__}: {error}") from error
            return result

        return checked

    return decorate


hub_method = _only_for(HUB_GROUP)
automation_method = _only_for(AUTOMATION_GROUP)


class Payload:
    """Reads one JSON object, and names the field when a value is not what it should be."""

    def __init__(self, env, data, where="payload"):
        if not isinstance(data, dict):
            raise ValidationError(env._("%s must be an object.", where))
        self.env = env
        self.data = data
        self.where = where

    def _fail(self, key, expected):
        raise ValidationError(
            self.env._("%(where)s.%(key)s must be %(expected)s.", where=self.where, key=key, expected=expected)
        )

    def text(self, key, limit=255, required=True, cut=False):
        """With cut, for what strangers have written: an order is not refused over a long comment."""
        value = self.data.get(key)
        if isinstance(value, str):
            value = value.strip()[: limit if cut else None]
        if value in (None, "") and not required:
            return ""
        if not isinstance(value, str) or not value or len(value) > limit:
            self._fail(key, self.env._("a text of 1 to %s characters", limit))
        return value

    def uuid(self, key, required=True):
        value = self.data.get(key)
        if value is None and not required:
            return False
        if not isinstance(value, str) or not UUID.fullmatch(value):
            self._fail(key, self.env._("a UUID"))
        return value

    def choice(self, key, allowed, required=True):
        value = self.data.get(key)
        if value is None and not required:
            return False
        if value not in allowed:
            self._fail(key, self.env._("one of: %s", ", ".join(sorted(allowed))))
        return value

    def number(self, key, minimum, maximum, required=True):
        """A number, also when it is written as text: money travels as text so as not to lose cents."""
        value = self.data.get(key)
        if value is None and not required:
            return None
        try:
            number = None if isinstance(value, bool) else float(value)
        except (TypeError, ValueError):
            number = None
        if number is None or not minimum <= number <= maximum:
            self._fail(key, self.env._("a number from %(low)s to %(high)s", low=minimum, high=maximum))
        return number

    def moment(self, key, required=True):
        """A time as Odoo keeps it: UTC, 'YYYY-MM-DD HH:MM:SS'."""
        value = self.data.get(key)
        if value is None and not required:
            return False
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", value):
            self._fail(key, self.env._("a time in UTC, such as 2026-12-24 09:30:00"))
        return value

    def items(self, key, limit, required=True):
        """The objects of a list, each ready to be read in the same way."""
        value = self.data.get(key)
        if value is None and not required:
            return []
        if not isinstance(value, list) or len(value) > limit or (required and not value):
            self._fail(key, self.env._("a list of 1 to %s objects", limit))
        return [Payload(self.env, item, f"{self.where}.{key}[{index}]") for index, item in enumerate(value)]

    def nested(self, key, required=True):
        value = self.data.get(key)
        if value is None and not required:
            return None
        return Payload(self.env, value, f"{self.where}.{key}")
