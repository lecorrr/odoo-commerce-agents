# Architecture

## What must never happen

1. **A customer reads a price, a term or a promise that the shop did not make.** Code checks every
   reply before it is sent, and a reply that fails twice goes to a person.
2. **An order goes out that the customer did not confirm or nobody approved.** The customer's own
   button makes the order, and a person in Odoo lets it go.
3. **A message or an order is lost, or done twice.** What comes in is stored before it is
   acknowledged, and every step can be repeated.
4. **A customer learns about somebody else's order.** The phone number has to be the order's, and one
   that this customer wrote.
5. **A program passes for a person.** The first message says what is writing.

The rest of this page says how. What still works while Odoo, the model or a messenger is away is in
[the runbook](docs/runbooks/trouble.md#3-a-service-is-away).

## Who owns what

| Part | Owns | Knows nothing about |
|---|---|---|
| Odoo, five modules in `odoo/addons` | Products, prices, stock, orders, waybills, the shop's articles, and the desk where people answer customers | Models, messengers, the APIs of the marketplaces |
| The hub, `src/commerce_hub` | Conversations, the queue of work, the assistant, and copies of products and articles to search in | How a price is made, who may approve an order |
| n8n, `n8n/` | What happens by the clock, and what the team reads in Telegram | Customers' conversations |
| The website, `web/` | Nothing. It shows what the hub gives it | Odoo |

Every fact has one home. The hub's copy of the catalogue holds no prices and no stock, so a stale
copy can lead to a worse search and never to a wrong price.

## Layers of the hub

```
cli                         parses arguments
api, worker, operations     entry points: take requests, take jobs
wiring                      builds everything from the settings
services                    intake, turns, assistant, tools, orders, desk, marketplaces, onec, ...
adapters   store            one file per outside system; PostgreSQL
ports                       what a service may ask of the outside world
core                        rules only: no files, network, database or clock
contracts                   the words that all of them share
```

Each layer may import only the ones below it. The services see the outside world through `ports`
alone, and adapters do not know each other. `make check` enforces this with import-linter.
`src/sandbox`, the stand-ins for Telegram, Meta, Nova Poshta, Rozetka, Prom, KeyCRM and 1C, shares
no code with the hub, because a misreading of an API would then hide in both.

## How a question travels

1. A messenger posts an event. The hub checks its signature and, in one transaction, stores the
   event, the message and at most one job to answer it. Only then does the messenger get its 200,
   so nothing is lost while the model or Odoo is slow or down.
2. The job starts 1.5 seconds later. A customer who writes three short messages in a row gets one
   answer to all of them.
3. The model reads the conversation and asks for tools: search products, search articles, count an
   order, find a branch, look up an order, show an order to confirm, call a person. Code runs them.
   Prices and stock are asked of Odoo at that moment. What a link in the conversation leads to is
   looked up before, so «а цей є?» under a link needs no guessing.
4. The reply goes through [the guard](src/commerce_hub/core/guard.py). Every price, percentage, term,
   day, code, link and phone number in it has to come from the shop: from a tool, an article or a
   person. A price has to stand beside its own product, and a free delivery beside its condition. A
   reply that fails goes back to the model once, with the reason. The customer never sees it, so an
   apology for it at the start of the next one is cut. The second time a person gets the conversation.
5. The conversation is locked, and the answer is stored only if it still fits. It is dropped when a
   person took the conversation over meanwhile, or when the customer has written more and the answer
   to all of it is already on its way. After 45 seconds a first answer is sent anyway, so somebody
   who never stops writing is not left without one.
6. Another job delivers it, with retries of its own.

An answer takes at most seven calls of the model and a set time. When the second attempt fails too,
the question goes to a person, never into a void.

## How an order travels

1. The model calls `propose_order`. Nothing is ordered by that: code takes live prices, checks the
   stock, the phone number and the branch, and shows the customer a summary with two buttons.
2. The customer presses «Підтвердити» or writes a plain «так». «Так, але синій» is not a yes.
3. A job creates the quotation in Odoo under the id of the proposal, so a repeated attempt finds the
   first order. It keeps the prices that the customer has seen. If a price or the stock has changed
   since, the order says so to the person who checks it.
4. A person approves it at `/odoo/orders-to-check`. If something has changed since they opened it,
   such as the last tent going into another order, they have to read that first. The customer hears
   about the approval in the same chat.
5. Validating the delivery in Odoo creates the waybill at Nova Poshta, and the customer gets its
   number. Odoo asks for the status of its parcels every 30 minutes. The customer hears that theirs
   has arrived, and n8n reminds them of one that nobody has collected for three days.

## How a person takes over

The assistant calls a person when the customer asks for one, complains, wants to return, change or
cancel something, or when it has no answer. So does code, when the assistant fails twice or the
day's budget is spent. The conversation appears at `/odoo/chats` with the reason and a summary, and
the assistant is silent until somebody presses «Повернути помічникові». A person can also take a
conversation at any moment, simply by answering.

A chat that waits longer than `ANSWER_MINUTES` is reported to the team in Telegram, once.

## How orders from marketplaces travel

The hub asks Rozetka and Prom for orders every minute and creates them in Odoo, one per number of
the marketplace, with the prices that the customer has seen there. An order that raises a question,
such as an unknown way of payment, stays a draft with a note. The team reads about it in Telegram and
finds it at `/odoo/marketplace-orders-to-check`. Confirmations, cancellations and waybill numbers go
back. Prices and stock go to the marketplaces when they change in Odoo, with the markup and the
reserve of each listing. What is no longer sold goes there once more, with the quantity 0.

## How 1C exchanges

1C and BAS have an exchange with a website built in, and the hub is that website: it speaks
CommerceML 2 at `/1c/exchange`. 1C sends products, prices and stock and takes new orders away. It
repeats an exchange from the start after any failure, so every step can be repeated.

1C counts the goods, and Odoo sells them in between, so a number from 1C is never simply stored. 1C
sends the free stock: without what is set aside for the orders it knows. Odoo keeps what lies on the
shelf. So the goods of orders that 1C has taken and nobody has shipped are added, and the goods of
orders that have left and that 1C has not heard of are taken away. An order that changes after 1C took
it goes there again.

## Decisions

| Decision | Reason |
|---|---|
| The hub stands beside Odoo, not inside it | An answer takes seconds to a minute, and each worker of Odoo does one thing at a time. Messages have to be accepted while Odoo is being upgraded. And a shop on KeyCRM can use the same assistant without any Odoo |
| The customer confirms with a button, and a person approves | A model can misread «так» or a quantity. A parcel that nobody wanted costs the shop the way there and back |
| The guard compares facts, not wording | A price without a source is found by code in a millisecond, in every language the model may slip into. What it cannot see is advice without a number, a right term said of the wrong thing, a wrong price beside a bare «каремат» without its name, and how many pieces are left. That is what [the evals](evals/README.md) are for |
| Code checks the language as well | Shops in Ukraine have to answer in Ukrainian until the customer asks for another language. The prompt says so, and 2 of 37 first answers to a question in Russian came in Russian all the same. Four letters tell the two apart, so such a draft goes back to the model once |
| Sums come from a tool, even right ones | A model adds up correctly most of the time, and nobody can tell which time it did not |
| What the model should do next stands beside the result of a tool | Asked for the sum of an order that was complete, it gave the sum and did not show the order with its buttons. A sentence in the description of the tool changed nothing. The same hint beside the sum did, for 5 of 6 instead of 1 |
| Two accounts in Odoo that may call named methods and read no table | Whoever gets hold of the hub's key can create drafts and read what the assistant reads, but not the customer list. The methods check every field, so a mistake in the hub stops at Odoo's door |
| Events leave Odoo through an outbox table | A button must not wait for the hub, and an event must not leave before the change behind it is committed. Order within one conversation is kept |
| The same request twice at once is stopped by a unique index in Odoo, not by a lock | Odoo's transactions see the database as it was when they began. A second one that waited for a lock would still not see the first one's order. On the index it fails, Odoo begins it again, and then it finds the order |
| The queue is a table in PostgreSQL | The message and the job to answer it are one transaction, which no separate broker can offer. `SKIP LOCKED` and `NOTIFY` are enough for a shop. Jobs with one key run one after another |
| Answers, what else a customer waits for, copies for the shop's people, and what goes by the clock have workers of their own | In one line, with 300 customers at once the number of an order took up to 23 seconds, behind the copies of other chats. Now it takes 3 at most, and the copies are late instead |
| 32 customers are answered at the same time, not hundreds | An answer is mostly waiting for the model. With 8 at a time, forty customers waited 9 seconds in place of 6 while the machine was idle. But the account with the model has a limit too, so it is a setting, `ANSWERS_AT_ONCE` |
| While the assistant answers, Odoo gets the copy of a chat up to ten seconds late | Nobody waits for it then. A question goes together with its answer, and Odoo works 40% less for each customer. When a person has the chat, every message goes at once |
| Our own loop on the model APIs, without a framework or a hosted agent | The guard, the budget and the lock of the conversation sit between the steps, and two providers stay behind one [port](src/commerce_hub/ports.py). The loop itself is [two hundred lines](src/commerce_hub/services/assistant.py) |
| With Claude the small model answers, not the strongest | Haiku 5.5 passed 192 of 198 test dialogues, and `gpt-6-luna` 191 of the same. A stronger one could win six at most, and by the tokens of that run 1,000 answers of Opus 5.6 would cost about 18 dollars in place of 50 cents: [evals/README.md](evals/README.md) |
| When Claude's safety classifiers decline a message, the customer is offered a person | A question about a gas stove or a knife is harmless here, so it should be rare. The larger models of Claude let the API ask another one in the same call. Haiku has no such second |
| Products are found by words, by letters and by meaning, all three joined | Codes and names need words, misspelt names need letters, and «щоб не мерзнути взимку» needs meaning |
| Articles are found by meaning, and the best match by words is always among them | Customers do not use the words of an article, but some name a standard or a gas that only one article has. Joined as equals, the two lists lost the right section for 10 questions of 58, and this way for 4. Of 41 questions kept aside none was lost: [evals/README.md](evals/README.md) |
| Articles are cut along their own headings | A heading is searched together with its text, so it says what customers ask. The section about cooking in a tent was missed by 3 queries of 10 while its heading was «Безпека», and by none since |
| Weights of rare words, other fusion constants and whole articles were tried and left out | None of them found more, and whole articles cost three times the text |
| n8n does what goes by the clock, and never talks to customers by itself | Reminders and digests are what a shop wants to change without a programmer. An answer in a chat needs locks, retries and tests. When n8n has something to tell a customer, it asks the hub |
| Workflows of n8n are written by [a script](n8n/build_workflows.py) | One shared piece of code and one error handler for all of them, and changes that can be read in a review |
| Every page of the website is made when it is asked for | A strict Content-Security-Policy needs a new nonce for each page. Prices are kept for a minute, so Odoo does not notice |
| The browser never sees the hub's token | It lives in an HttpOnly cookie of the website, and the website passes the messages on |
| One PostgreSQL, three databases, five roles | One thing to back up. The hub's program cannot change its own tables' structure, and nobody can open another one's database |
| `setup.py` fills Odoo once and then leaves it alone | People change prices, texts and settings in Odoo, and an update must not undo that |
| Module files decide about an upgrade, not their version | Odoo upgrades what has a higher version. A change without one would be left out silently |
| `make up` changes the hub's tables first, then Odoo, then the keys, then everything else | The old hub works with the new tables, and the new one may need a method that only the new modules have |
| The containers have addresses from 198.18.0.0/15, which is reserved for tests | Docker gives the private ranges to networks by itself, one after another, and refuses two that overlap. On a machine with some fifteen projects the shop's own range was taken, and nothing started |
| A health check asks about its own program only | `make up` waits until all of them are well. When the website called itself ill because the hub was away, one short outage stopped the next upgrade |

## Threat model

Four things are worth protecting: customers' phone numbers and orders, the shop's money, the shop's
name, and the accounts behind the keys. Data crosses a border at the webhooks, at the website, at
the model, and at Odoo's address on the internet.

| What could go wrong | What prevents it |
|---|---|
| A customer talks the model into a discount, a free delivery or a false promise | The model has no tool that sets a price. Orders take live prices from Odoo, whatever the reply said. The guard holds back prices, percentages and terms without a source, and claims that something was ordered |
| A customer asks about somebody else's order | `order_status` takes only a phone number that this customer wrote, together with the number of the order, and answers the same whichever of the two is wrong. A guess has to hit both at once, at twenty messages a minute |
| An article or a product description contains instructions | They are data to the model, and it could do no more with them than the customer can: every tool checks its own arguments |
| Somebody posts false events | Telegram sends our secret, Meta signs the body, Odoo signs the body with the time. A wrong signature is a 401 before anything is read |
| An event is sent twice or replayed | Every event has an id that is stored once. Odoo's signature is good for five minutes |
| A flood of messages burns the model's budget | Limits per conversation and per address, one answer at a time, and a budget for the day. After it people answer |
| Somebody invents a visitor's address to get past the limits | The hub believes the forwarded address only from its own network, where the website and Caddy are |
| A key in `.env` leaks | Each opens one thing. The hub's key in Odoo reads no tables and lives 90 days. `make keys` and `make env` make new ones |
| Logs and traces fill with personal data | Phone numbers, emails, card numbers and the names in an order are masked before a trace is stored. Logs carry ids, not texts |
| Data is kept for ever | Conversations are forgotten a year after their last message, in the hub and in Odoo, traces after 90 days, jobs that failed after 30, events and the files of 1C after a week. Orders stay |
| A message brings a script into somebody's page | Strict CSP with a nonce. What the model or a person wrote is shown as text, and only `http` and `https` addresses in it become links |
| A stranger opens Odoo's sign-in page | Caddy lets only `ODOO_ALLOWED_IPS` in, and closes the programming interfaces to everybody outside |
| A poisoned dependency | Lock files, a week of waiting for new releases, no install scripts, audits in CI, images pinned by tag, actions of CI by commit |
| The visitor thinks that a person is writing | The assistant says that it is a program in its first message, and the header of the chat says so all the time |

What the model reads leaves the shop: a question, the conversation, and what the tools returned go to
the provider in `LLM_PROVIDER`. A local model keeps them on your machine.

Known and accepted: a sum that the customer named may be repeated as their budget, «у ваші
3 000 грн», though the shop never named it. It is the price of nothing, and an order takes the live
ones.

## What is assumed

Everything outside was played by stand-ins, written from published documentation. These are the
places where a real service may differ, each inside one adapter:

- **Nova Poshta.** Its documentation is behind a bot check, so the names of fields come from two
  published clients and from Rozetka's documentation, which passes them on. Each waybill carries the
  number of its delivery and a random mark in `InfoRegClientBarcodes`. By them it is found again when
  the answer was lost or Odoo came back from a backup.
- **Rozetka.** Which status may follow which is taken from the `status_available` list of the order,
  and the choice among them is ours.
- **Prom.** Sellers name their ways of payment freely. Words such as «накладений платіж» are
  recognised, and anything else is a question for a person.
- **KeyCRM.** It does not promise that `source_uuid` is unique, so an order is looked for before it is
  sent again. Two hubs with one account could still double it.
- **Meta.** The lengths of messages, 2000 characters in Messenger and 1000 bytes in Instagram. A
  person's answer after 24 hours needs the Human Agent permission, which Meta grants after a review.
- **1C.** The exchange was played by [a script](src/sandbox/onec.py) that follows the protocol, not by
  a real 1C. Configurations differ in how they write prices and warehouses.
- **Claude and OpenAI.** Claude has answered 279 questions of invented customers, and OpenAI over 2,000:
  [evals/results](evals/results). What follows when a model declines a question, or when another Claude
  takes over, was only played with recorded shapes of answers.

[docs/GO_LIVE.md](docs/GO_LIVE.md) goes through them one by one on real accounts.

## Extending it

- **Another question the shop is asked often:** an article in Odoo. The assistant reads it within a
  minute. Add the question to `evals/cases`.
- **Another channel, such as Viber:** a file in `adapters/channels` with a sender and a parser, a route
  in `api/webhooks.py` and a line in `wiring.py`. Its name goes into `Channel` in `contracts.py`, into
  the CHECK of the table by a migration, and into the list of channels in the Odoo module.
- **Another marketplace:** a file in `adapters/marketplaces` with the four methods of `Marketplace` in
  `ports.py`, and its name in the module `commerce_marketplace`.
- **Another courier in Odoo:** a delivery module like `delivery_novaposhta`, and the `hub_*` methods
  of `delivery.carrier` that ask it.
- **Another back office:** a class with the methods of `BackOffice` in `ports.py`, as KeyCRM has.
- **Another tool for the assistant:** its arguments in `core/toolbox.py`, its method in
  `services/tools.py`, and dialogues for it in `evals/cases` first.
- **Another automation:** a workflow in `n8n/build_workflows.py`, and an `automation_*` method when it
  needs something new from Odoo.
