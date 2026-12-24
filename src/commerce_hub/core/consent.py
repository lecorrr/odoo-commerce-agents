"""Whether a customer said yes to an order.

The rule is strict on purpose. «Так, але синій» is not a yes, and an order made by mistake costs the
shop a parcel there and back. Anything this list does not know goes to the assistant as a question.
"""

import re

_YES = frozenset(
    {
        "так", "так так", "так підтверджую", "підтверджую", "підтвердити", "підтверджую замовлення",
        "так оформлюйте", "оформлюйте", "оформляйте", "так все вірно", "все вірно", "все правильно",
        "так все правильно", "згоден", "згодна", "ок", "окей", "добре", "добре оформлюйте",
        "замовляю", "да", "да подтверждаю", "подтверждаю", "оформляйте пожалуйста",
        "оформлюйте будь ласка", "так будь ласка", "yes", "ok", "+",
    }
)  # fmt: skip


def is_yes(text: str) -> bool:
    words = re.sub(r"[^\w+' ʼ’]+", " ", text.casefold()).split()
    return " ".join(words) in _YES
