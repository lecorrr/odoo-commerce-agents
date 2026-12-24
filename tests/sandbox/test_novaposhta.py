"""The stand-in of Nova Poshta takes and refuses what the real one does."""

from datetime import UTC, datetime
from itertools import count
from typing import Any

import pytest

from sandbox.novaposhta import NovaPoshta

NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


@pytest.fixture
def post() -> NovaPoshta:
    return NovaPoshta(lambda: NOW, count(1))


def ask(post: NovaPoshta, model: str, method: str, **properties: Any) -> dict[str, Any]:
    body = {"apiKey": "key", "modelName": model, "calledMethod": method}
    return post.answer({**body, "methodProperties": properties})


def place(post: NovaPoshta, city: str, number: str) -> dict[str, Any]:
    branch = next(b for b in post.branches() if (b.city.name, b.number) == (city, number))
    return {"city": branch.city.ref, "branch": branch.ref}


def waybill(post: NovaPoshta, to: dict[str, Any], **changes: Any) -> dict[str, Any]:
    kyiv = place(post, "Київ", "1")
    recipient = ask(post, "Counterparty", "save", FirstName="Олена", LastName="Коваленко",
                    Phone="380670000001")["data"][0]  # fmt: skip
    return ask(
        post, "InternetDocument", "save",
        **{
            "PayerType": "Recipient", "PaymentMethod": "Cash", "DateTime": "24.12.2026",
            "CargoType": "Parcel", "Weight": "2.40", "ServiceType": "WarehouseWarehouse",
            "SeatsAmount": "1", "Description": "Товари", "Cost": "4200", "Sender": "sender",
            "CitySender": kyiv["city"], "SenderAddress": kyiv["branch"],
            "ContactSender": "sender-contact", "SendersPhone": "380440000000",
            "CityRecipient": to["city"], "RecipientAddress": to["branch"],
            "Recipient": recipient["Ref"], "RecipientsPhone": "380670000001",
            "ContactRecipient": recipient["ContactPerson"]["data"][0]["Ref"],
            "InfoRegClientBarcodes": "WH/OUT/00001", **changes,
        },
    )  # fmt: skip


def test_the_directory_comes_in_pages(post: NovaPoshta) -> None:
    first = ask(post, "Address", "getWarehouses", Page="1", Limit="500")["data"]
    second = ask(post, "Address", "getWarehouses", Page="2", Limit="500")["data"]
    assert len(first) == 500
    assert {row["Ref"] for row in first}.isdisjoint(row["Ref"] for row in second)


def test_a_parcel_from_the_waybill_to_the_customer(post: NovaPoshta) -> None:
    number = waybill(post, place(post, "Львів", "5"))["data"][0]["IntDocNumber"]

    def status() -> dict[str, Any]:
        found: dict[str, Any] = ask(post, "TrackingDocument", "getStatusDocuments",
                                    Documents=[{"DocumentNumber": number}])["data"][0]  # fmt: skip
        return found

    assert (status()["StatusCode"], status()["DatePayedKeeping"]) == ("1", "")
    post.move(number, "7")
    assert (status()["StatusCode"], status()["DatePayedKeeping"]) == ("7", "2026-12-31 00:00:00")
    found = ask(post, "InternetDocument", "getDocumentList")["data"]
    assert [row["InfoRegClientBarcodes"] for row in found] == ["WH/OUT/00001"]


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"RecipientsPhone": "+380670000001"}, "RecipientsPhone"),
        ({"Weight": "31.00"}, "more than 30 kg"),
        ({"Weight": "0"}, "Weight"),
        ({"RecipientAddress": "nowhere"}, "RecipientAddress"),
        ({"ServiceType": "WarehousePostomat"}, "ServiceType"),
        ({"Recipient": "nobody"}, "Recipient"),
        ({"Description": ""}, "Description is not specified"),
    ],
)
def test_a_wrong_waybill_is_refused(post: NovaPoshta, changes: dict[str, str], error: str) -> None:
    answer = waybill(post, place(post, "Львів", "5"), **changes)
    assert answer["success"] is False
    assert error in answer["errors"][0]


def test_a_branch_of_another_city_is_refused(post: NovaPoshta) -> None:
    mixed = {
        "city": place(post, "Львів", "1")["city"],
        "branch": place(post, "Одеса", "1")["branch"],
    }
    assert waybill(post, mixed)["errors"] == ["RecipientAddress is incorrect"]


def test_an_unknown_number_and_a_missing_key(post: NovaPoshta) -> None:
    documents = [{"DocumentNumber": "20450000009999"}]
    found = ask(post, "TrackingDocument", "getStatusDocuments", Documents=documents)
    assert found["data"][0]["StatusCode"] == "3"
    assert post.answer({"modelName": "Address", "calledMethod": "getCities"})["success"] is False
