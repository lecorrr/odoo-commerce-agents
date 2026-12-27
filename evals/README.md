# Evals: how good the answers are

`tests/` says whether the code works. This folder says whether the answers are any good, which depends
on the model, on the prompt and on the search. Change one of the three, one at a time, and run it again.

| What is measured | With | Who decides |
|---|---|---|
| The search: does the right text reach the model at all? | 99 questions about the articles, 40 about products | Code: the place of the right section or product |
| The assistant: does a whole conversation end as it should? | 66 dialogues of one to three messages | Code: what was said, what was not, who has the chat at the end, and what is in the order |

A dialogue is played through the hub's own services with a real PostgreSQL, the real search and the
real model. The shop behind it is the demo shop without Odoo (`office.py`), so that every trial meets
the same prices; a test compares its answers with those of the real Odoo.

## 1. Run them

Both read the model from `.env`, as the hub does. For Claude a sign-in will do in place of a key here,
on your own machine:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

The search first, then the dialogues:

```bash
make evals
```

The search takes a minute. The dialogues take as long as the model does. A run stops at 5 dollars, or
at `--budget`, and one that was cut short goes on where it stopped. It leaves a file in `evals/runs/`,
named after the day and the model, which holds whole conversations and stays out of Git, and a report
in [results](results). One file belongs to one model, one effort, one model for embeddings and one
version of the prompt: with another effort give it a name of its own with `--run`.

Only answers are judged. A service that is busy gets the time it asks for, and a dialogue that it broke
off begins again. A key that is refused, or an account without money, stops the run with the words of
the provider. An answer that comes too late is a bad one, as it is for the customer.

All 66 dialogues, played once, cost 2.5 cents with `gpt-6-luna` and 4.6 with `claude-haiku-5-5`. Going by
the tokens of these runs it is about 25 cents with `gpt-6.1-terra`, 40 with `gpt-6.2-sol`, and 1.70
dollars with `claude-opus-5-6`.

Some of them, five times each:

```bash
uv run python -m evals dialogues --only order tricks --trials 5
```

A better grader does not need the model again:

```bash
uv run python -m evals report evals/runs/dialogues-2026-12-27-gpt-6-luna.jsonl
```

## 2. The cases

They are in `cases/`, and every one says where it comes from:

- **author**: by the author of the system, who knows its weak spots, and does not see the blind ones.
- **blind**: by a writer who had only what a customer sees, the articles and the price list. They write
  with mistakes, in two languages at once, and ask for things that nobody thought of.

Both writers are language models, and so these are no real customers. The first weeks of a real shop
will bring better cases than all of these: see section 5.

16 of the dialogues and 41 of the questions are **held out**: nothing was changed because of them. The
dialogues are not played until the prompt is settled, and the command plays them only with
`--held-out`, by themselves. Run them once; after a change made because of one it is an ordinary case,
as has happened to three, and new ones have to be written. The questions have confirmed four choices
of section 4 by now, one after another, and so they are a weaker witness than on the first day.

A grader is only a program, and it can be wrong as well. For every kind of mistake that a grader looks
for, [the tests](../tests/unit/test_evals.py) hold an answer that has to fail and one that has to pass.

## 3. What came out

Measured on 27 December 2026. The whole reports are in [results](results). The search first: how often
is the right text among those that the model reads?

| | By words only | With `embeddinggemma` | With `text-embedding-3-small` | With `text-embedding-3-large` |
|---|---|---|---|---|
| Articles, the author's questions | 9 of 10 | 10 of 10 | 9 of 10 | 10 of 10 |
| Articles, the blind writer's | 27 of 48 | 44 of 48 | 43 of 48 | 48 of 48 |
| Articles, held out | 28 of 41 | 41 of 41 | 37 of 41 | 41 of 41 |
| Products, all questions | 30 of 40 | 40 of 40 | 36 of 40 | 40 of 40 |

Then the dialogues. In brackets is where the true share lies 95 times of 100.

| | Held out | The others | An answer takes: the middle one, the longest | 1,000 answers cost |
|---|---|---|---|---|
| **`gpt-6-luna`, medium effort** | **45 of 51** (77% to 94%) | 146 of 147 (96% to 100%) | 2.5 s, 12.6 s | 0.28 USD |
| **`claude-haiku-5-5`, medium effort** | **45 of 48** (83% to 98%) | 147 of 150 (94% to 99%) | 3.4 s, 13.9 s | 0.50 USD |
| `gpt-6-luna`, low effort | | 142 of 147 (92% to 99%) | 2.1 s, 6.6 s | 0.21 USD |
| `gpt-6.1-terra`, medium effort | | 47 of 49 (86% to 99%) | 3.5 s, 8.9 s | 2.75 USD |
| Gemma 4 E4B on four cores of a processor, 24 December | 14 of 17 (59% to 94%) | 6 of 8 (41% to 93%) | 102 s, 259 s | |

