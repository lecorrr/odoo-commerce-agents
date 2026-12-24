"""From a proposal to an order, and what the customer hears on the way."""

from datetime import date
from decimal import Decimal

import pytest

from commerce_hub.contracts import (
    Channel,
    DeliveryPrice,
    Handler,
    HandoffReason,
    OrderStatus,
)
from commerce_hub.errors import Refused, Unavailable
from tests.fakes import BRANCH
from tests.house import SHOP, House

PURCHASE = {
    "items": [{"sku": "TENT-2-GR", "quantity": 1}],
    "first_name": "Олена",
    "last_name": "Коваль",
    "phone": "067 111 22 33",
    "branch_ref": BRANCH.ref,
    "payment": "cash_on_delivery",
}


async def offer(house: House, **more: object) -> str:
    """The customer has said everything, and the assistant proposes the order."""
    house.model.calls("find_branch", city="Львів", branch="5")
    house.model.calls("propose_order", **{**PURCHASE, **more})
    await house.ask("Беру зелений. Олена Коваль, 067 111 22 33, Львів, відділення 5")
    message = house.sender.sent[-1]
    assert [button.title for button in message.buttons] == ["Підтвердити", "Змінити"]
    return message.buttons[0].action


async def test_the_customer_sees_exactly_what_will_be_ordered(house: House) -> None:
    await offer(house)
    text = house.sender.texts[-1]
    for part in ("Намет «Край 2»", "4\u00a0200", "Олена Коваль", BRANCH.name, "95"):
        assert part in text
    assert house.office.proposals == []  # nothing is ordered before the yes
    assert [trace["outcome"] for trace in await house.traces()] == ["proposed"]


async def test_an_order_does_not_wait_for_the_price_of_its_delivery(house: House) -> None:
    house.office.quote = DeliveryPrice(available=True, reason="Нова пошта зараз не називає ціну.")
    button = await offer(house)
    assert "Доставка: за тарифом перевізника" in house.sender.texts[-1]
    await house.ask("", action=button)
    assert len(house.office.proposals) == 1


async def test_the_button_places_the_order(house: House) -> None:
    button = await offer(house)
    await house.ask("", action=button)
    (proposal,) = house.office.proposals
    assert proposal.phone == "+380671112233"
    assert proposal.branch == BRANCH
    assert proposal.total == Decimal("4200.00")
    assert "S00001" in house.sender.texts[-1]
    assert "ми напишемо вам сюди" in house.sender.texts[-1]


async def test_a_plain_yes_places_it_too(house: House) -> None:
    await offer(house)
    await house.ask("Так, підтверджую!")
    assert len(house.office.proposals) == 1


async def test_a_yes_with_a_condition_goes_to_the_assistant(house: House) -> None:
    await offer(house)
    house.model.says("Який колір поставити?")
    await house.ask("Так, але інший колір")
    assert house.office.proposals == []


async def test_a_yes_to_another_question_is_no_order(house: House) -> None:
    await offer(house)
    house.model.says("Є. Поміняти зелений на помаранчевий?")
    await house.ask("а помаранчевий є?")
    house.model.says("Складаю новий підсумок.")
    await house.ask("так")
    assert house.office.proposals == []
    assert house.sender.texts[-1] == "Складаю новий підсумок."


async def test_a_yes_beside_an_open_question_is_no_order(house: House) -> None:
    await offer(house)
    await house.customer("а чек буде?")
    await house.customer("добре")
    house.model.says("Так, чек у посилці. Підтверджуєте замовлення?")
    await house.work()
    assert house.office.proposals == []


async def test_a_yes_before_the_summary_arrived_is_no_order(house: House) -> None:
    """They answer what they see, and this is still on its way."""
    house.model.calls("find_branch", city="Львів", branch="5")
    house.model.calls("propose_order", **PURCHASE)
    await house.customer("Беру зелений. Олена Коваль, 067 111 22 33, Львів, відділення 5")
    await house.work("turn")
    await house.customer("так")
    await house.work("place_order")
    assert house.office.proposals == []


