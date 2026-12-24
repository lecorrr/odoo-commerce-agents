"""Messages that code writes to customers, so that no model can get them wrong."""

from datetime import date
from decimal import Decimal

from commerce_hub.contracts import Button, HandoffReason, Parcel, Payment, Proposal

_PAYMENTS = {
    Payment.CASH_ON_DELIVERY: "при отриманні",
    Payment.PREPAID: "наперед, рахунок надішле менеджер",
}
_MONTHS = (
    "січня", "лютого", "березня", "квітня", "травня", "червня",
    "липня", "серпня", "вересня", "жовтня", "листопада", "грудня",
)  # fmt: skip


def money(amount: Decimal) -> str:
    """4200 -> «4 200 грн». Kopecks are shown only when there are some."""
    text = f"{amount:,.2f}".replace(",", "\u00a0").replace(".", ",").removesuffix(",00")
    return f"{text}\u00a0грн"


def day(value: date) -> str:
    return f"{value.day} {_MONTHS[value.month - 1]}"


def introduction(shop_name: str) -> str:
    return (
        f"Вітаю! Я помічник магазину «{shop_name}», програма зі штучним інтелектом. "
        "Менеджера можна покликати будь-коли, просто напишіть про це."
    )


def back_from_a_person() -> str:
    return "Далі з вами знову помічник-програма."


def proposal(offer: Proposal) -> str:
    lines = [
        f"• {line.name}, {line.quantity}\u00a0шт × {money(line.price)} = {money(line.total)}"
        for line in offer.lines
    ]
    place = (
        f"{offer.city.name}, {offer.branch.name}" if offer.city and offer.branch else offer.address
    )
    return "\n".join(
        [
            "Перевірте, будь ласка, замовлення:",
            *lines,
            f"Разом за товари: {money(offer.total)}",
            f"Доставка: {_delivery(offer)}",
            f"Куди: {place}",
            f"Отримувач: {offer.first_name} {offer.last_name}, {offer.phone}",
            f"Оплата: {_PAYMENTS[offer.payment]}",
            "",
            "Усе правильно?",
        ]
    )


def _delivery(offer: Proposal) -> str:
    if offer.delivery_paid_by_shop:
        return "коштом магазину"
    if offer.delivery_price is None:
        return "за тарифом перевізника"
    return f"приблизно {money(offer.delivery_price)}, оплачується перевізнику"


def proposal_buttons(offer: Proposal) -> tuple[Button, ...]:
    return (
        Button(title="Підтвердити", action=f"confirm:{offer.id}"),
        Button(title="Змінити", action=f"change:{offer.id}"),
    )


def order_received(number: str, *, news_come_here: bool) -> str:
    then = (
        "Менеджер перевірить його і ми напишемо вам сюди."
        if news_come_here
        else "Менеджер перевірить його й зателефонує, якщо треба щось уточнити. "
        "Де воно зараз, можна спитати тут."
    )
    return f"Дякуємо! Ваше замовлення {number} записано. {then}"


def order_approved(number: str) -> str:
    return f"Замовлення {number} підтверджено, збираємо посилку. Номер накладної надішлемо сюди."


def order_declined(number: str) -> str:
    return f"На жаль, замовлення {number} ми виконати не можемо. Менеджер напише вам, чому."


def order_delayed() -> str:
    return "Записую замовлення, це триває довше, ніж зазвичай. Напишу, щойно буде готово."


def order_failed() -> str:
    return "Не вдалося записати замовлення. Менеджер уже бачить це і зв'яжеться з вами."


def proposal_outdated() -> str:
    return "Цей підсумок уже не чинний. Напишіть, що замовляємо, і я складу новий."


def what_to_change() -> str:
    return "Напишіть, що змінити: товар, кількість, відділення, отримувача чи оплату."


def parcel(order: str, news: Parcel) -> str | None:
    """None when there is nothing the customer needs to know."""
    if news.state == "created":
        return (
            f"Замовлення {order} зібрано, накладна Нової пошти {news.number}. "
            f"Їде сюди: {news.city}, {news.branch}. Напишемо, коли прибуде."
        )
    if news.state == "arrived":
        until = f" Безкоштовно зберігається до {day(news.free_until)}." if news.free_until else ""
        return (
            f"Посилка {news.number} із замовленням {order} уже чекає на вас: "
            f"{news.city}, {news.branch}.{until}"
        )
    if news.state == "refused":
        return (
            f"Посилку {news.number} із замовленням {order} не забрали, і вона повертається до нас. "
            "Якщо вона ще потрібна, напишіть сюди."
        )
    return None


def reminder(order: str, news: Parcel) -> str:
    until = f" Безкоштовно зберігається до {day(news.free_until)}." if news.free_until else ""
    return (
        f"Нагадуємо: посилка {news.number} із замовленням {order} досі чекає на вас, "
        f"{news.city}, {news.branch}.{until}"
    )


def review_request(order: str, where: str) -> str:
    return (
        f"Як вам покупка із замовлення {order}? Будемо вдячні за відгук: {where}. "
        "А якщо щось не так, напишіть сюди, і менеджер допоможе."
    )


def handed_over(reason: HandoffReason, minutes: int) -> str:
    if reason is HandoffReason.ASSISTANT_FAILED:
        start = "Не вийшло відповісти автоматично, тож передаю розмову менеджеру."
    elif reason is HandoffReason.BUDGET:
        start = "Передаю розмову менеджеру."
    else:
        start = "Передаю розмову менеджеру, він бачить усе, що ви написали."
    return f"{start} У робочий час відповідає протягом {minutes}\u00a0хвилин."


def will_be_contacted(*, phone_known: bool) -> str:
    """For a shop whose people cannot write into the chat, so they call."""
    if phone_known:
        return "Передаю ваше питання менеджеру, він вам зателефонує."
    return (
        "Передаю ваше питання менеджеру. Напишіть, будь ласка, номер телефону, "
        "щоб він міг вам подзвонити."
    )


def cannot_help() -> str:
    return (
        "На це я відповісти не можу. Допоможу з вибором спорядження, замовленням і доставкою, "
        "а якщо потрібна людина, покличу менеджера."
    )


def too_many_messages() -> str:
    return "Забагато повідомлень поспіль. Зачекайте хвилину, будь ласка."
