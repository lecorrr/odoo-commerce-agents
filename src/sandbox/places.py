"""Cities and branches for the stand-in of Nova Poshta. The cities are real, the addresses are not.

Ukraine has dozens of villages called Іванівка, so there are three of them here too.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

_CITIES = (  # name, region, kind, branches, parcel lockers
    ("Київ", "Київська", "місто", 130, 170), ("Львів", "Львівська", "місто", 70, 80),
    ("Одеса", "Одеська", "місто", 60, 70), ("Дніпро", "Дніпропетровська", "місто", 60, 70),
    ("Харків", "Харківська", "місто", 60, 60), ("Запоріжжя", "Запорізька", "місто", 25, 30),
    ("Вінниця", "Вінницька", "місто", 25, 30), ("Кривий Ріг", "Дніпропетровська", "місто", 20, 20),
    ("Івано-Франківськ", "Івано-Франківська", "місто", 20, 25),
    ("Тернопіль", "Тернопільська", "місто", 18, 20), ("Чернівці", "Чернівецька", "місто", 18, 20),
    ("Хмельницький", "Хмельницька", "місто", 18, 20), ("Полтава", "Полтавська", "місто", 18, 20),
    ("Рівне", "Рівненська", "місто", 15, 20), ("Луцьк", "Волинська", "місто", 15, 20),
    ("Житомир", "Житомирська", "місто", 15, 20), ("Черкаси", "Черкаська", "місто", 15, 20),
    ("Миколаїв", "Миколаївська", "місто", 15, 15), ("Ужгород", "Закарпатська", "місто", 12, 12),
    ("Кропивницький", "Кіровоградська", "місто", 12, 15), ("Суми", "Сумська", "місто", 12, 12),
    ("Чернігів", "Чернігівська", "місто", 12, 15), ("Біла Церква", "Київська", "місто", 10, 10),
    ("Бровари", "Київська", "місто", 10, 12), ("Мукачево", "Закарпатська", "місто", 8, 8),
    ("Кам'янець-Подільський", "Хмельницька", "місто", 8, 8), ("Ірпінь", "Київська", "місто", 6, 8),
    ("Дрогобич", "Львівська", "місто", 5, 6), ("Стрий", "Львівська", "місто", 4, 5),
    ("Буча", "Київська", "місто", 4, 6), ("Коломия", "Івано-Франківська", "місто", 4, 5),
    ("Умань", "Черкаська", "місто", 4, 5), ("Калуш", "Івано-Франківська", "місто", 3, 3),
    ("Самбір", "Львівська", "місто", 3, 3), ("Хуст", "Закарпатська", "місто", 2, 3),
    ("Яремче", "Івано-Франківська", "місто", 1, 2), ("Рахів", "Закарпатська", "місто", 1, 1),
    ("Ворохта", "Івано-Франківська", "селище", 1, 0), ("Іванівка", "Одеська", "селище", 1, 0),
    ("Іванівка", "Тернопільська", "село", 1, 0), ("Іванівка", "Чернігівська", "село", 1, 0),
)  # fmt: skip
_STREETS = (
    "вул. Шевченка", "вул. Франка", "вул. Лесі Українки", "просп. Незалежності", "вул. Соборна",
    "вул. Київська", "вул. Грушевського", "вул. Зелена", "вул. Садова", "просп. Миру",
    "вул. Січових Стрільців", "вул. Сагайдачного", "вул. Хмельницького", "вул. Довженка",
    "вул. Городоцька", "вул. Набережна", "вул. Польова", "вул. Козацька", "вул. Мазепи",
    "вул. Стуса", "вул. Сковороди", "вул. Лисенка", "бульв. Героїв", "вул. Вокзальна",
)  # fmt: skip
FIRST_LOCKER = 20001
_LOCKER_LIMIT_KG = 20
_SMALL_BRANCH_LIMIT_KG = 30


@dataclass(frozen=True, slots=True)
class City:
    ref: str
    name: str
    region: str
    kind: str


@dataclass(frozen=True, slots=True)
class Branch:
    ref: str
    city: City
    number: str
    street: str
    is_locker: bool
    limit_kg: int  # 0 when there is none

    @property
    def name(self) -> str:
        if self.is_locker:
            return f'Поштомат "Нова Пошта" №{self.number}: {self.street}'
        limit = f" (до {self.limit_kg} кг)" if self.limit_kg else ""
        return f"Відділення №{self.number}{limit}: {self.street}"


def all_branches() -> list[Branch]:
    """The same ones every time, with the same ids."""
    return [branch for row in _CITIES for branch in _branches_of(*row)]


def _branches_of(
    name: str, region: str, kind: str, branches: int, lockers: int
) -> Iterator[Branch]:
    city = City(_ref("city", region, name), name, region, kind)
    numbers = [*range(1, branches + 1), *range(FIRST_LOCKER, FIRST_LOCKER + lockers)]
    for number in numbers:
        is_locker = number >= FIRST_LOCKER
        limit = _SMALL_BRANCH_LIMIT_KG if number % 3 == 2 else 0
        street = f"{_STREETS[number * 7 % len(_STREETS)]}, {number * 13 % 140 + 1}"
        yield Branch(
            ref=_ref("branch", region, name, str(number)),
            city=city,
            number=str(number),
            street=street,
            is_locker=is_locker,
            limit_kg=_LOCKER_LIMIT_KG if is_locker else limit,
        )


def _ref(*parts: str) -> str:
    return str(uuid5(NAMESPACE_URL, "/".join(("sandbox", *parts))))
