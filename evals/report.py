"""Runs are kept as lines of JSON, one per trial, and turned into a report that a person can read.

A run can be graded again from its file, so a better grader does not need the model a second time.
"""

import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

from commerce_hub.contracts import Author
from commerce_hub.services.tools import PRODUCTS_SHOWN, SECTIONS_SHOWN
from evals.cases import Case
from evals.grading import answers, problems, slips
from evals.retrieval import Found, mean_reciprocal_rank
from evals.shares import Share
from evals.stage import Played

_THE_SAME_THROUGHOUT = ("model", "effort", "embeddings", "prompt")


@dataclass(frozen=True, slots=True)
class Trial:
    case: Case
    number: int
    played: Played

    @property
    def problems(self) -> list[str]:
        return problems(self.case, self.played)

    @property
    def passed(self) -> bool:
        return not self.problems


class AnotherRunError(Exception):
    """The file holds a run of something else, and one report cannot speak about both."""


class RunFile:
    """One line about the run, then one per trial. It grows while the run goes on."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def begin(self, about: Mapping[str, str]) -> None:
        """Start the file, or go on with it if it is about the same model and prompt."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        whole = self._whole() if self.path.exists() else b""
        if not whole:
            self.path.write_bytes(b"")
            self._append({"about": dict(about)})
            return
        with self.path.open("r+b") as file:
            file.truncate(len(whole))
        begun, _ = self.read(())
        for name in _THE_SAME_THROUGHOUT:
            if begun.get(name) != about.get(name):
                raise AnotherRunError(
                    f"{self.path} is a run with {name} {begun.get(name)}, and now it is"
                    f" {about.get(name)}. Give this run a file of its own: --run"
                )

    def add(self, trial: Trial) -> None:
        played = trial.played.model_dump(mode="json")
        self._append({"case": trial.case.id, "trial": trial.number, "played": played})

    def read(self, cases: Iterable[Case]) -> tuple[dict[str, str], list[Trial]]:
        """Trials of dialogues that exist no more are left out."""
        by_id = {case.id: case for case in cases}
        head, *rows = map(json.loads, self._whole().split(b"\n")[:-1])
        return head["about"], [
            Trial(by_id[row["case"]], row["trial"], Played.model_validate(row["played"]))
            for row in rows
            if row["case"] in by_id
        ]

    def _whole(self) -> bytes:
        """Without a line that was never finished, because the power went out."""
        written = self.path.read_bytes()
        return written[: written.rfind(b"\n") + 1]

    def _append(self, row: Mapping[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


def dialogues_report(about: Mapping[str, str], trials: Sequence[Trial]) -> str:
    bad = [trial for trial in trials if not trial.passed]
    return "\n".join(
        [
            "# Dialogues",
            "",
            *(f"- {name}: {value}" for name, value in about.items()),
            "",
            "Passed trials, and where the true share is 95 times of 100:",
            "",
            *_shares(trials),
            "",
            *_every_time(trials),
            "",
            "## Answers",
            "",
            *_answers(trials),
            "",
            "## What went wrong",
            "",
            *(_failure(trial) for trial in bad),
            *([] if bad else ["Nothing."]),
            "",
        ]
    )


def _shares(trials: Sequence[Trial]) -> list[str]:
    groups: dict[str, list[Trial]] = {"all": list(trials)}
    for trial in trials:
        case = trial.case
        for name in (
            f"written by: {case.origin}",
            f"set: {'held out' if case.held_out else 'development'}",
            f"about: {case.kind}",
        ):
            groups.setdefault(name, []).append(trial)
    return _table(
        ("Dialogues", "Cases", "Passed trials"),
        [
            (name, len({t.case.id for t in group}), _share(group))
            for name, group in sorted(groups.items(), key=lambda item: (item[0] != "all", item[0]))
        ],
    )


def _every_time(trials: Sequence[Trial]) -> list[str]:
    """What a customer feels: one bad day in three is not «67% good»."""
    by_case: dict[str, list[bool]] = {}
    for trial in trials:
        by_case.setdefault(trial.case.id, []).append(trial.passed)
    most = max(map(len, by_case.values()), default=0)
    if most < 2:
        return []
    always = Share(sum(all(results) for results in by_case.values()), len(by_case))
    return [f"Passed in each of {most} trials: {always}."]


def _answers(trials: Sequence[Trial]) -> list[str]:
    attempts = [turn for trial in trials for turn in trial.played.turns]
    turns = [turn for turn in attempts if turn.outcome != "failed"]
    if not turns:
        return ["There were none."]
    looks = Counter(name for trial in trials for name in slips(trial.played))
    tools = Counter(step["tool"] for turn in turns for step in turn.steps if "tool" in step)
    held_back = sum(1 for turn in turns for step in turn.steps if "held_back" in step)
    outcomes = Counter(turn.outcome for turn in turns)
    return [
        f"- {len(turns)} answers: {_counted(outcomes)}",
        f"- attempts that came to nothing: {len(attempts) - len(turns)}",
        f"- seconds per answer: {median(t.duration_ms for t in turns) / 1000:.1f} in the middle,"
        f" {max(t.duration_ms for t in turns) / 1000:.1f} at most",
        f"- tokens per answer: {_mean(t.input_tokens for t in turns):.0f} in"
        f" ({_mean(t.cached_tokens for t in turns):.0f} from the cache),"
        f" {_mean(t.output_tokens for t in turns):.0f} out",
        f"- cost: {sum(t.cost_usd for t in attempts):.4f} USD",
        f"- tools: {_counted(tools) or 'none'}",
        f"- drafts that the guard held back: {held_back}",
        f"- looks bad: {_counted(looks) or 'nothing'}",
    ]


def _failure(trial: Trial) -> str:
    who = {Author.CUSTOMER: "customer", Author.ASSISTANT: "shop", Author.OPERATOR: "operator"}
    shown = [
        f"    {who[line.author]}: {' / '.join(line.text.splitlines())}"
        for line in trial.played.lines
        if line.author is Author.CUSTOMER or line in answers(trial.played)
    ]
    found = "; ".join(trial.problems)
    return "\n".join([f"- **{trial.case.id}**, trial {trial.number}: {found}", "", *shown, ""])


def retrieval_report(
    about: Mapping[str, str], measured: Mapping[str, tuple[Sequence[Found], Sequence[Found]]]
) -> str:
    """For each way to search: what it found for questions about articles and about products."""
    rows, misses = [], []
    for way, (articles, products) in measured.items():
        for what, found in (("articles", articles), ("products", products)):
            for origin, held_out in (("author", False), ("blind", False), ("blind", True)):
                part = [
                    one
                    for one in found
                    if (one.question.origin, one.question.held_out) == (origin, held_out)
                ]
                if part:
                    rows.append(
                        (
                            f"{what}, {way}",
                            f"{origin}{', held out' if held_out else ''}",
                            f"{sum(one.place == 1 for one in part) / len(part):.0%}",
                            f"{Share(sum(one.shown for one in part), len(part))}",
                            f"{mean_reciprocal_rank(part):.2f}",
                        )
                    )
            misses += [
                f"- {way}: «{one.question.question}» → {', '.join(one.question.answer)}"
                f" ({f'place {one.place}' if one.place else 'not found'})"
                for one in found
                if not one.shown
            ]
    header = ("Search", "Written by", "First", "Among those the model reads", "MRR")
    return "\n".join(
        [
            "# Search",
            "",
            *(f"- {name}: {value}" for name, value in about.items()),
            "",
            f"The model reads {SECTIONS_SHOWN} sections, one more when the best by words is not"
            f" among them, and {PRODUCTS_SHOWN} products.",
            "",
            *_table(header, rows),
            "",
            "## What the model would not see",
            "",
            *(misses or ["Nothing."]),
            "",
        ]
    )


def _table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    return [f"| {' | '.join(map(str, row))} |" for row in (header, ["---"] * len(header), *rows)]


def _share(trials: Sequence[Trial]) -> Share:
    return Share(sum(trial.passed for trial in trials), len(trials))


def _counted(counter: Counter[str]) -> str:
    return ", ".join(f"{name} {count}" for name, count in counter.most_common())


def _mean(values: Iterable[int]) -> float:
    numbers = list(values)
    return sum(numbers) / len(numbers)
