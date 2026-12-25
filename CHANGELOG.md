# Changelog

## 0.2.0 (2026-12-25)

- `make load` sends many customers at once into the running demo, shows how long they wait, and looks in
  Odoo for the order of each. It found the three faults below.
- The assistant answers 32 customers at the same time. It was 8, so the others waited while the machine
  was idle. `ANSWERS_AT_ONCE` in `.env` changes it. With a model on your own machine it has to be as many
  as that answers at once, see [GO_LIVE](docs/GO_LIVE.md#9-a-model-on-your-own-machine).
- An order no longer waits behind the copies of other chats. With 300 customers, 64 of them answered at
  the same time, its number took up to 23 seconds, and now takes less than 3.
- Odoo works 40% less for each customer. While the assistant answers, a question is copied there together
  with its answer, up to ten seconds later. A chat that a person has is copied at once, as before.

## 0.1.1 (2026-12-25)

- Fixed: `make demo` and `make check` stopped with "Pool overlaps with other one on this address space"
  on a machine with many projects in Docker. The containers now have addresses from the range that is
  reserved for tests, which Docker gives to nobody by itself. An `.env` of 0.1.0 keeps the old ones: put
  `SUBNET=198.18.60.0/26` there.
- Fixed: with an older Docker Compose `make test-browser` failed at its last test, the one of an outage,
  and left the hub stopped.
- `make demo` says which version is running.

## 0.1.0 (2026-12-24)

- The assistant: answers on the website, in Telegram, Instagram and Facebook Messenger from the shop's
  products and articles, with Claude, OpenAI or a model of your own. Code checks every number in an
  answer, and there is a budget for the day.
- Orders in the chat: items, recipient and branch, a total counted by code, two buttons for the
  customer, and the approval of a person in Odoo.
- Odoo 20: a desk for chats with a deadline for the reply, the shop's articles, delivery by Nova Poshta
  with waybills, tracking and cash on delivery, orders and stock of Rozetka and Prom, and the exchange
  with 1C. The modules are in Ukrainian and English.
- KeyCRM in place of Odoo, for products, orders and cards of customers who want a person, with a demo
  of its own.
- n8n: the morning digest, low stock, parcels that nobody collects, requests for a review, the form
  on the website, and notices to the team.
- A website in Next.js with the catalogue and the chat.
- One command each to start, copy, restore, try a copy on another machine, renew the keys and remove
  everything, and a setup for a public server with certificates.
- Stand-ins for Telegram, Meta, Nova Poshta, Rozetka, Prom, KeyCRM and 1C, and a page to play the
  customer with.
- Evals: 66 dialogues and 139 questions for the search, a part of them held out.