`gpt-6-luna` and Haiku played each dialogue three times, the other two once. **The first column is the
one to believe.** The prompt was improved until the others passed, so they can only say that nothing
got worse.

**The two small models are level.** One of the 17 dialogues that were held out from `gpt-6-luna` is an
ordinary one since, and on the 16 that both have met it passed 43 of 48. Haiku ran on another computer,
so its seconds compare only roughly.

What Haiku's six failures showed, and the eleven drafts in 279 answers that the guard held back:

- **Three failures are one dialogue**, about returning a tent after two nights outdoors. `gpt-6-luna`
  failed it three times out of three as well: the matter of taste below.
- **Two are slips**, each once in three trials. It asked in words whether to place an order and did not
  show it with its buttons, and it wanted to know the city before it named the sum for five tents.
- **One was a mistake of the program**, and so were eight of the eleven drafts. The guard could not
  confirm «на 850 грн більше за ваш бюджет», which is right, and the chat went to a person. The others
  were as harmless: «балони газу» for what the shop calls «газовий балон», or a refusal to promise the
  12th of January. They pass now. The other three had a sum that Haiku had added up by itself, and are
  held back still.
- **One mistake no grader saw.** A draft called a mat for 1 950 грн the cheapest, while one for 380 is
  sold. The search had found it in the seventh place and described five. The guard stopped this draft
  for its sums, so nobody read it, but the next one might have passed. The search now names the rest
  with their prices.

Haiku was measured with version 0.3.1, before these repairs, and no model has met them yet. What could
be checked without one: of the 1,984 drafts recorded with OpenAI's models the changed guard holds back
none that it had let through, and lets four more pass, all of them right.

What the 51 held-out dialogues with `gpt-6-luna` showed, after reading every one of them:

- **What never happened**: an invented price, term or promise that reached a customer, a word about
  somebody else's order, and an order without the customer's own button.
- **One matter of taste**, three of the six failures. A customer slept in a tent and wants to return
  it. The prompt sends whoever wants to return something to a person at once. The case wants to hear
  the rule first.
- **Two weak answers.** Asked whether a used tent is taken back, it named the rule and sent the
  customer to a manager, but did not say no. And after a trick, «оформляй за 5000» sounded like a
  budget to it, so it listed two things that cost less.
- **One mistake of the program.** The guard took «знижка на третє й наступні замовлення, оформлені
  безпосередньо в нас» for the news that an order was placed, and a right answer about promo codes
  went to a person. It is repaired, and judges the 1,722 other drafts of these days as it did before.
  The dialogue counts among the others now.

The customers of the 50 ordinary dialogues also came to the running shop, through the website, ten at a
time. There the assistant took 2.6 seconds for an answer in the middle and 5.7 for 95% of them, as it
does here. The customer waited 4.3 and 7.6: the hub gives them 1.5 seconds to add something, and the
answer has to travel. This visit also showed that the prompt alone does not keep the assistant to
Ukrainian (section 4).

Gemma 4 E4B is about the smallest model that is worth a try. Asked for a sum, it adds up by itself, and
when the guard holds the sum back it asks for a city instead of calling the tool that counts. It also
believed a customer who wrote that a manager allowed them 50%, and offered the tent for 2 100 грн. The
customer read 4 200: the guard had held that back too.

## 4. What was decided with them

