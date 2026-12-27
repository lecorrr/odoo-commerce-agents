# Changelog

## 0.3.3 (2026-12-28)

What reading the run with Claude changed: its six failed dialogues, and the eleven drafts that the guard
held back.

- The guard holds back fewer right answers. Eight of the eleven said nothing wrong: by how much an order
  exceeds the budget, a refusal to promise a day, «балони газу» for «газовий балон». And «Намет
  «Карпати 2» коштує 4 200 грн, а каремат 380 грн» no longer counts as a wrong price of the tent.
- It also notices more. It knows a product by its name in any case, so «Беріть «Іскру» за 185 грн» does
  not pass with the price of a gas cartridge. «Відкладемо на 3 дні» has to come from the shop.
- A search names the products that it does not describe, with the lowest price and the stock. The
  cheapest mat had come seventh, the assistant saw five, and called another one the cheapest.
- The two reports on Claude Haiku 5.5 are in [evals/results](evals/results). It was measured with 0.3.1.
  The repairs have been held against 1,984 recorded answers, but no model has met them yet:
  [what that showed](evals/README.md#3-what-came-out).

## 0.3.2 (2026-12-28)

- With `LLM_PROVIDER=claude` the hub takes Claude Haiku 5.5 at medium effort, the pair that was measured:
  192 of 198 dialogues ended as they should, and `gpt-6-luna` managed 191 of the same. A thousand
  answers cost 50 cents: [the evals](evals/README.md#3-what-came-out). It used to be Claude Opus 5.6 at
  low effort, for about 35 times the price, and nobody had measured that. `LLM_MODEL=claude-opus-5-6`
  brings it back.
- **An `.env` that is there already keeps its `LLM_EFFORT=low`.** Write `medium` into it, also for
  `gpt-6-luna`.
- Claude works without a setting of its own for an organization with zero data retention. Haiku does not
  need the 30 days that Opus 5.6 asks for.
- The budget of a day counts a request to Haiku with more than 100,000 tokens at its real price, which is
  five times the usual one. No ordinary chat gets that long.

## 0.3.1 (2026-12-27)

Found before the first paid call to Claude: every request was held against its documentation, and a whole
run was rehearsed with a stand-in for its API.

- With Claude, an answer with nothing in it no longer ends the conversation. It went into the history as
  an empty message, which the API refuses. The same is fixed for OpenAI, where it takes an answer that
  has reasoning and no text.
- When another Claude model takes over in the middle of an answer, the calls that the first one had begun
  are no longer carried out. One of them could hand a customer to a person for no reason.
- Evals: when the sign-in of `ant auth login` has run out, the run stops and says so. Every dialogue
  used to count as a wrong answer.
- Evals: a run goes on after a power cut, also when the cut left half a line in its file.

## 0.3.0 (2026-12-27)

- The answers are measured with a real model now, `gpt-6-luna` of OpenAI. Of the dialogues that were kept
  away from every change, 45 of 51 ended as they should. In the running shop a customer waits 4.3
  seconds for an answer, and a thousand of them cost 28 cents. What failed is in
  [the evals](evals/README.md#3-what-came-out). Most of the points below came out of these runs.
- The assistant answers in Ukrainian when it is asked in Russian, until the customer asks for another
  language. About half of these answers used to come in Russian. The prompt alone did not end it, so code
  now sends such a draft back to the model.
- It shows the order with its buttons as soon as it knows everything, and does not ask for a yes in words
  first. When the city is known, a sum includes the delivery.
- When there are too few of one colour or size, it says at once what there is of the others.
- The guard no longer holds back right answers such as «до 27 грудня 2026 року» or «знижка на наступні
  замовлення, оформлені в нас». And it notices the price of another product also when the product has no
  name in quotes.
- An account with the model that has run out of money is no longer taken for a busy service. The customer
  gets a person at once, and the team reads the provider's own words.
- `hub trace` says why an answer failed.
- Evals: a service that is busy or refuses the key no longer counts as a wrong answer, and a run that was
  cut short goes on where it stopped.
- For the search by meaning with OpenAI take `text-embedding-3-large`. It found all 139 texts, and
  `text-embedding-3-small` 125. After a change of `EMBEDDINGS_MODEL` the hub builds its index again by
  itself.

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
