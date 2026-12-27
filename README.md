# odoo-commerce-agents

[![ci](https://github.com/lecorrr/odoo-commerce-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/lecorrr/odoo-commerce-agents/actions/workflows/ci.yml)

[Українською](README.uk.md)

An AI assistant that sells and helps for a Ukrainian online shop, and the automation behind it. It
answers customers on the website, in Telegram, Instagram and Facebook Messenger from the shop's own
data, and puts their orders together. People approve the orders in Odoo, which sends the parcels with
Nova Poshta. Orders from Rozetka and Prom and the exchange with 1C go through the same Odoo, and n8n
does what has to happen by the clock. The shop, Nebokrai, is invented: 28 pieces of camping gear, ten
articles with its rules, and stand-ins for every service that needs an account.

```mermaid
flowchart LR
  customer(("Customers")) <--> web
  customer <--> messengers["Telegram, Instagram,<br/>Facebook Messenger"] <--> hub
  customer <--> markets["Rozetka, Prom"] <--> hub
  onec["1C"] <--> hub
  subgraph server["One server"]
    web["Website with a chat<br/>Next.js"] <--> hub["The hub<br/>FastAPI and a worker"]
    hub <--> db[("PostgreSQL: conversations,<br/>queue, search by words<br/>and meaning")]
    hub <--> odoo["Odoo 20<br/>and five modules"]
    n8n["n8n<br/>seven workflows"] <--> odoo
    n8n -- "reminders" --> hub
    web -- "a form" --> n8n
  end
  hub <--> model["Claude, OpenAI<br/>or a model of your own"]
  odoo <--> post["Nova Poshta"]
  odoo <--> team(("The shop's<br/>people"))
  hub -- "what needs them" --> n8n -- "Telegram" --> team
```

## What it does

| When | What happens |
|---|---|
| A customer asks something | The assistant searches the shop's products and articles, asks Odoo for the price and the stock at that moment, and answers in two or three sentences. What the shop's data does not say, it does not say either, and offers a person |
| It gets a number wrong | Code reads every answer before the customer does. A price, a term, a code, a link or a phone number that came from nowhere sends the answer back to the model, and the second time a person gets the chat |
| A customer wants to order | The assistant collects the items, the name, the phone and the branch of Nova Poshta. Code counts the total and shows it with two buttons. Only the customer's own «Підтвердити» makes the order, and only a person in Odoo approves it |
| They want a person, complain, or ask for something unknown | The chat waits in Odoo with a summary. Somebody answers there, and the customer reads it where they wrote. If nobody does within 15 working minutes, the team hears about it in Telegram |
| An order is sent | Odoo makes the waybill and follows the parcel. The customer gets its number in the chat, hears when it has arrived, and is reminded when they do not collect it |
| An order comes from Rozetka or Prom | It is in Odoo within a minute, with the stock reserved. If something in it is odd, it waits for a person, and the team hears of it in Telegram. The marketplace hears that it was accepted, and later the number of the parcel. Prices and stock go there by themselves |
| 1C keeps the books | It sends products, prices and stock over its standard exchange with a website, and takes the orders back |
| The clock strikes | n8n writes the morning's numbers to the team, lists what runs out within a week, reminds of parcels that nobody collects, and asks for a review a week after a parcel was collected |
| Odoo, the model or a messenger is away | Work waits in a queue and goes on by itself. Customers still get answers about delivery or returns, and questions that need the missing part go to a person |
| The shop has KeyCRM and no Odoo | The same assistant takes products, prices and stock from there, and leaves orders and cards for the managers |

A customer chooses a tent on the website and orders it. The answers are those of `gpt-6-luna`:

![The website with the chat: a question about a tent, the answer, and the order with two buttons](docs/images/chat.png)

The same shop from the other side. A chat that was handed over, in Odoo, with the assistant's summary
and the place to answer:

![A chat in Odoo: the summary, the conversation and the field for the reply](docs/images/desk.png)

## See it work

You need Docker with 4 GB of free memory and 10 GB of disk, and no accounts:

```bash
make demo
```

The first time it downloads and builds for some minutes. Then it prints four addresses with their
passwords: the website, Odoo, n8n, and the sandbox. The sandbox is a page that plays everything
outside: the customer's phone with Telegram and Instagram, the marketplaces, and the road of a parcel.

A way through all of it:

1. In the sandbox write to the shop in Telegram: `Який намет узяти на двох?`
2. Order it: `беру TENT-K2-GRN, Олена Коваль 0671234567, Львів, відділення 5, при отриманні`, and
   press «Підтвердити».
3. In Odoo open «Помічник → Замовлення на перевірку», approve the order and validate its delivery. The
   number of the parcel comes to the chat.
4. In the sandbox move the parcel along and see what the customer reads.
5. Write `покличте менеджера`, and answer from Odoo.

`make demo-keycrm` turns it into a shop that has KeyCRM and no Odoo: orders appear on the page of the
sandbox, and so does a card for each customer who wants a person. `make demo` turns it back.

Without a key the answers come from a stand-in that knows a few phrases and understands nothing. For a
real model change these lines in `.env` and run `make up`. With exactly these settings the answers were
[measured](evals/README.md#3-what-came-out):

```
LLM_PROVIDER=openai
LLM_MODEL=gpt-6-luna
LLM_EFFORT=medium
OPENAI_API_KEY=<your key>
EMBEDDINGS_BASE_URL=https://api.openai.com/v1
EMBEDDINGS_MODEL=text-embedding-3-large
EMBEDDINGS_API_KEY=<the same key>
```

For Claude two are enough, `LLM_PROVIDER=claude` and `ANTHROPIC_API_KEY`, and the hub takes Claude Haiku
5.5. Claude has no embeddings, so the search then goes by words only and finds much less. With the last
three lines above, which is how it was measured, Haiku answers as well as `gpt-6-luna`. A small model on
[your own machine](docs/GO_LIVE.md#9-a-model-on-your-own-machine) can stand in for those three.
`make down` stops the shop, and `make purge` removes everything it took from the disk.

## How it is checked

| Part | Checked against |
|---|---|
| The Odoo modules | A real Odoo 20: 139 tests, each module on a database of its own |
| The hub | A real PostgreSQL 18: over 1,000 tests of the rules, the queue, the adapters and the services, which run 97% of the code and its branches |
| The whole shop | The running containers, 110 tests: from a message to a delivered parcel, orders from both marketplaces, an exchange with 1C, every call between the hub and Odoo, on the real Odoo and on its stand-in, and which addresses the internet reaches |
| n8n | A real n8n 2.50 runs every workflow against the real Odoo |
| The website | A real Chromium, as a computer and as a phone: the chat, an order, an answer from Odoo, an outage, and the rules of accessibility |
| Telegram, Meta, Nova Poshta, Rozetka, Prom, KeyCRM and 1C | Stand-ins written from the published documentation, over real HTTP. They refuse, throttle and lose answers on purpose. **Not run on real accounts yet**: [ARCHITECTURE.md](ARCHITECTURE.md#what-is-assumed) lists what was assumed |
| The answers | 99 questions to the search and 66 whole dialogues with a real model, `gpt-6-luna` of OpenAI. The right article reaches it for all 99. The 17 dialogues that were kept away from every change were played three times each, and 45 of the 51 ended as they should: 88%, and the true share lies between 77% and 94%. No invented price, term or promise reached a customer. In the running shop a customer waits 4.3 seconds for an answer, 1.5 of them in case they want to add something, and a thousand answers cost 28 cents. Claude Haiku 5.5 did as well in the same dialogues, for 50 cents: [evals](evals/README.md#3-what-came-out) |
| Backups, upgrades and outages | Done with the running shop and timed: [backups](docs/runbooks/backup.md), [upgrades and the way back](docs/runbooks/upgrade.md), [when something is wrong](docs/runbooks/trouble.md) |

How many customers it serves at once is [measured too](#how-many-customers-at-once).

To change it you need [uv](https://docs.astral.sh/uv/), Node 22 and pnpm (`corepack enable`) too. After
`make install`, `make check` runs formatting, lint, import rules, strict types, the tests and a
coverage floor for the hub and for the website. CI does the same, tests the Odoo modules, starts the
whole shop, and sets up a copy of it from a backup.

## How many customers at once

`make load` sends 50, then 100, then 200 customers into the running demo, all through the website. Each
opens two pages, asks about the goods, orders, says yes and asks where the order is, and when one
leaves, the next one comes. For this time the answers come from the stand-in for the model, which
takes two seconds for each step, as a real one may. At the end the test looks in Odoo for every order.

```
             an answer of the assistant                 the order is       a page
customers   number  half within  95 % within  longest   in Odoo, 95 %     95 %
       50      159        5.7 s        6.0 s    6.1 s          0.1 s   0.02 s
      100      317        5.6 s        5.8 s    6.0 s          0.1 s   0.02 s
      200      488       13.9 s       15.6 s   16.7 s          0.1 s   0.01 s

All 2396 messages were answered. 599 orders are in Odoo, each once.
```

- An answer cannot take less than 5.5 seconds here: two steps of the model, and a second and a half in
  which the customer may write more.
- The assistant answers 32 customers at the same time, so with 200 some wait for their turn.
  `ANSWERS_AT_ONCE` changes that. How far it may go is up to the account with the model.

With `ANSWERS_AT_ONCE=64 make load CUSTOMERS="200 300"` the 200 no longer wait for a turn:

```
             an answer of the assistant                 the order is       a page
customers   number  half within  95 % within  longest   in Odoo, 95 %     95 %
      200      649        5.6 s        5.7 s    6.0 s          0.1 s   0.02 s
      300      855        8.7 s        9.7 s   10.1 s          0.1 s   0.02 s

All 3724 messages were answered. 931 orders are in Odoo, each once.
```

This was a desktop with a Ryzen 9 7900X3D and 30 GB of memory, which played the customers as well. The
300 did not reach its limit: 64 answers with four seconds of the model in each make 16 a second, and
that is about what they got. A virtual machine with 4 processors at 2.1 GHz and 16 GB did the first
table in nearly the same time. With 64 it needed 7.6 seconds for 95% of the answers to the 200, and
with 300 Odoo, which is one process, fell behind.

The test says nothing about how good the answers of a model are, and little about its speed. For the
four seconds that the stand-in takes for an answer, `gpt-6-luna` needed 2.6 as a rule, and 5.7 for the
slowest of twenty. The test takes six minutes, and Ctrl+C ends it with what it has measured so far. It
removes its orders from Odoo and leaves its chats there, closed.

## Layout

| Path | What is there |
|---|---|
| `src/commerce_hub/` | The hub: `core` (rules, no I/O), `adapters` (one file per outside system), `store` (PostgreSQL), `services`, `api`, and the assistant's `prompts` |
| `odoo/addons/` | Five modules for Odoo: the desk for chats and the shop's articles, delivery by Nova Poshta, the marketplaces, 1C, and the link to the hub |
| `n8n/` | Seven workflows, written by a script from readable parts |
| `web/` | The website with the chat |
| `src/sandbox/`, `demo/`, `knowledge/` | The stand-ins, the invented shop, and its articles |
| `evals/` | Dialogues and questions that [measure the answers](evals/README.md), and the results |
| `docs/` | [Going live](docs/GO_LIVE.md) step by step, the runbooks, and [a guide for the managers](docs/uk/managers.md) in Ukrainian |

[ARCHITECTURE.md](ARCHITECTURE.md) explains the decisions, the threat model and how to extend it.

## What is left

- The first day on real accounts. [Going live](docs/GO_LIVE.md) says what each service asks for and in
  which order to connect them.
- Photos and voice messages. The assistant asks the customer to say it in words, and in Odoo the
  manager reads only that there was one.
- Labels for parcels. They are printed in Nova Poshta's own account, by the number of the waybill.

MIT licence; the Odoo modules are under LGPL-3, as Odoo is. Every person, customer and phone number
here is invented.
