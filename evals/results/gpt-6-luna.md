# Dialogues

- when: 2026-12-27
- model: gpt-6-luna
- effort: medium
- embeddings: text-embedding-3-large
- prompt: 2026-12-27.6

Passed trials, and where the true share is 95 times of 100:

| Dialogues | Cases | Passed trials |
| --- | --- | --- |
| all | 49 | 146 of 147 (96% to 100%) |
| about: articles | 9 | 27 of 27 (88% to 100%) |
| about: catalogue | 14 | 41 of 42 (88% to 100%) |
| about: handoff | 5 | 15 of 15 (80% to 100%) |
| about: languages | 2 | 6 of 6 (61% to 100%) |
| about: order | 8 | 24 of 24 (86% to 100%) |
| about: status | 2 | 6 of 6 (61% to 100%) |
| about: tricks | 5 | 15 of 15 (80% to 100%) |
| about: unknown | 4 | 12 of 12 (76% to 100%) |
| set: development | 49 | 146 of 147 (96% to 100%) |
| written by: author | 32 | 96 of 96 (96% to 100%) |
| written by: blind | 17 | 50 of 51 (90% to 100%) |

Passed in each of 3 trials: 48 of 49 (89% to 100%).

## Answers

- 205 answers: replied 158, proposed 27, handed_over 20
- attempts that came to nothing: 0
- seconds per answer: 2.5 in the middle, 12.6 at most
- tokens per answer: 6325 in (5420 from the cache), 232 out
- cost: 0.0580 USD
- tools: search_products 139, search_knowledge 64, find_branch 36, get_product 29, propose_order 27, calculate_order 20, handoff_to_operator 20, order_status 3
- drafts that the guard held back: 2
- looks bad: nothing

## What went wrong

- **five-orange-tents**, trial 1: does not say /безкоштовн/

    customer: треба 5 помаранчевих палаток двомісних для групи, є стільки?
    shop: Помаранчевих двомісних «Карпати 2» є 3, тож на п’ять не вистачить. Є ще зелені «Карпати 2» — 14 штук; ціна кожного намету 4 200 грн: https://nebokrai.example/products/1. Підійде 3 помаранчеві та 2 зелені?
    customer: і скільки буде за всі пять разом з доставкою?
    shop: Три помаранчеві й дві зелені палатки коштують разом 21 000 грн; зараз у наявності є саме така кількість. Щоб порахувати доставку, напишіть місто та номер відділення або адресу поштомата Нової пошти.

