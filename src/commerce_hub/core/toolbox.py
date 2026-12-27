"""The tools that the assistant may use: their names, what they are for and what they take.

The descriptions are part of the prompt, and the prompt's version covers them.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from commerce_hub.contracts import HandoffReason, Payment

Sku = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Needed = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Arguments(BaseModel):
    # A model that invents an argument should hear about it, not be half understood.
    model_config = ConfigDict(extra="forbid", frozen=True)


class SearchProducts(Arguments):
    """Знайти товари за потребою клієнта. Повертає назви, артикули, ціни й наявність на цю мить."""

    query: Needed = Field(
        description="Що шукаємо, українською, наприклад: «двомісний намет літній»"
    )
    max_price: float | None = Field(
        description="Найвища ціна в гривнях, якщо клієнт її назвав, інакше null"
    )


class GetProduct(Arguments):
    """Усе про один товар: опис, характеристики, варіанти, ціна й наявність на цю мить."""

    sku: Sku = Field(description="Артикул з результатів пошуку, наприклад TENT-2-GR")


class SearchKnowledge(Arguments):
    """Знайти правила й поради магазину: доставка, оплата, повернення, гарантія, вибір, догляд."""

    # Not key words: the model's own missed sections that the customer's sentence had found.
    question: Needed = Field(
        description=(
            "Питання клієнта цілим реченням, близько до його слів, українською. "
            "Якщо річ, про яку мова, він назвав раніше, назви її"
        )
    )


class Item(Arguments):
    sku: Sku
    quantity: int = Field(ge=1, le=99, description="Скільки штук")


class CalculateGoods(Arguments):
    """Порахувати суму за товари. Суми бери лише звідси, сам не рахуй."""

    items: list[Item] = Field(min_length=1, max_length=20)


class CalculateOrder(CalculateGoods):
    """Порахувати суму за товари: міста для цього не треба. Якщо відомо, куди їх відправити,
    порахує й доставку: ціну, дату, хто платить, і скільки вийде разом. Суми бери лише звідси,
    сам не рахуй.
    """

    city_ref: Short | None = Field(description="ref міста з find_branch, або null")
    branch_ref: Short | None = Field(description="ref відділення з find_branch, або null")


class FindBranch(Arguments):
    """Знайти місто й відділення або поштомати Нової пошти. Повертає їхні ref."""

    city: Needed = Field(description="Назва міста українською, наприклад «Львів»")
    branch: Short = Field(description="Номер, вулиця або «поштомат на…». Порожньо, якщо невідомо")


class CheckOrder(Arguments):
    """Де замовлення. Потрібні і номер, і телефон, на який його оформлено. Чого бракує, спитай."""

    number: Needed = Field(description="Номер замовлення, наприклад S00042")
    phone: Needed = Field(description="Телефон, який назвав клієнт")


class Purchase(Arguments):
    """Показати клієнтові підсумок замовлення з кнопками «Підтвердити» і «Змінити».

    Викликай, коли відомо все: товари, отримувач, телефон, куди, спосіб оплати. Замовлення
    з'явиться, лише коли клієнт сам натисне кнопку.
    """

    items: list[Item] = Field(min_length=1, max_length=20)
    first_name: Needed = Field(description="Ім'я отримувача")
    last_name: Needed = Field(description="Прізвище отримувача")
    phone: Needed = Field(description="Телефон отримувача")
    payment: Payment = Field(
        description="cash_on_delivery: оплата при отриманні, prepaid: наперед за рахунком"
    )


class PurchaseToBranch(Purchase):
    __doc__ = Purchase.__doc__

    branch_ref: Needed = Field(description="ref відділення з find_branch")


class PurchaseToAddress(Purchase):
    __doc__ = Purchase.__doc__

    address: Needed = Field(description="Місто й відділення словами, як назвав клієнт")


class HandOff(Arguments):
    """Передати розмову людині. Після цього відповідає менеджер, а ти мовчиш.

    Скарга, брак, повернення чи обмін конкретної речі, зміна або скасування підтвердженого
    замовлення, прохання покликати людину, питання, на яке немає відповіді в магазину.
    """

    reason: Literal[
        HandoffReason.ASKED_FOR_PERSON,
        HandoffReason.COMPLAINT,
        HandoffReason.RETURN,
        HandoffReason.ORDER_CHANGE,
        HandoffReason.UNKNOWN_ANSWER,
    ]
    summary: Annotated[str, StringConstraints(min_length=1, max_length=600)] = Field(
        description="Для менеджера: що сталося, про яке замовлення, чого хоче клієнт"
    )


TOOLS: dict[str, type[Arguments]] = {
    "search_products": SearchProducts,
    "get_product": GetProduct,
    "search_knowledge": SearchKnowledge,
    "calculate_order": CalculateOrder,
    "find_branch": FindBranch,
    "order_status": CheckOrder,
    "propose_order": PurchaseToBranch,
    "handoff_to_operator": HandOff,
}
# Where the shop has no directory of branches, the address goes along as the customer wrote it.
TOOLS_WITHOUT_BRANCHES: dict[str, type[Arguments]] = {
    **{name: tool for name, tool in TOOLS.items() if name != "find_branch"},
    "calculate_order": CalculateGoods,
    "propose_order": PurchaseToAddress,
}

# Limits are checked here after the call. Providers refuse some of these words in a strict schema.
_NOT_IN_STRICT_SCHEMAS = frozenset(
    {"title", "default", "minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems"}
)


def description(tool: type[Arguments]) -> str:
    return " ".join((tool.__doc__ or "").split())


def schema(tool: type[Arguments]) -> dict[str, Any]:
    """JSON Schema in the subset that strict tools of Claude and OpenAI both take."""
    full = tool.model_json_schema()
    definitions = full.pop("$defs", {})
    full.pop("description", None)
    simplified = _simplify(full, definitions)
    if not isinstance(simplified, dict):
        raise TypeError("a schema is an object")
    return simplified


def _simplify(node: object, definitions: dict[str, Any]) -> object:
    if isinstance(node, list):
        return [_simplify(item, definitions) for item in node]
    if not isinstance(node, dict):
        return node
    if reference := node.get("$ref"):
        target = definitions[reference.rsplit("/", 1)[-1]]
        node = {**target, **{key: value for key, value in node.items() if key != "$ref"}}
    return {
        key: (
            {name: _simplify(item, definitions) for name, item in value.items()}
            if key == "properties"
            else _simplify(value, definitions)
        )
        for key, value in node.items()
        if key not in _NOT_IN_STRICT_SCHEMAS
    }
