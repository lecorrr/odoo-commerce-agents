# When something is wrong

Start here, on the server, in the folder of the project:

```bash
make status
```

It asks every connected service whether it answers and knows our key, and says `ok` or `FAILED` with
the reason. A container that is down shows in `docker compose ps`, and what a program says in

```bash
docker compose logs --since 30m worker
```

Customers do not lose messages while something is down: what they write is kept, here or by Telegram
and Meta, and answered when it works again.

## 1. The team got a notice

Notices come to the team's group in Telegram. Most are for managers, such as a customer who waits too
long, and [their guide](../uk/managers.md#6-щось-не-так) says what to do. These are for whoever looks
after the program:

| Notice | What it means | What to do |
|---|---|---|
| «Помічник не зміг відповісти, клієнта передано менеджеру» | An answer failed twice, and the error is in the notice. For half an hour other failures are not told | `make status`. When it works again, give the chats back to the assistant in Odoo |
| «Повідомлення не доходять до клієнтів» | A messenger refused a message, or was away for twenty minutes | The error says why. In the chats these messages are marked, and a person sends them again |
| «Уже понад чверть години не працює: …» | Something that is done every minute fails, such as asking a marketplace for orders | `make status` shows who does not answer. The hub goes on trying |
| «Замовлення … треба внести вручну» | A marketplace sent an order that the hub cannot read | A manager writes it into Odoo. The reason in the notice is a mistake in the program: repair it |
| «1С: …, не прийнято рядків: …» | Rows without a code or with a wrong price. The others were taken | Repair them in 1C. The next exchange brings them |
| «1С: файл … не прийнято» | The file cannot be read, or Odoo was away. 1C shows the same reason | Do what the error says. The next exchange sends the file again |
| «Не вдалося: …» | Something was tried many times and given up. The error is in the notice, and so is the command that tries again | See below |
| «Автоматизація зламалася: …» | A workflow of n8n stopped | [Open n8n](../GO_LIVE.md#8-keep-it-running), find the execution by its number, and run it again |

Jobs that were given up are listed with what they were about and their errors. Repair the reason
first, then do them again:

```bash
docker compose exec api hub failed
```

```bash
docker compose exec api hub retry 1234 1235
```

What Odoo wanted to tell the hub and could not is in Odoo at `/odoo/hub-events` (Налаштування →
Технічні налаштування → Події для хаба), with a button to send it again.

## 2. The assistant said something odd

Open the chat in Odoo. An administrator sees its «ID у хабі» there, with a button to copy it. Then:

```bash
docker compose exec api hub trace 0b9f3c1e-5d0c-4d0b-9a53-0f6f8c2d7a11
```

It shows every answer of this chat: which tools the model called and with what, what came back, what
was held back before the customer saw it, the version of the prompt, the time and the cost. Phone
numbers, emails, cards and the name in an order are masked. A name inside a sentence is not. Usually
one of these is the reason:

| In the trace | Then |
|---|---|
| The tool returned the wrong thing | Correct the article or the product in Odoo. The assistant knows within a minute |
| Nothing was found, though it is there | The customer's word is missing. Add it to the article or to the description of the product |
| `held_back`, then a person was called | The model claimed what nothing confirms. This is the program working as it should. If the words were true after all, the guard misread them: put the sentence into `tests/unit/test_guard.py`, and then repair `core/guard.py` |
| `held_back` because «it is in Russian» | The assistant wrote the answer again in Ukrainian. Nothing to do |
| The right thing was found, and the answer is wrong | Add this dialogue to [the evals](../../evals/README.md), and only then change the prompt |

## 3. A service is away

| Away | What customers notice | Afterwards |
|---|---|---|
| Odoo | Questions about products get «Зараз не можу це перевірити». Delivery, returns and other rules are answered as always. The website shows the prices of the last quarter of an hour, and after that asks to try again in a minute | Everything that waited goes through within a minute, by itself |
| The model | The assistant tries twice, then calls a person. Every chat comes to the team | Give the chats back to the assistant in Odoo |
| The model for embeddings | Search goes by words alone, so «щоб не мерзнути взимку» finds less | Nothing to do |
| Nova Poshta | An order can still be made. Instead of a price for the delivery it says «за тарифом перевізника» | Nothing to do |
| Telegram, Meta | No answers there | A reply is tried for about twenty minutes. After that it is marked in Odoo as not delivered, with the reason, and has to be sent again by a person |
| A marketplace | Nothing | Orders come in when it is back |
| PostgreSQL | Everything stops. The website asks to try again in a minute | The hub is ready three seconds after PostgreSQL. Telegram and Meta repeat what they could not deliver |

## 4. Errors with a known reason

| What it says | What to do |
|---|---|
| `FAILED  odoo: … 401 Invalid apikey`, or a workflow of n8n cannot enter Odoo | The keys live 90 days. `make keys` |
| Nothing arrives from Telegram | Another program took the bot over, or the address has changed. Run `docker compose exec api hub telegram-webhook https://shop.example.com` again |
| The team reads the same notice twice | Telegram was slow. n8n was still trying when the hub, which waits for half a minute, gave up and asked again. Nothing to do |
| Meta, code 190 | The page's token is not good any more: somebody changed a password or left the page. [Going live](../GO_LIVE.md#2-accounts-and-keys), section 2, then `make up` |
| A message in Instagram or Messenger is refused because of the time | Meta lets the program write for a day after the customer's last message, and a person for seven days. After that only a call is left |
| Nova Poshta refuses a waybill | A red message says why, and the delivery stays open. Most often it is the phone, the weight or the branch. When several deliveries are validated at once, the reason is in the messages of the one that was refused: repair it and press «Send to Shipper» |
| `The database holds the … shop, and .env describes the … one` | `.env` was changed from the invented shop to a real one or back. Each needs a database of its own: [going live](../GO_LIVE.md#3-the-settings), section 3 |
| `Pool overlaps with other one on this address space` | Another network on this machine has the addresses of the shop's. Put free ones into `SUBNET` in `.env`, such as `198.18.61.0/26`, and start again |
| `no space left on device` | `docker system df` shows who took it. `docker builder prune` frees the build cache, and old folders in `backups/` can go when restic has them |
| Answers are slow on a busy day | `docker stats`. If `odoo` stays near 100%, that is the limit: Odoo is one process. If the machine is idle, customers wait for their turn: raise `ANSWERS_AT_ONCE` in `.env` as far as the account with the model allows, then `make up` |
| The bill for the model grows | `DAILY_BUDGET_USD` is the ceiling for a day. After it every chat goes to a person |

## 5. Somebody attacks, or a key got out

- One address can open 20 chats an hour on the website, and one customer can write 20 messages a
  minute anywhere (`MESSAGES_PER_MINUTE`). To close the website with its chat for a while, run
  `docker compose stop web`. Telegram and Instagram go on, and `docker compose start web` opens it.
- A key that a stranger has seen is first replaced where it came from: BotFather, Meta, the
  marketplace, Nova Poshta. Put the new one into `.env`, then `make up`. The keys to Odoo:
  `make keys`.
- Our own secrets: delete the whole line of `SESSION_SECRET`, `AUTOMATION_TOKEN`,
  `ODOO_WEBHOOK_SECRET`, `TELEGRAM_WEBHOOK_SECRET`, `TEAM_WEBHOOK_TOKEN` or `LEAD_FORM_TOKEN` from
  `.env`, and `make up` writes new ones. After a new `SESSION_SECRET` visitors of the website begin
  their chats anew; after a new `TELEGRAM_WEBHOOK_SECRET` run `hub telegram-webhook` as above.
- Not so the passwords of the databases and `N8N_ENCRYPTION_KEY`: the databases and n8n keep the old
  ones, and would not open with new ones.
- What an account did in Odoo is in the messages under each order and chat, with its name: «Commerce
  hub» is the assistant and the marketplaces, «n8n» the workflows.