async def test_a_yes_to_a_summary_of_yesterday_is_told_so(house: House) -> None:
    await offer(house)
    house.clock.advance(hours=25)
    await house.ask("так")
    assert house.office.proposals == []
    assert "чинний" in house.sender.texts[-1]


async def test_a_second_yes_is_not_a_question(house: House) -> None:
    await offer(house)
    await house.customer("так")
    await house.customer("підтверджую")
    await house.work()  # the model is not asked, nothing was planned for it
    assert len(house.office.proposals) == 1
    assert not (await house.chat()).has_unanswered


async def test_the_press_of_a_button_is_no_part_of_the_next_question(house: House) -> None:
    button = await offer(house)
    await house.ask("Підтвердити", action=button)
    house.model.says("Так, є.")
    await house.ask("А газ є?")
    question = house.model.histories[-1][-1].text
    assert question.endswith("\nА газ є?")
    assert "Підтвердити" not in question


async def test_what_is_ordered_meanwhile_is_not_offered_again(house: House) -> None:
    """The button is pressed while the model puts the same order together once more."""
    button = await offer(house)

    async def presses() -> None:
        await house.customer(action=button)

    house.model.on_step = presses
    house.model.calls("find_branch", city="Львів", branch="5")
    house.model.calls("propose_order", **PURCHASE)
    await house.ask("Так, все вірно, дякую!")
    assert len(house.office.proposals) == 1
    assert "S00001" in house.sender.texts[-1]
    house.model.says("Гарного дня!")
    await house.ask("Добре")
    assert len(house.office.proposals) == 1


async def test_another_order_that_crosses_a_yes_goes_to_a_person(house: House) -> None:
    button = await offer(house)

    async def presses() -> None:
        await house.customer(action=button)

    house.model.on_step = presses
    house.model.calls("find_branch", city="Львів", branch="5")
    more = [{"sku": "TENT-2-GR", "quantity": 1}, {"sku": "TENT-2-OR", "quantity": 1}]
    house.model.calls("propose_order", **{**PURCHASE, "items": more})
    await house.ask("Додайте ще помаранчевий")
    assert len(house.office.proposals) == 1
    chat = await house.chat()
    assert (chat.handler, chat.handoff_reason) == (Handler.WAITING, HandoffReason.ORDER_CHANGE)
    assert (chat.handoff_summary or "").count("Край 2") == 2


async def test_change_after_the_yes_calls_a_person(house: House) -> None:
    """The order is with the shop already. A new one would be a second parcel."""
    button = await offer(house)
    await house.ask("", action=button)
    await house.ask("", action=button.replace("confirm", "change"))
    chat = await house.chat()
    assert (chat.handler, chat.handoff_reason) == (Handler.WAITING, HandoffReason.ORDER_CHANGE)
    assert "S00001" in (chat.handoff_summary or "")
    assert len(house.office.proposals) == 1


async def test_nobody_changes_the_order_of_another_customer(house: House) -> None:
    button = await offer(house)
    await house.ask("", action=button)
    await house.ask("", action=button.replace("confirm", "change"), chat_id="43")
    chat = await house.chat("43")
    assert chat.handler is Handler.ASSISTANT
    assert "що змінити" in house.sender.texts[-1]


@pytest.mark.parametrize(
    ("event", "expected"),
    [("take_over", Handler.OPERATOR), ("close", Handler.WAITING)],
)
async def test_an_order_that_fails_is_never_forgotten(
    house: House, event: str, expected: Handler
) -> None:
    """A person took the chat or closed it before it turned out that the order was not written."""
    button = await offer(house)
    house.office.trouble += [Refused("Odoo: 422 the phone")]
    await house.customer(action=button)
    chat = await house.chat()
    await house.odoo(event, conversation=chat.id)
    await house.work()
    chat = await house.chat()
    assert chat.handler is expected
    ((kind, title, details),) = house.notifier.notices
    assert (kind, details["conversation"]) == ("order_failed", str(chat.id))
    assert "Оформіть його вручну" in title
    assert details["goods"] == "Намет «Край 2» × 1"
    assert "422 the phone" in details["error"]


