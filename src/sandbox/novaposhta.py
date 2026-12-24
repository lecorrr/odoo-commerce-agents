"""Nova Poshta: one address for everything, and HTTP 200 also for a refusal.

Takes what the module for Odoo sends and refuses what the real service would refuse: a branch in
another city, a phone in another form, a parcel too heavy for a locker. The prices are invented.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import APIRouter

from sandbox.places import Branch, City, all_branches

STATUSES = {
    "1": "Відправник самостійно створив цю накладну, але ще не надав до відправки",
    "3": "Номер не знайдено",
    "5": "Відправлення прямує до міста отримувача",
    "7": "Прибув на відділення",
    "8": "Прибув на відділення (завантажено в Поштомат)",
    "9": "Відправлення отримано",
    "103": "Відмова одержувача",
}
_FREE_STORAGE = timedelta(days=7)
_NEEDED_IN_WAYBILL = (
    "PayerType", "PaymentMethod", "DateTime", "CargoType", "Weight", "ServiceType", "SeatsAmount",
    "Description", "Cost", "CitySender", "Sender", "SenderAddress", "ContactSender",
    "SendersPhone", "CityRecipient", "Recipient", "RecipientAddress", "ContactRecipient",
    "RecipientsPhone",
)  # fmt: skip


class RefusedError(Exception):
    """Goes back in "errors"."""


@dataclass(slots=True)
class Parcel:
    ref: str
    number: str
    our_number: str
    recipient: str
    branch: Branch
    cost: int
    cash_on_delivery: str
    code: str = "1"
    arrived_on: date | None = None


class NovaPoshta:
    def __init__(self, now: Callable[[], datetime], numbers: Iterator[int]) -> None:
        self._now = now
        self._numbers = numbers
        self._branches = {branch.ref: branch for branch in all_branches()}
        self._cities = {branch.city.ref: branch.city for branch in self._branches.values()}
        self._people: dict[str, str] = {}
        self.parcels: dict[str, Parcel] = {}
        self._methods: dict[tuple[str, str], Callable[[Mapping[str, Any]], list[Any]]] = {
            ("Address", "getCities"): self._get_cities,
            ("Address", "getWarehouses"): self._get_warehouses,
            ("Counterparty", "getCounterparties"): lambda _: [
                {"Ref": "sender", "Description": "Небокрай", "CounterpartyType": "PrivatePerson"}
            ],
            ("Counterparty", "getCounterpartyContactPersons"): lambda _: [
                {"Ref": "sender-contact", "Description": "Склад Небокрай", "Phones": "380440000000"}
            ],
            ("Counterparty", "save"): self._save_recipient,
            ("InternetDocument", "getDocumentPrice"): self._get_price,
            ("InternetDocument", "getDocumentDeliveryDate"): self._get_arrival,
            ("InternetDocument", "getDocumentList"): lambda _: [
                {"Ref": p.ref, "IntDocNumber": p.number, "InfoRegClientBarcodes": p.our_number,
                 "CostOnSite": p.cost, "StateId": p.code}
                for p in self.parcels.values()
            ],
            ("InternetDocument", "save"): self._save_waybill,
            ("InternetDocument", "delete"): self._delete_waybill,
            ("TrackingDocument", "getStatusDocuments"): self._get_statuses,
        }  # fmt: skip

    def answer(self, body: Mapping[str, Any]) -> dict[str, Any]:
        method = self._methods.get((str(body.get("modelName")), str(body.get("calledMethod"))))
        try:
            if not body.get("apiKey"):
                raise RefusedError("API key is not specified")
            if method is None:
                raise RefusedError("Model or method is not found")
            data = method(body.get("methodProperties") or {})
        except RefusedError as error:
            return _envelope(success=False, data=[], errors=[str(error)])
        return _envelope(success=True, data=data, errors=[])

    def branches(self) -> Iterable[Branch]:
        return self._branches.values()

    def move(self, number: str, code: str) -> None:
        """What the post does with a parcel, on request."""
        parcel = self.parcels[number]
        if code not in STATUSES:
            raise KeyError(code)
        if code == "7" and parcel.branch.is_locker:
            code = "8"
        parcel.code = code
        if code in {"7", "8"}:
            parcel.arrived_on = self._now().date()

    # The directory

    def _get_cities(self, query: Mapping[str, Any]) -> list[Any]:
        return [
            {
                "Ref": city.ref,
                "Description": city.name,
                "AreaDescription": city.region,
                "SettlementTypeDescription": city.kind,
            }
            for city in _page(list(self._cities.values()), query)
        ]

    def _get_warehouses(self, query: Mapping[str, Any]) -> list[Any]:
        wanted = query.get("CityRef")
        found = [b for b in self._branches.values() if not wanted or b.city.ref == wanted]
        return [
            {
                "Ref": branch.ref,
                "Number": branch.number,
                "Description": branch.name,
                "ShortAddress": f"{branch.city.name}, {branch.street}",
                "CityRef": branch.city.ref,
                "CityDescription": branch.city.name,
                "PlaceMaxWeightAllowed": str(branch.limit_kg),
                "CategoryOfWarehouse": "Postomat" if branch.is_locker else "Branch",
            }
            for branch in _page(found, query)
        ]

    # Price and time

    def _get_price(self, query: Mapping[str, Any]) -> list[Any]:
        self._city(query, "CitySender")
        self._city(query, "CityRecipient")
        return [{"AssessedCost": query.get("Cost", "0"), "Cost": _price(_weight(query))}]

    def _get_arrival(self, query: Mapping[str, Any]) -> list[Any]:
        near = self._city(query, "CitySender").region == self._city(query, "CityRecipient").region
        arrives = self._now() + timedelta(days=1 if near else 2)
        date = {"date": f"{arrives:%Y-%m-%d} 00:00:00.000000", "timezone": "Europe/Kiev"}
        return [{"DeliveryDate": date}]

    # Waybills

    def _save_recipient(self, query: Mapping[str, Any]) -> list[Any]:
        for name in ("FirstName", "LastName", "Phone"):
            if not query.get(name):
                raise RefusedError(f"{name} is not specified")
        _check_phone(query["Phone"], "Phone")
        ref, contact = str(uuid4()), str(uuid4())
        self._people[ref] = f"{query['LastName']} {query['FirstName']}"
        self._people[contact] = self._people[ref]
        return [{"Ref": ref, "ContactPerson": {"success": True, "data": [{"Ref": contact}]}}]

    def _save_waybill(self, query: Mapping[str, Any]) -> list[Any]:
        for name in _NEEDED_IN_WAYBILL:
            if not query.get(name):
                raise RefusedError(f"{name} is not specified")
        _check_phone(query["RecipientsPhone"], "RecipientsPhone")
        self._branch(query, "SenderAddress", "CitySender")
        branch = self._branch(query, "RecipientAddress", "CityRecipient")
        if query["Recipient"] not in self._people or query["ContactRecipient"] not in self._people:
            raise RefusedError("Recipient is incorrect")
        if branch.is_locker != str(query["ServiceType"]).endswith("Postomat"):
            raise RefusedError("ServiceType does not match RecipientAddress")
        weight = _weight(query)
        if branch.limit_kg and weight > branch.limit_kg:
            raise RefusedError(f"Weight is more than {branch.limit_kg} kg for this address")
        parcel = Parcel(
            ref=str(uuid4()),
            number=f"2045{next(self._numbers):010d}",
            our_number=str(query.get("InfoRegClientBarcodes", "")),
            recipient=self._people[query["Recipient"]],
            branch=branch,
            cost=_price(weight),
            cash_on_delivery=str(query.get("AfterpaymentOnGoodsCost", "")),
        )
        self.parcels[parcel.number] = parcel
        arrives = self._now() + timedelta(days=2)
        return [
            {
                "Ref": parcel.ref,
                "CostOnSite": parcel.cost,
                "EstimatedDeliveryDate": f"{arrives:%d.%m.%Y}",
                "IntDocNumber": parcel.number,
                "TypeDocument": "InternetDocument",
            }
        ]

    def _delete_waybill(self, query: Mapping[str, Any]) -> list[Any]:
        ref = query.get("DocumentRefs")
        for number, parcel in self.parcels.items():
            if parcel.ref == ref and parcel.code == "1":
                del self.parcels[number]
                return [{"Ref": ref}]
        raise RefusedError("Document is not found or is already on its way")

    def _get_statuses(self, query: Mapping[str, Any]) -> list[Any]:
        documents = query.get("Documents") or []
        if len(documents) > 100:
            raise RefusedError("Too many documents")
        return [self._status(str(document.get("DocumentNumber"))) for document in documents]

    def _status(self, number: str) -> dict[str, Any]:
        parcel = self.parcels.get(number)
        if parcel is None:
            return {"Number": number, "StatusCode": "3", "Status": STATUSES["3"]}
        keeping = parcel.arrived_on and parcel.arrived_on + _FREE_STORAGE
        return {
            "Number": number,
            "StatusCode": parcel.code,
            "Status": STATUSES[parcel.code],
            "WarehouseRecipient": parcel.branch.name,
            "CityRecipient": parcel.branch.city.name,
            "DatePayedKeeping": f"{keeping:%Y-%m-%d} 00:00:00" if keeping else "",
        }

    def _city(self, query: Mapping[str, Any], name: str) -> City:
        city = self._cities.get(str(query.get(name)))
        if city is None:
            raise RefusedError(f"{name} is incorrect")
        return city

    def _branch(self, query: Mapping[str, Any], name: str, city: str) -> Branch:
        branch = self._branches.get(str(query.get(name)))
        if branch is None or branch.city != self._city(query, city):
            raise RefusedError(f"{name} is incorrect")
        return branch


def routes(post: NovaPoshta) -> APIRouter:
    router = APIRouter()

    @router.post("/novaposhta/v2.0/json/")
    async def answer(body: dict[str, Any]) -> dict[str, Any]:
        return post.answer(body)

    return router


def _envelope(*, success: bool, data: list[Any], errors: list[str]) -> dict[str, Any]:
    return {
        "success": success,
        "data": data,
        "errors": errors,
        "warnings": [],
        "info": {"totalCount": len(data)},
        "errorCodes": [],
    }


def _page[Row](rows: list[Row], query: Mapping[str, Any]) -> list[Row]:
    page, limit = int(query.get("Page") or 1), min(int(query.get("Limit") or 500), 500)
    return rows[(page - 1) * limit : page * limit]


def _weight(query: Mapping[str, Any]) -> float:
    try:
        weight = float(query["Weight"])
    except (KeyError, ValueError) as error:
        raise RefusedError("Weight is incorrect") from error
    if weight <= 0:
        raise RefusedError("Weight is incorrect")
    return weight


def _price(weight: float) -> int:
    return next(
        price for limit, price in ((2, 80), (10, 120), (30, 180), (1000, 400)) if weight <= limit
    )


def _check_phone(phone: object, name: str) -> None:
    text = str(phone)
    if len(text) != 12 or not text.isdigit() or not text.startswith("380"):
        raise RefusedError(f"{name} is incorrect")