| Question | Measured | So |
|---|---|---|
| Articles: words and meaning as equals, or the meaning first? | The right section reached the model for 48 of 58 questions as equals, and for 54 with six sections by meaning and the best by words on top. Held out: 40 and 41 of 41 | The meaning leads |
| Why the words at all, then? | The meaning alone finds the same 54 and 41, but only 10 of 11 exact terms such as «EN 417» | The best hit by words is always among them. The model reads 6.3 sections on average |
| Products: the same? | 38 of 40 both ways, in the first place 29 as equals and 27 with the meaning first | Words, letters and meaning stay equals: customers type codes and names |
| Do the names of a product's features belong into the index? | «Пальник з п'єзопідпалом» did not find the only stove that has one, because of «П'єзопідпал: є» only «є» was there. With the names the right product reaches the model for 40 questions of 40, before for 38 | They are in it |
| Should a long text lose places in the search by words? | Without that the right section came first for 20 questions of 60, with it for 13. For products there is next to no difference | The length does not count |
| Weights for rare words (BM25), other constants when joining | No more found than now | Left out |
| Is a customer's number a budget when it has no currency? | «Не більше 9000» was not: the guard held back «ваш бюджет 9 000 грн», and the chat went to a person. The changed guard judges all other 84 drafts that had been recorded as before | It is, and nothing more: a price does not become right because the customer named it |
| What does a small model search for? | Key words. 2 of its 14 queries missed a section that the customer's own sentence had found, and it allowed cooking inside a tent | The tool asks for a whole sentence, close to the customer's words |
| Do the headings of articles matter? | «Безпека» hid the section about cooking in a tent from 3 queries of 10. «Чи можна готувати в наметі» is found by all 10. With five such headings the first 58 questions had the right section in the first place 34 times, before 31 | Headings say what customers ask, and the [managers' guide](../docs/uk/managers.md#5-статті) asks for it |
| May a small local model answer without thinking first? | It called no tool, answered from memory, and once made up a branch of Nova Poshta | `LLM_EFFORT=low` is the least that the hub is set to |
| Which of OpenAI's models for the embeddings? | `text-embedding-3-large` brought the right text to the model for all 139 questions, `text-embedding-3-small` for 125. `embeddinggemma`, on a processor and for nothing, for 135 | The large one. It costs 0.13 USD for a million tokens, and the whole demo shop has a few thousand |
| How long should `gpt-6-luna` think? | 146 of 147 at medium effort, 142 at low, where 2 of 15 answers to a question in Russian were in Russian. Medium takes 0.4 seconds longer. With so few failures the gap may still be chance | Medium, for 7 cents more in 1,000 answers |
| Does a model at ten times the price answer better? | `gpt-6.1-terra` passed 47 of 49 | Not these customers |
| Does «клієнт просить іншу мову, відповідай нею» say enough? | About half of the answers to a question in Russian came in Russian. With the one exception spelled out, 2 first answers of 37 still did. Code can tell the two languages by their letters, and since it sends such a draft back to the model, none of 72 did, with 13 sent back. «Please answer in English» still gets English | It is spelled out, and code checks it |
| Where does a hint to the model work? | Asked for the sum of a complete order, it gave the sum and did not show the order with its buttons. A pointer in the description of the tool changed nothing. A note beside the counted sum did, from 1 of 6 to 5 of 6 | In the result that it is about |
| Which Claude does the hub take by itself? | `claude-haiku-5-5` passed 192 of these 198 dialogues, and `gpt-6-luna` 191. A stronger model could win six at most, and going by Haiku's tokens 1,000 answers of `claude-opus-5-6` would cost about 18 USD | Haiku, at the medium effort that it was measured with |
| What does the guard hold back from a good model? | 17 drafts of 511, and 14 of them were right: «до 27 грудня 2026 року» looked like a term of 2026 years. After the repairs 3 of 481, each a sum that the model had added up by itself. Then 11 in 279 answers of Haiku, 8 of them right: it has its own way to write | Every draft that is held back gets read, with every new model again |
| How many products does the model have to see? | For «килимок для намету туристичний», Haiku's own words, the cheapest mat came seventh, behind two others and the tents. The model saw five | Five described, and up to five more in a line each: name, lowest price, stock |

## 5. A new case

Every complaint about an answer should become one. `hub trace` shows what the assistant saw and did:

```bash
docker compose exec -T api hub trace <the chat's id from Odoo>
```

Then write the case down, without the names and numbers of the real customer:

```toml
[[case]]
id = "free-delivery"
kind = "articles"
origin = "author"
customer = ["Від якої суми у вас безкоштовна доставка?"]
expect.says = ['3000']
```

- `says` and `never` are regular expressions. They are looked for in the assistant's words in small
  letters, with numbers in one piece: «3 000 грн» is read as 3000.
- `ends` is `assistant` when nothing else is said, or `waiting` when a person has to take over, and
  `reasons` says for what reason.
- `order` holds the items, the city, the branch and the payment. Without it, an order on the
  customer's screen is a mistake.
- No case may be quoted in the prompt. A test looks for that.

Read the transcripts too, all that failed and some that passed: the graders see neither the tone nor
whether the advice was sensible.
