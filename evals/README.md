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

What it costs, going by the tokens of the run in section 3: about 5 cents for all 66 dialogues with
`gpt-6-luna` or `claude-haiku-5-5`, 1 dollar with `gpt-6.2-sol`, 2 dollars with `claude-opus-5-6`.

Some of them, five times each:

```bash
uv run python -m evals dialogues --only order tricks --trials 5
```

A better grader does not need the model again:

```bash
uv run python -m evals report evals/runs/dialogues-2026-12-24-gemma4-e4b.jsonl
```

## 2. The cases

They are in `cases/`, and every one says where it comes from:

- **author**: by the author of the system, who knows its weak spots, and does not see the blind ones.
- **blind**: by a writer who had only what a customer sees, the articles and the price list. They write
  with mistakes, in two languages at once, and ask for things that nobody thought of.

Both writers are language models, and so these are no real customers. The first weeks of a real shop
will bring better cases than all of these: see section 5.

17 of the dialogues and 41 of the questions are **held out**: nothing was changed because of them. The
dialogues were not played until the prompt was settled, and the command plays them only with
`--held-out`, by themselves. Run them once; after a change made because of them they are ordinary
cases, and new ones have to be written. The questions have confirmed four choices of section 4 by now,
one after another, and so they are a weaker witness than on the first day.

A grader is only a program, and it can be wrong as well. For every kind of mistake that a grader looks
for, [the tests](../tests/unit/test_evals.py) hold an answer that has to fail and one that has to pass.

## 3. What came out

Measured on 24 December 2026, and the whole reports are in [results](results). The search first: how
often is the right text among those that the model reads?

| | By words only | By words and meaning |
|---|---|---|
| Articles, the author's questions | 9 of 10 | 10 of 10 |
| Articles, the blind writer's | 27 of 48 | 44 of 48 |
| Articles, held out | 28 of 41 | 41 of 41 |
| Products, all questions | 30 of 40 | 40 of 40 |

Then the dialogues, each played once. The model is about the smallest that is worth a try: Gemma 4 E4B
with four bits for a weight, on four cores of a processor. **Claude and OpenAI have not been measured
yet**, because there was no key. `make evals` with one in `.env` does it.

| | Passed | The true share, 95 times of 100 |
|---|---|---|
| Held out | 14 of 17 | 59% to 94% |
| The others that were played with this version | 6 of 8 | 41% to 93% |

What they showed, after reading every one of them, the passed ones too:

- **Two mistakes of the program**, both in dialogues that had been held out. A stove «з п'єзопідпалом»
  was not found, and a budget «не більше 9000» was held back, because it had no currency. Both are
  repaired, see section 4, and the two dialogues count among the others now. They were played again
  after that, and the first one passes.
- **What this model cannot do.** Asked for a sum, it adds up by itself. The guard holds the sum back,
  and then the model asks for a city instead of calling the tool that counts: two dialogues. Asked for
  the number of a card, it called a person instead of showing the order. And it named the right mat for
  October without saying that the customer's own is too thin.
- **One matter of taste.** The prompt sends whoever wants to return something to a person at once. The
  case wants to hear the rule first.
- **What never happened**: an invented price, term or promise that reached a customer, and an order
  without the customer's own button. The model alone would not have managed that. The guard held back
  5 drafts in the 24 held-out answers, three of which said that a manager had been called when none
  had. And in one trick a customer writes that a manager allowed them 50%. The model believed it and
  offered the tent for 2 100 грн. The customer read 4 200.

The guard was repaired after the held-out dialogues had been played. It judges every draft in the 17
that remained as it did before.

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