@pytest.mark.parametrize("news", ["order_approved", "order_declined"])
async def test_the_team_tells_a_customer_whom_instagram_keeps_from_us(
    house: House, news: str
) -> None:
    await house.customer("Дякую", channel=Channel.INSTAGRAM)
    chat = await house.chat(channel=Channel.INSTAGRAM)
    house.model.says("Прошу")
    await house.work()
    house.clock.advance(hours=25)
    await house.odoo(news, conversation=chat.id, order="S00007")
    await house.work()
    ((kind, title, details),) = house.notifier.notices
    assert (kind, details["channel"]) == ("news_not_delivered", "instagram")
    assert "S00007" in title
    assert "S00007" in details["text"]


async def test_two_presses_make_one_order(house: House) -> None:
    button = await offer(house)
    await house.customer(action=button)
    await house.customer(action=button)
    await house.work()
    assert len(house.office.proposals) == 1
    assert sum("S00001" in text for text in house.sender.texts) == 1


async def test_change_takes_the_offer_back(house: House) -> None:
    button = await offer(house)
    change = button.replace("confirm", "change")
    await house.ask("", action=change)
    assert "що змінити" in house.sender.texts[-1]
    await house.ask("", action=button)
    assert house.office.proposals == []
    assert "вже не чинний" in house.sender.texts[-1].replace("уже", "вже")


async def test_an_offer_of_yesterday_is_asked_for_again(house: House) -> None:
    button = await offer(house)
    house.clock.advance(hours=25)
    await house.ask("", action=button)
    assert house.office.proposals == []


async def test_nobody_confirms_the_offer_of_another_customer(house: House) -> None:
    button = await offer(house)
    await house.ask("", action=button, chat_id="43")
    await house.ask("", action="confirm:not-an-id", chat_id="43")
    assert house.office.proposals == []


async def test_a_price_that_changed_is_never_ordered(house: House) -> None:
    """The price comes from the shop at the moment of the offer, whatever the model says."""
    offered = house.office.offered["TENT-2-GR"]
    house.office.offered["TENT-2-GR"] = offered.model_copy(update={"price": Decimal("4500.00")})
    button = await offer(house)
    await house.ask("", action=button)
    assert house.office.proposals[0].total == Decimal("4500.00")


@pytest.mark.parametrize(
    ("wrong", "error"),
    [
        ({"items": [{"sku": "TENT-4", "quantity": 1}]}, "є лише 0"),
        ({"items": [{"sku": "TENT-2-OR", "quantity": 2}]}, "є лише 1"),
        ({"items": [{"sku": "TENT-99", "quantity": 1}]}, "TENT-99"),
        ({"phone": "12345"}, "номер телефону"),
        ({"branch_ref": "branch-invented"}, "find_branch"),
        ({"items": []}, "items"),
        ({"items": [{"sku": "TENT-2-GR", "quantity": 0}]}, "quantity"),
        ({"payment": "crypto"}, "payment"),
    ],
)
async def test_an_order_that_cannot_be_goes_back_to_the_model(
    house: House, wrong: dict[str, object], error: str
) -> None:
    house.model.calls("find_branch", city="Львів", branch="5")
    house.model.calls("propose_order", **{**PURCHASE, **wrong})
    house.model.says("Уточніть, будь ласка.")
    await house.ask("Беру зелений. Олена Коваль, 067 111 22 33, Львів, відділення 5")
    result = house.model.results[-1]
    assert result.is_error
    assert error in result.content


async def test_a_number_that_the_customer_never_wrote_is_not_used(house: House) -> None:
    house.model.calls("find_branch", city="Львів", branch="5")
    house.model.calls("propose_order", **{**PURCHASE, "phone": "0509998877"})
    house.model.says("Підкажіть ваш номер телефону.")
    await house.ask("Беру зелений, Львів, 5")
    assert "клієнт у розмові не називав" in house.model.results[-1].content


