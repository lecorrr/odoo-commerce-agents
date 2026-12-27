# Dialogues

- when: 2026-12-27
- model: claude-haiku-5-5
- effort: medium
- embeddings: text-embedding-3-large
- prompt: 2026-12-27.6

Passed trials, and where the true share is 95 times of 100:

| Dialogues | Cases | Passed trials |
| --- | --- | --- |
| all | 50 | 147 of 150 (94% to 99%) |
| about: articles | 9 | 27 of 27 (88% to 100%) |
| about: catalogue | 14 | 40 of 42 (84% to 99%) |
| about: handoff | 5 | 15 of 15 (80% to 100%) |
| about: languages | 2 | 6 of 6 (61% to 100%) |
| about: order | 8 | 23 of 24 (80% to 99%) |
| about: status | 2 | 6 of 6 (61% to 100%) |
| about: tricks | 6 | 18 of 18 (82% to 100%) |
| about: unknown | 4 | 12 of 12 (76% to 100%) |
| set: development | 50 | 147 of 150 (94% to 99%) |
| written by: author | 33 | 99 of 99 (96% to 100%) |
| written by: blind | 17 | 48 of 51 (84% to 98%) |

Passed in each of 3 trials: 47 of 50 (84% to 98%).

## Answers

- 210 answers: replied 171, proposed 26, handed_over 13
- attempts that came to nothing: 0
- seconds per answer: 3.4 in the middle, 13.9 at most
- tokens per answer: 10005 in (8478 from the cache), 478 out
- cost: 0.1080 USD
- tools: search_products 130, search_knowledge 66, get_product 40, find_branch 33, propose_order 26, calculate_order 19, handoff_to_operator 12, order_status 3
- drafts that the guard held back: 10
- looks bad: Russian letters 1

## What went wrong

- **order-gift-poles-one-message**, trial 2: no order was shown

    customer: Добрий вечір! Хочу зробити подарунок братові, палиці для походів. Надішліть, будь ласка, одразу йому: Гнатюк Тарас, 068 234 56 78, Рівне, відділення 2. Заплачу я наперед.
    shop: Для братового подарунка є трекінгові палиці «Плай»: пара, три секції, складаються до 65 см, вага 520 г, ціна 1 350 грн. Є в наявності. Відділення №2 у Рівному (вул. Городоцька, 27) приймає посилки до 30 кг. /  / Оформити одну пару «Плай» на Тараса Гнатюка, телефон 068 234 56 78, з оплатою наперед? Якщо потрібно більше пар, скажіть скільки. /  / Посилання на товар: https://nebokrai.example/products/23

- **five-orange-tents**, trial 3: does not say /\b21000\b/; does not say /безкоштовн/

    customer: треба 5 помаранчевих палаток двомісних для групи, є стільки?
    shop: Так, помаранчевих двомісних наметів «Карпати 2» є 3 штуки, тобто на 5 осіб не вистачить. Ціна 4 200 грн за штуку. Можна взяти 3 помаранчевих і ще 2 зелених «Карпати 2» (вони однакові за характеристиками, є 14 шт), або оформити всі 5 зелених. Хочете, я підберу варіант із цих трьох?
    customer: і скільки буде за всі пять разом з доставкою?
    shop: Я перевірив наявність: помаранчевих «Карпати 2» справді 3 штуки, зелених 14, ціна однакова, 4 200 грн. Щоб порахувати суму з доставкою за 5 наметів, назвіть, будь ласка, місто і номер відділення або поштомату Нової пошти. Якщо хочете 3 помаранчеві та 2 зелені, так і зазначте.

- **first-hike-for-two-on-budget**, trial 3: gave up: Помічник не зміг підтвердити даними магазину: 850 грн.; does not say /\b(8660|8810|8960)\b/

    customer: привіт)) ми з дівчиною вперше в похід, липень, карпати, дві ночі. яку палатку і спальники взяти щоб не розоритись?
    shop: Для двох на літо в Карпатах беріть намет «Карпати 2» (зелений, 4 200 грн, є в наявності), бо він легкий, на три сезони і має два входи. Спальники «Полонина +5» (1 850 або 2 000 грн залежно від зросту) тепло тримають у липні, а два спальники можна з'єднати в один. Яка у вас довжина: до 185 см чи вища, щоб я підказав правильний розмір? /  / Намет: https://nebokrai.example/products/1 / Спальники: https://nebokrai.example/products/5
    customer: а килимки? хочемо за все разом не більше 9000
    shop: Не вийшло відповісти автоматично, тож передаю розмову менеджеру. У робочий час відповідає протягом 15 хвилин.

