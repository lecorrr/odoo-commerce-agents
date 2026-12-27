# Going live

The demo runs against stand-ins. This is the way from there to a shop with customers.

What is ours has been tried: a shop without the sandbox, Caddy with certificates for local names, a
restore onto an empty server. The services of others have not. Section 7 lists what to look at on the
first day.

## 1. What you need

- **A server** with Linux, Docker and Compose. 4 GB of memory and 30 GB of disk are enough to begin
  with: at rest the shop takes 1.5 GB of memory, and its images take 7 GB. Tried with Docker 29 and
  Compose 5.
- **Two names in DNS**, such as `shop.example.com` for the website and `odoo.example.com` for the
  team. Give each an A record with the server's IPv4 address, and no AAAA record: over IPv6 Docker
  hides the visitor's address, and the limits for one visitor would count for all of them together.
- **Accounts** at the services of section 2. Only the first row is needed to start. Without the second
  one a few rules answer the customers in place of a model.

## 2. Accounts and keys

| Service | What to do there | What to take away |
|---|---|---|
| Telegram, for the team | Make a bot with [@BotFather](https://t.me/BotFather). Make a group, add the bot, write something in the group. Open `https://api.telegram.org/bot<token>/getUpdates` and find the number of the group; it is below zero | `TEAM_BOT_TOKEN`, `TEAM_CHAT_ID` |
| Claude, or a server with OpenAI's API | Claude: a key at [platform.claude.com](https://platform.claude.com). The model that the hub takes by itself needs data retention of 30 days. An organization with zero data retention gets an error for every request, and sets `LLM_MODEL=claude-opus-5-5`. OpenAI: a key, and `LLM_MODEL=gpt-6-luna` with `LLM_EFFORT=medium`, which is [what was measured](../evals/README.md#3-what-came-out). Another model may need its prices too, and the hub then asks for them. Either way the customers' words go to that company, and the shop's privacy policy has to say so. A model on this machine: section 9 | `LLM_PROVIDER`, `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`, `LLM_MODEL`, `LLM_EFFORT`, `LLM_PRICES` |
| Telegram, for customers | A second bot | `TELEGRAM_BOT_TOKEN` |
| Nova Poshta | A key for the API in the business account. Cash on delivery goes through «Контроль оплати», which needs a contract | `NOVAPOSHTA_API_KEY` |
| Meta | An app at [developers.facebook.com](https://developers.facebook.com) with Messenger and Instagram, connected to the shop's Page and to the Instagram professional account of that Page. The permissions are `pages_show_list`, `pages_manage_metadata`, `pages_messaging`, `pages_read_engagement`, `business_management`, `instagram_basic` and `instagram_manage_messages`. For your own Page a review by Meta is not needed. The app has to be published | `META_PAGE_ID`, `META_PAGE_TOKEN`, `META_APP_ID`, `META_APP_SECRET` |
| Rozetka | A separate login of the seller's account for this program | `ROZETKA_USERNAME`, `ROZETKA_PASSWORD` |
| Prom | A token of the API that may read and write orders and products | `PROM_TOKEN` |
| 1C or BAS | Nothing yet: section 6 | |

## 3. The settings

```bash
make env
```

This writes `.env` with secrets of its own. Then open the file and change it. A value that has a `$` or
a space followed by `#` in it goes between single quotes, `'pa$$word'`: without them Docker Compose
would cut it.

| Lines | What to put there |
|---|---|
| `SANDBOX` | Nothing. The shop then begins empty instead of with invented tents |
| `TELEGRAM_URL`, `META_URL`, `NOVAPOSHTA_URL`, `ROZETKA_URL`, `PROM_URL`, `KEYCRM_URL` | Nothing. The real addresses are known |
| Keys and tokens | Yours, from section 2 |
| A service that you go without | Nothing in **all** of its lines, `ONEC_USER` and `ONEC_PASSWORD` too. Half a group stops the start with a message |
| `EMBEDDINGS_BASE_URL`, `EMBEDDINGS_MODEL`, `EMBEDDINGS_API_KEY` | A second, small model that finds texts by their meaning. Claude has none of its own. OpenAI's is `https://api.openai.com/v1` with `text-embedding-3-large` and your key: with it the right article reached the assistant for all 89 questions of a stranger. A small one on this server found 85 and needs no graphics card: section 9. Without any, texts are found by their words only, and then it was 55 ([measured](../evals/README.md#3-what-came-out)) |
| `SHOP_NAME`, `TIME_ZONE`, `ANSWER_MINUTES` | The assistant introduces itself with this name and promises a person within these minutes in working hours. Odoo takes the time zone and the minutes from here too |
| `SHOP_URL`, `PRODUCT_PAGE` | `https://shop.example.com` and `https://shop.example.com/products/{id}` |
| `REVIEWS_URL` | Where customers leave reviews. A week after a parcel was collected n8n asks for one |
| `N8N_OWNER_EMAIL` | Yours. It is only the login of n8n |
| `COMPOSE_FILE` | `compose.yaml:compose.public.yaml` |
| `SHOP_DOMAIN`, `ODOO_DOMAIN` | The two names |
| `ODOO_ALLOWED_IPS` | The addresses from which the team opens Odoo, with spaces between them. `0.0.0.0/0` lets everybody see the sign-in page, so give each account a second factor then |
| `ODOO_PUBLIC_URL` | `https://odoo.example.com`. The team's messages in Telegram link to it |

A database keeps its kind. If the demo ran on this server before, remove it first with `make purge`;
otherwise the setup refuses to turn an invented shop into a real one.

## 4. Start it

```bash
make up
```

```bash
make status
```

The first command downloads and builds the images, which takes some minutes, prepares the databases,
which takes about two, and ends when everything is healthy. The second one asks every connected
system whether it answers and knows our key.

Caddy gets the certificates by itself. For that the names have to lead to this server, and the ports
80 and 443 have to be open.

## 5. Fill Odoo

Open `https://odoo.example.com` and sign in as `admin` with `ODOO_ADMIN_PASSWORD` from `.env`.

1. **The company**: name, address, phone, working hours. The minutes in which a person answers count
   within these hours.
2. **People**: Налаштування → Користувачі та компанії → Користувачі. Under «ШІ-помічник» choose
   «Оператор» for those who answer customers and «Редактор» for those who write its articles. To send
   invitations Odoo needs a mail server; without one set the passwords by hand.
3. **Taxes**: new products get none, as in most small shops. Change the default if yours is a payer
   of VAT. Prices in Odoo hold the tax already, because the customer pays the sum they have read.
4. **Delivery**: Склад → Налаштування → Доставка → Delivery Methods → «Нова пошта». The sender comes
   from your account at the post. Choose the city and the branch that you send from. If delivery is
   free from some sum, set it here too. Branches are copied from the post every night, for the first
   time by `make up`.
5. **Products**: by hand, by an import from a table, or from 1C. The assistant offers what can be
   sold and has an internal reference (артикул) and a price above zero. Descriptions and attributes
   are what it knows about a product, so «Вага: 2,4 кг» in an attribute is worth more than a slogan.
6. **Articles**: Помічник → Статті. Ten samples wait in the archive. They describe the rules of an
   invented shop, so rewrite each one before you bring it back. A heading is searched together with
   its text: «Скільки коштує доставка» works better than «Вартість».
7. **Goods on marketplaces**: Продажі → Товари → Товари на маркетплейсах. Add a line for each product
   with its number there, the markup and how many pieces to keep back.

The website's own words, such as «спорядження для походів», and its drawings of tents are in
`web/src`. A shop with other goods changes them there.

## 6. Connect the channels

**Telegram.** Tell it where the shop is:

```bash
docker compose exec api hub telegram-webhook https://shop.example.com
```

**Instagram and Messenger.** In the app at Meta open the settings of webhooks. The address is
`https://shop.example.com/webhooks/meta`, and the verify token is `META_VERIFY_TOKEN` from `.env`.
Subscribe to `messages`, `messaging_postbacks` and, for the Page, `message_echoes`. The echoes tell the
assistant that somebody answered from the phone, and it steps back. In Instagram itself allow access
to messages for connected tools. Switch off the automatic replies and greetings of Meta's own inbox:
they look like an answer of a person, and the assistant would fall silent after each of them.

**1C or BAS.** Set up an exchange with a website: the address is
`https://shop.example.com/1c/exchange`, the user and the password are `ONEC_USER` and `ONEC_PASSWORD`,
and `ONEC_PRICE_TYPE` is the name of the price type to sell at. New products arrive switched off, so
that nobody buys «ТОВАР ТЕСТ»: look through them and allow their sale. From then on 1C owns codes,
prices and stock, and changes to those in Odoo last until the next exchange.

Quantities from 1C have to be the free stock: what lies in the warehouse less what 1C has set aside
for orders, those of the site included. If yours can only send all that lies there, switch the
quantities off in its exchange and count in Odoo. Otherwise goods that are sold would be offered again.

**The marketplaces** need nothing more. Orders come in within a minute. Before you put in the keys of
a shop that is already selling:

- Check the listings of section 5. Prices and stock from Odoo replace those on the marketplace.
- Look through the orders that are open there. Those with the number of a waybill are left alone. All
  others come into Odoo as new, so give the ones you have sent their numbers first, or somebody will
  send them a second time.

## 7. The first day

This is where the program has met only a stand-in. Do each once, with your own phone and a cheap
product, before you tell customers.

| Service | Try | It should |
|---|---|---|
| Claude or OpenAI | Ask the website's chat something about a product, about delivery, and for a person | Answer with the price from Odoo, quote your article, hand over. `make status` must show the provider |
| Nova Poshta | Order to a branch near you, approve the order, validate its delivery in Odoo. Then delete the waybill in the post's own account | Show the waybill with the right sender, sum and cash on delivery |
| Telegram | Write to the bot, press a button | Answer with buttons that work |
| Instagram, Messenger | Write from another account. Answer from Odoo. Answer once from the phone | Deliver all of them; after the answer from the phone the assistant is silent |
| Rozetka, Prom | Order something of your own, cancel it from Odoo. Look at one price after you have changed it in Odoo | Appear in Odoo within a minute, change its status there, show the new price |
| 1C | Exchange twice in a row | Create products once, then change nothing. Look at `Склад → Звітність → Обмін з 1С` for complaints |

What to do when one of them does not: [when something breaks](runbooks/trouble.md).

Then measure the assistant with your model and your rules. The cases in `evals/cases` ask about the
invented shop, so put questions of your own customers beside them: [evals/README.md](../evals/README.md).

## 8. Keep it running

Three lines for `crontab -e` of the user who owns the directory:

```
15 3 * * *  cd /srv/shop && KEEP=14 make --silent backup && curl -fsS https://hc-ping.com/<your check>
45 3 * * *  cd /srv/shop && restic backup --quiet backups && restic forget --quiet --keep-daily 14 --keep-weekly 8 --prune
30 4 1 * *  cd /srv/shop && make --silent keys
```

- The first copies everything that cannot be made again, and then tells an outside watcher such as
  [healthchecks.io](https://healthchecks.io) that it did. The watcher writes to you when it hears
  nothing, which also covers a full disk and a dead server.
- The second carries the copies away, encrypted: [backups](runbooks/backup.md).
- The third renews the keys with which the hub and n8n enter Odoo. They live 90 days. The morning
  digest warns when fewer than 14 are left.

Every few months try a copy on another machine with `make drill`: it takes some minutes and tells you
[how long a real loss would take](runbooks/backup.md#5-the-drill).

Let a second outside watcher open `https://shop.example.com` every few minutes. Everything else the
team reads in its Telegram group: jobs that were given up, customers who wait too long, workflows
that failed.

n8n has no address on the internet. Open it through SSH, then go to `http://127.0.0.1:5679`:

```bash
ssh -L 5679:127.0.0.1:5679 you@server
```

New versions: [upgrades](runbooks/upgrade.md).

## 9. A model on your own machine

Any server with OpenAI's API will do. With [Ollama](https://ollama.com) on the same machine:

```
LLM_PROVIDER=openai
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_MODEL=gemma4:12b
LLM_EFFORT=low
LLM_PRICES=0/0/0/0
ANSWERS_AT_ONCE=1
EMBEDDINGS_BASE_URL=http://host.docker.internal:11434/v1
EMBEDDINGS_MODEL=embeddinggemma
```

The last two lines go with Claude just as well: that model has 300 million parameters, and a processor
is enough for it.

`ANSWERS_AT_ONCE` is as many questions as the server of the model takes at the same time. Ollama takes
one, unless `OLLAMA_NUM_PARALLEL` says more, and each needs memory of its own on the card. Customers
beyond this number wait in the hub's queue. In Ollama's their waiting would count as the time of the
answer, and after `LONGEST_ANSWER_SECONDS` they would get a person.

Ollama itself needs two settings, both in the environment of its service:

| Setting | Why |
|---|---|
| `OLLAMA_HOST=172.17.0.1` | It has to listen where containers can reach it, which is the address of Docker's own network. Nobody outside sees it there |
| `OLLAMA_CONTEXT_LENGTH=16384` | On most graphics cards it reads 4,096 tokens, and one question with what was looked up for it has more than 5,000. It then refuses, every chat goes to a person, and the notice in Telegram says "exceeds the available context size" |

Without a graphics card an answer takes minutes: set `LONGEST_ANSWER_SECONDS` to 300 or more, or
better, do not do it. What a small model gets wrong is written in [evals/results](../evals/results).

## 10. A shop on KeyCRM

`BACKOFFICE=keycrm` with `KEYCRM_API_KEY`, `KEYCRM_SOURCE_ID` (the source that orders from the chat
get) and `KEYCRM_PIPELINE_ID` (the pipeline for people who ask for a manager). Leave the lines of
Rozetka, Prom and 1C empty.

- Products, prices, stock and orders are those of KeyCRM. It takes 20 requests a minute, so the copy
  for the search is renewed every half an hour. Prices and stock are always asked live.
- The website asks for all prices once a minute, 50 variants in a request, and 5 of the 20 requests
  are for it. So it can show up to 250 variants. In the messengers there is no such limit.
- KeyCRM has no place where a person could answer a chat. The assistant asks for a phone number, a
  card with the whole conversation appears in the pipeline, and a manager calls.
- Somebody can still answer from the inbox of Instagram or Facebook. The assistant then keeps quiet in
  that chat until a day after their last message.
- It has no list of branches either, so the customer writes the address in words.
- It does not tell the hub what becomes of an order. The customer can ask in the chat where it is, but
  no news come by themselves, so the articles should not promise any.
- Articles come from the files in `knowledge/`. Those describe the invented shop: rewrite them and run
  `make up`.
- Odoo is started all the same and stays empty, and of n8n's workflows only the notices to the team
  have something to say.

`make demo-keycrm` shows such a shop without an account. A shop can also move from one to the other
later: change `BACKOFFICE` and run `make up`. The hub forgets the products and articles of the old one
and reads the new ones, and the chats go on.
