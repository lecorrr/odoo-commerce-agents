"""python -m evals: measures the search, or the whole assistant, with the model that .env names."""

import argparse
import asyncio
import os
import signal
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from commerce_hub.config import Settings
from commerce_hub.errors import HubError
from evals.cases import Case, dialogues, questions
from evals.database import temporary_database
from evals.report import (
    AnotherRunError,
    RunFile,
    Trial,
    dialogues_report,
    retrieval_report,
)
from evals.retrieval import find_articles, find_products
from evals.stage import PROMPT_VERSION, ROOT, BudgetSpentError, Stage, open_stage

_DATABASE = "postgresql://test:test@127.0.0.1:5461/test"
_ABOUT_THE_MODEL = ("LLM_", "EMBEDDINGS_", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LONGEST_ANSWER")
# The hub's settings are checked as a whole, and nothing here signs in to anything else.
_NOT_USED = {
    "database_url": "postgresql://unused",
    "session_secret": "unused" * 6,
    "automation_token": "unused" * 6,
    "odoo_url": "http://unused",
    "odoo_api_key": "unused",
    "odoo_webhook_secret": "unused" * 6,
}


def main(arguments: Sequence[str] | None = None) -> int:
    options = _parse(arguments)
    # A long run is often stopped, and then its database has to go all the same.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        if options.command == "report":
            _write_report(RunFile(options.run), options.out)
        else:
            settings = _model_settings()
            with temporary_database(os.environ.get("TEST_DATABASE_URL") or _DATABASE) as url:
                run = _measure_search if options.command == "retrieval" else _play_dialogues
                asyncio.run(run(url, settings, options))
    except (HubError, BudgetSpentError, AnotherRunError) as error:
        print(f"stopped: {type(error).__name__} {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("stopped: the same command goes on from here", file=sys.stderr)
        return 130
    return 0


async def _measure_search(url: str, settings: Settings, options: argparse.Namespace) -> None:
    asked = questions()
    about = {"when": _today(), "embeddings": settings.embeddings_model or "none"}
    async with open_stage(url, settings, Decimal(0)) as stage:
        ways = {"by words": stage.search_by_words}
        if settings.embeddings_model:
            ways["by words and meaning"] = stage.search
        measured = {
            way: (
                await find_articles(search, asked.article),
                await find_products(search, asked.product),
            )
            for way, search in ways.items()
        }
    _save(retrieval_report(about, measured), options.out / "retrieval.md")


async def _play_dialogues(url: str, settings: Settings, options: argparse.Namespace) -> None:
    file = RunFile(options.run)
    file.begin(
        {
            "when": _today(),
            "model": settings.llm_model if settings.llm_provider != "scripted" else "scripted",
            "effort": settings.llm_effort,
            "embeddings": settings.embeddings_model or "none",
            "prompt": PROMPT_VERSION,
            **({"note": options.note} if options.note else {}),
        }
    )
    _, done = file.read(dialogues())
    finished = {(trial.case.id, trial.number) for trial in done}
    waiting = [
        (case, number)
        for number in range(1, options.trials + 1)
        for case in _chosen(options)
        if (case.id, number) not in finished
    ]
    places = asyncio.Semaphore(options.at_once)
    async with (
        open_stage(url, settings, options.budget) as stage,
        asyncio.TaskGroup() as group,
    ):
        for case, number in waiting:
            await places.acquire()
            group.create_task(_play(stage, case, number, file)).add_done_callback(
                lambda _: places.release()
            )
    _write_report(file, options.out)


async def _play(stage: Stage, case: Case, number: int, file: RunFile) -> None:
    trial = Trial(case, number, await stage.play(case.customer))
    file.add(trial)
    seconds = sum(turn.duration_ms for turn in trial.played.turns) / 1000
    print(
        f"{'ok ' if trial.passed else 'BAD'} {case.id} #{number}, {seconds:.0f} s"
        + "".join(f"\n      {problem}" for problem in trial.problems),
        flush=True,
    )


def _chosen(options: argparse.Namespace) -> list[Case]:
    return [
        case
        for case in _allowed(options)
        if not options.only or any(_is_about(case, word) for word in options.only)
    ]


def _allowed(options: argparse.Namespace) -> list[Case]:
    return [case for case in dialogues() if case.held_out == options.held_out]


def _is_about(case: Case, word: str) -> bool:
    return word in f"{case.id} {case.kind}"


def _write_report(file: RunFile, out: Path) -> None:
    about, trials = file.read(dialogues())
    _save(dialogues_report(about, trials), out / f"{file.path.stem}.md")


def _save(report: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report, encoding="utf-8")
    print(f"{report.partition('## What')[0]}\nThe whole report is in {path}")


def _model_settings() -> Settings:
    """What .env says about the model. The environment of this command goes first."""
    file = ROOT / ".env"
    lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
    written = dict(line.split("=", 1) for line in lines if "=" in line and line[0] != "#")
    named = {
        name.lower(): value
        # In a container the hub calls this computer by another name than we do here.
        .replace("host.docker.internal", "localhost")
        for name, value in {**written, **os.environ}.items()
        if name.startswith(_ABOUT_THE_MODEL) and value
    }
    return Settings.model_validate({**_NOT_USED, **named})


def _parse(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("retrieval", help="the search alone; about a minute")
    play = commands.add_parser("dialogues", help="whole conversations; costs money or time")
    again = commands.add_parser("report", help="grade a finished run again, without the model")
    play.add_argument("--trials", type=_positive, default=1, help="how often each one is played")
    play.add_argument(
        "--held-out", action="store_true", help="those kept for the last check, and no others"
    )
    play.add_argument("--only", nargs="*", default=[], help="parts of an id or of a kind")
    play.add_argument("--at-once", type=_positive, default=4, help="1 for a model on a CPU")
    play.add_argument("--budget", type=Decimal, default=Decimal(5), help="USD; then it stops")
    play.add_argument("--note", default="", help="goes into the report")
    default = ROOT / "evals" / "runs" / f"dialogues-{_today()}.jsonl"
    play.add_argument("--run", type=Path, default=default, help="a run that was cut short goes on")
    again.add_argument("run", type=Path)
    for command in (search, play, again):
        command.add_argument("--out", type=Path, default=ROOT / "evals" / "results")
    options = parser.parse_args(arguments)
    if options.command == "dialogues":
        for word in options.only:
            if not any(_is_about(case, word) for case in _allowed(options)):
                other = "not held out" if options.held_out else "held out"
                play.error(f"--only {word}: no such dialogue, or it is {other}")
    return options


def _positive(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _today() -> str:
    return f"{datetime.now(tz=UTC):%Y-%m-%d}"


if __name__ == "__main__":
    sys.exit(main())