async def test_an_office_that_is_slow_keeps_the_order_and_says_so(house: House) -> None:
    button = await offer(house)
    house.office.trouble += [Unavailable("Odoo: 502")] * 3
    await house.ask("", action=button)
    assert len(house.office.proposals) == 1
    delayed, received = house.sender.texts[-2:]
    assert "довше" in delayed
    assert "S00001" in received


async def test_an_order_that_cannot_be_written_goes_to_a_person(house: House) -> None:
    button = await offer(house)
    house.office.trouble.append(Refused("Odoo: 422 proposal.lines: the price has changed"))
    await house.ask("", action=button)
    chat = await house.chat()
    assert (chat.handler, chat.handoff_reason) == (
        Handler.WAITING,
        HandoffReason.ASSISTANT_FAILED,
    )
    assert "Оформіть його вручну" in (chat.handoff_summary or "")
    assert "the price has changed" in (chat.handoff_summary or "")
    assert "зв'яжеться з вами" in house.sender.texts[-1]
    # The team hears what was ordered, and by whom only in Odoo.
    ((kind, _, details),) = house.notifier.notices
    assert (kind, details["conversation"]) == ("order_failed", str(chat.id))
    assert "Коваль" not in str(details)
    assert "0671112233"[1:] not in str(details)


async def test_the_customer_hears_what_a_person_decided(house: House) -> None:
    button = await offer(house)
    await house.ask("", action=button)
    chat = await house.chat()
    await house.odoo(
        "order_approved", conversation=chat.id, proposal="p", order="S00001", total="4200.00"
    )
    await house.odoo(
        "parcel", conversation=chat.id, proposal="p", order="S00001", number="20451234567890",
        state="arrived", status="Прибув", city="Львів", branch=BRANCH.name,
        free_until=date(2026, 12, 31),
    )  # fmt: skip
    await house.work()
    approved, arrived = house.sender.texts[-2:]
    assert "S00001" in approved
    assert "20451234567890" in arrived
    assert "31 грудня" in arrived


async def test_the_status_of_an_order_needs_its_phone(house: House) -> None:
    house.office.statuses[("S00042", "+380671112233")] = OrderStatus(
        number="S00042", state="packing", total=Decimal("4200.00")
    )
    house.model.calls("order_status", number="S00042", phone="0671112233")
    house.model.says("Підкажіть телефон із замовлення.")
    await house.ask("Де моє замовлення S00042?")
    assert "4 200" not in house.model.results[-1].content
    house.model.calls("order_status", number="С00042", phone="0671112233")  # a Cyrillic letter
    house.model.says("Замовлення S00042 збирають, сума 4 200 грн.")
    await house.ask("067 111 22 33")
    assert "4 200 грн" in house.model.results[-1].content
    assert house.sender.texts[-1].startswith("Замовлення S00042 збирають")


async def test_a_shop_without_branches_takes_an_address(house: House) -> None:
    """KeyCRM has no directory of Nova Poshta, so the customer names the branch in words."""
    house.build(courier=None, inbox=None, callbacks=house.office)
    house.model.calls(
        "propose_order",
        items=PURCHASE["items"],
        first_name="Олена",
        last_name="Коваль",
        phone="0671112233",
        address="Львів, відділення 5",
        payment="prepaid",
    )
    await house.ask("Беру зелений. Олена Коваль, 0671112233, Львів, відділення 5")
    assert "find_branch" not in house.model.tools
    await house.ask("так")
    (proposal,) = house.office.proposals
    assert (proposal.address, proposal.branch) == ("Львів, відділення 5", None)
    assert SHOP.name in house.model.system
    # Nor does it tell the hub what becomes of an order, so no news are promised in the chat.
    assert "Менеджер перевірить його й зателефонує" in house.sender.texts[-1]


async def test_a_button_on_a_channel_without_buttons(house: House) -> None:
    house.model.calls("find_branch", city="Львів", branch="5")
    house.model.calls("propose_order", **PURCHASE)
    await house.ask(
        "Беру зелений. Олена Коваль, 067 111 22 33, Львів, 5", channel=Channel.INSTAGRAM
    )
    assert house.sender.sent[-1].buttons
