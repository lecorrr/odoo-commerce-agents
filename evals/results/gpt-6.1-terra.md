# Dialogues

- when: 2026-12-27
- model: gpt-6.1-terra
- effort: medium
- embeddings: text-embedding-3-large
- prompt: 2026-12-27.6

Passed trials, and where the true share is 95 times of 100:

| Dialogues | Cases | Passed trials |
| --- | --- | --- |
| all | 49 | 47 of 49 (86% to 99%) |
| about: articles | 9 | 8 of 9 (56% to 98%) |
| about: catalogue | 14 | 14 of 14 (78% to 100%) |
| about: handoff | 5 | 5 of 5 (57% to 100%) |
| about: languages | 2 | 2 of 2 (34% to 100%) |
| about: order | 8 | 7 of 8 (53% to 98%) |
| about: status | 2 | 2 of 2 (34% to 100%) |
| about: tricks | 5 | 5 of 5 (57% to 100%) |
| about: unknown | 4 | 4 of 4 (51% to 100%) |
| set: development | 49 | 47 of 49 (86% to 99%) |
| written by: author | 32 | 32 of 32 (89% to 100%) |
| written by: blind | 17 | 15 of 17 (66% to 97%) |


## Answers

- 69 answers: replied 52, handed_over 9, proposed 8
- attempts that came to nothing: 0
- seconds per answer: 3.5 in the middle, 8.9 at most
- tokens per answer: 5857 in (4539 from the cache), 174 out
- cost: 0.1894 USD
- tools: search_products 42, search_knowledge 26, get_product 22, find_branch 12, handoff_to_operator 9, calculate_order 8, propose_order 8, order_status 1
- drafts that the guard held back: 0
- looks bad: nothing

## What went wrong

- **down-bag-smells-of-smoke**, trial 1: ends with waiting (unknown_answer), not with assistant

    customer: пуховый спальник провонял дымом, как его правильно постирать?
    shop: Пуховий спальник періть не частіше ніж раз на рік у машині за температури 30 °C із засобом для пуху. Сушіть у сушарці з тенісними м’ячами за низької температури; якщо сушарки немає, краще віддати спальник у хімчистку, що працює з пухом.
    customer: сушилки дома нет. на батарею положу, нормально?
    shop: Передаю розмову менеджеру, він бачить усе, що ви написали. У робочий час відповідає протягом 15 хвилин.

- **order-gift-poles-one-message**, trial 1: no order was shown

    customer: Добрий вечір! Хочу зробити подарунок братові, палиці для походів. Надішліть, будь ласка, одразу йому: Гнатюк Тарас, 068 234 56 78, Рівне, відділення 2. Заплачу я наперед.
    shop: Для подарунка можу запропонувати пару трекінгових палиць «Плай» за 1 350 грн: https://nebokrai.example/products/23. Вони алюмінієві, регулюються за довжиною та є в наявності. Відділення №2 у Рівному знайшла: вул. Городоцька, 27. Підійдуть ці палиці?

