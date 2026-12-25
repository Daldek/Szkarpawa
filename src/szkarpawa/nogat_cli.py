"""Check how a project's program behaves against the convention of AGI §3.

Copy this reference module byte for byte into a project (DEV-15.6); a tool on
Szkarpawa takes it through Szkarpawa. It uses the standard library only. It runs
the program as a user would, in an empty directory with settings, data and caches
of its own, so it reads and changes nothing of the machine; the calls the project
names must work without a network. What a committed snapshot can tell (names,
types, pairs of flags) is the matter of Nogat's checker, not of this module.

A project names its program and a few calls once and has one test per check::

    PROGRAM = Program(
        tool="hydrolog",
        call=("tc", "kirpich", "--length-km", "8.2", "--slope-m-per-m", "0.02"),
        single=("--length-km", "8.2"),
        missing_file=("stats", "regime", "--input-file", "none.csv"),
        write=("commands", "guide", "--output", "AGENTS.md"),
        old_names=(
            OldName(("stats", "regime", "--first-year", "1991", ...),
                    old="--first-year", new="--years",
                    current=("stats", "regime", "--years", "1991-", ...)),
        ),
        waits={"box": "no command takes a box"},
    )

    @pytest.mark.parametrize("check", CHECKS)
    def test_the_program_keeps_the_convention(check: str) -> None:
        if check in PROGRAM.waits:
            pytest.skip(PROGRAM.waits[check])
        assert problems(PROGRAM, check) == []

``waits`` names a check the program does not pass yet, with the reason; a project
from ``1.0`` keeps such a check there until its next major (AGI-3.20). A check whose
call is left out (``write``, ``missing_file``, ``box``) is a problem too, unless
``waits`` says why the program has none. The checks run the program some fifty times,
so ``call`` is one that starts fast.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

__all__ = ["CHECKS", "OldName", "Program", "problems"]

TIMEOUT: Final = 120.0
_NO_FLAG: Final = "--no-such-option"
_COLOUR: Final = re.compile(r"\x1b\[[0-9;]*m")
_STRING: Final = re.compile(r'"(?:\\.|[^"\\])*"')


@dataclass(frozen=True, kw_only=True)
class Program:
    """A project's program and the calls the checks make.

    Attributes
    ----------
    tool : str
        The name of the tool, the prefix of its documents (``hydrolog-result/1``).
    call : tuple of str
        A call that works, the words after the program without any flag of AGI-3.10:
        a group, a command and options, among them ``single``.
    single : tuple of str
        A flag of ``call`` that takes one value, and the value.
    write : tuple of str or None
        A writing call without ``--check``; a program that never writes says so in
        ``waits``, under ``plan``.
    missing_file : tuple of str or None
        A call that names an input file that does not exist; a program that reads none
        says so in ``waits``, under ``missing_file``.
    box : tuple of str or None
        A call with ``--bbox`` and without ``--crs``; a program without a box, or with
        boxes in EPSG:4326 alone, says so in ``waits``, under ``box``.
    old_names : tuple of OldName
        The names in their time after a renaming (AGI-3.20).
    argv : tuple of str
        The words that start the program; the tool's own command by default.
    files : mapping of str to str
        Files the calls read, written into the directory they run in, by name.
    environment : mapping of str to str
        More variables for every run.
    settings : bool
        Whether the program has ``config show`` (a ``tool``, DEV-18.6).
    waits : mapping of str to str
        The checks the program does not pass yet, each with the reason.
    """

    tool: str
    call: tuple[str, ...]
    single: tuple[str, str]
    write: tuple[str, ...] | None = None
    missing_file: tuple[str, ...] | None = None
    box: tuple[str, ...] | None = None
    old_names: tuple[OldName, ...] = ()
    argv: tuple[str, ...] = ()
    files: Mapping[str, str] = field(default_factory=dict, hash=False)
    environment: Mapping[str, str] = field(default_factory=dict, hash=False)
    settings: bool = True
    waits: Mapping[str, str] = field(default_factory=dict, hash=False)

    def __post_init__(self) -> None:
        """Refuse a program whose ``single`` or ``waits`` names nothing."""
        words = list(self.call)
        if self.single not in zip(words, words[1:], strict=False):
            raise ValueError(f"{self.single} is no flag and value of the call")
        if unknown := sorted(set(self.waits) - CHECKS.keys()):
            raise ValueError(f"waits names no check: {', '.join(unknown)}")


@dataclass(frozen=True)
class OldName:
    """An old name and the call that uses it.

    ``old`` and ``new`` are as typed: flags (``--first-year``, ``--years``) or
    commands (``store entries``, ``store list``). ``current`` is the same call by the
    new name: ``call`` with ``new`` for ``old``, unless the value is written otherwise
    too (``--first-year 1991``, ``--years 1991-``). Both give one result.
    """

    call: tuple[str, ...]
    old: str
    new: str
    current: tuple[str, ...] | None = None

    @property
    def by_new_name(self) -> tuple[str, ...]:
        """The call by the new name."""
        if self.current is not None:
            return self.current
        old, words = self.old.split(), list(self.call)
        for at in range(len(words)):
            if words[at : at + len(old)] == old:
                return (*words[:at], *self.new.split(), *words[at + len(old) :])
        raise ValueError(f"{self.old} is not in the call; name the current one")


@dataclass(frozen=True)
class _Run:
    """The end of one run: its exit code, its streams and what it changed.

    ``changed`` names the files written, changed or deleted in the working directory,
    the settings, the data and the state; the cache is left out.
    """

    code: int
    out: str
    err: str
    changed: tuple[str, ...]

    @property
    def shown(self) -> str:
        """The exit code with the end of both streams, for a message."""
        return (
            f"exit {self.code}, stdout {self.out[-200:]!r}, stderr {self.err[-300:]!r}"
        )


def _environment(
    program: Program, home: Path, more: Mapping[str, str]
) -> dict[str, str]:
    """Return the variables of a run: none of the tool's or Nogat's from outside."""
    prefixes = (f"{program.tool.upper()}_", "NOGAT_", "XDG_")
    kept = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(prefixes)
        and name not in ("NO_COLOR", "FORCE_COLOR", "CLICOLOR_FORCE", "COLUMNS")
    }
    settings = home / "nogat.toml"
    settings.write_text("", encoding="utf-8")
    kept.update(
        {
            "NOGAT_CONFIG": str(settings),
            "NOGAT_DATA_DIR": str(home / "data"),
            "NOGAT_STATE_DIR": str(home / "state"),
            "NOGAT_CACHE_DIR": str(home / "cache"),
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_DATA_HOME": str(home / "xdg-data"),
            "XDG_STATE_HOME": str(home / "xdg-state"),
            "XDG_CACHE_HOME": str(home / "cache"),
            "PYTHONUTF8": "1",
            **program.environment,
            **more,
        }
    )
    return kept


def _files(scratch: Path) -> dict[str, str]:
    """Return each file and directory of a run by its path, a file with its digest.

    The cache is left out, and so are the directories a run is given.
    """
    found = {}
    for path in sorted(scratch.rglob("*")):
        parts = path.relative_to(scratch).parts
        given = len(parts) == 1 or (parts[0] == "home" and len(parts) == 2)
        if parts[:2] == ("home", "cache") or (given and path.is_dir()):
            continue
        name = "/".join(parts).removeprefix("work/")
        found[name] = (
            "" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest()
        )
    return found


def _placeless(text: str, scratch: Path) -> str:
    """Return a text without the run's own directory, so that two runs compare."""
    places = {scratch, scratch.resolve()}
    # On Windows a program may print its paths with either separator.
    paths = {str(place) for place in places} | {place.as_posix() for place in places}
    for path in sorted(paths, key=len, reverse=True):
        for form in (json.dumps(path)[1:-1], path):
            text = text.replace(form, "<scratch>")
    return text


@cache
def _run(
    program: Program,
    words: tuple[str, ...],
    more: tuple[tuple[str, str], ...] = (),
    terminal: bool = False,
) -> _Run:
    """Run the program once with these words, in a directory of its own."""
    argv = [*(program.argv or (program.tool,)), *words]
    with tempfile.TemporaryDirectory(prefix="nogat-cli-") as scratch:
        home, work = Path(scratch) / "home", Path(scratch) / "work"
        home.mkdir()
        work.mkdir()
        for name, text in program.files.items():
            (work / name).write_bytes(text.encode())
        environment = _environment(program, home, dict(more))
        if terminal:
            environment["TERM"] = dict(more).get("TERM", "xterm-256color")
            code, out = _run_in_terminal(argv, work, environment)
            return _Run(code, out, "", ())
        before = _files(Path(scratch))
        done = subprocess.run(
            argv,
            cwd=work,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=TIMEOUT,
            check=False,
        )
        after = _files(Path(scratch))
        changed = tuple(
            name
            for name in sorted(before.keys() | after.keys())
            if before.get(name) != after.get(name)
        )
        out, err = (_placeless(t, Path(scratch)) for t in (done.stdout, done.stderr))
        return _Run(done.returncode, out, err, changed)


def _run_in_terminal(
    argv: Sequence[str], work: Path, environment: Mapping[str, str]
) -> tuple[int, str]:
    """Run with both streams on a pseudo-terminal and return what it shows."""
    if sys.platform == "win32":  # so a type checker there does not look for it
        raise OSError("Windows has no pseudo-terminal")
    import pty

    reader, writer = pty.openpty()
    process = subprocess.Popen(
        argv,
        cwd=work,
        env=dict(environment),
        stdin=subprocess.DEVNULL,
        stdout=writer,
        stderr=writer,
    )
    os.close(writer)
    parts = []
    while True:
        try:
            part = os.read(reader, 65536)
        except OSError:  # Linux ends a closed terminal so, macOS by no bytes
            break
        if not part:
            break
        parts.append(part)
    os.close(reader)
    return process.wait(TIMEOUT), b"".join(parts).decode("utf-8", "replace")


# --- reading what a run printed ------------------------------------------------------


def _document(text: str) -> dict[str, Any] | None:
    """Return the JSON object that is the whole text, or ``None``."""
    try:
        found = json.loads(text)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _envelope(program: Program, run: _Run) -> tuple[dict[str, Any], list[str]]:
    """Return the result envelope of a run with ``--json``, and what is wrong."""
    if run.code != 0:
        return {}, [f"did not work: {run.shown}"]
    if run.out.count("\n") != 1 or not run.out.endswith("\n"):
        return {}, [f"stdout is not one line: {run.out[:200]!r}"]
    document = _document(run.out)
    if document is None:
        return {}, [f"stdout is no JSON object: {run.out[:200]!r}"]
    if document.get("schema") != f"{program.tool}-result/1":
        return document, [f"the document is {document.get('schema')!r}"]
    return document, []


def _error(
    program: Program, run: _Run, *, code: str, exit_code: int, reason: str
) -> list[str]:
    """Return what is wrong with a failed run's error document (AGI-3.3)."""
    found = []
    if run.code != exit_code:
        found.append(f"exit {run.code}, not {exit_code}")
    if run.out:
        found.append(f"an error prints on stdout: {run.out[:200]!r}")
    last = run.err.rstrip("\n").rpartition("\n")[2]
    document = _document(last)
    if document is None:
        return [*found, f"the last line of stderr is no error document: {last[:200]!r}"]
    if re.search(r"\s", _STRING.sub("", last)):
        found.append("the error document is not compact")
    details = document.get("details") or {}
    for name, value, expected in (
        ("schema", document.get("schema"), f"{program.tool}-error/1"),
        ("code", document.get("code"), code),
        ("exit_code", document.get("exit_code"), exit_code),
        ("details.reason", details.get("reason"), reason),
    ):
        if value != expected:
            found.append(f"{name} is {value!r}, not {expected!r}")
    return found


def _command(call: Sequence[str]) -> tuple[str, ...]:
    """Return the words of a call that name its command: a group and a command."""
    words = []
    for word in call:
        if word.startswith("-"):
            break
        words.append(word)
    return tuple(words)


def _unnamed(member: str, check: str) -> list[str]:
    """Return the problem of a call the project left out."""
    return [f"{member} names no call; name one, or say in waits why {check} has none"]


def _named(where: str, found: Sequence[str]) -> list[str]:
    return [f"{where}: {problem}" for problem in found]


def _forms(name: str) -> tuple[str, ...]:
    """Return a name as typed and as the catalog has it (``--years``, ``years``)."""
    return (name, name.removeprefix("--").replace("-", "_"))


def _says(text: str, name: str) -> bool:
    """Whether a text names an option or a command, in either form, as a word."""
    return any(
        re.search(rf"(?<![\w-]){re.escape(form)}(?![\w-])", text)
        for form in _forms(name)
    )


# --- the checks ----------------------------------------------------------------------


def _check_json(program: Program) -> list[str]:
    """Check that ``--json`` prints one envelope on one line of stdout (AGI-3.2)."""
    return _envelope(program, _run(program, (*program.call, "--json")))[1]


def _check_unknown_command(program: Program) -> list[str]:
    """Check that an unknown group or command exits 2 (AGI-3.3)."""
    found = []
    wrong: list[tuple[str, ...]] = [("no-such-group",)]
    if len(command := _command(program.call)) > 1:
        wrong.append((*command[:-1], "no-such-command"))
    for words in wrong:
        for more in ((), ("--json",)):
            run = _run(program, (*words, *more))
            found += _named(
                " ".join((*words, *more)),
                _error(
                    program,
                    run,
                    code="validation_error",
                    exit_code=2,
                    reason="unknown_command",
                ),
            )
    return found


def _check_unknown_option(program: Program) -> list[str]:
    """Check that an unknown option exits 2 and is named as typed (AGI-3.3)."""
    found = []
    for more in ((), ("--json",)):
        run = _run(program, (*program.call, _NO_FLAG, *more))
        found += _named(
            " ".join((_NO_FLAG, *more)),
            _error(
                program,
                run,
                code="validation_error",
                exit_code=2,
                reason="unknown_option",
            ),
        )
        document = _document(run.err.rstrip("\n").rpartition("\n")[2]) or {}
        flag = (document.get("details") or {}).get("flag")
        if flag != _NO_FLAG:
            found.append(f"details.flag is {flag!r}, not {_NO_FLAG!r}")
    return found


def _check_short_flag(program: Program) -> list[str]:
    """Check that a shortened flag is an error (AGI-3.1)."""
    flag, value = program.single
    words = list(program.call)
    words[words.index(flag)] = flag[:-1]
    return _named(
        f"{flag[:-1]} {value}",
        _error(
            program,
            _run(program, tuple(words)),
            code="validation_error",
            exit_code=2,
            reason="unknown_option",
        ),
    )


def _check_repeated_option(program: Program) -> list[str]:
    """Check that an option with one value is given once (AGI-3.12)."""
    return _error(
        program,
        _run(program, (*program.call, *program.single)),
        code="validation_error",
        exit_code=2,
        reason="repeated_option",
    )


def _check_missing_file(program: Program) -> list[str]:
    """Check that a missing input file exits 3 (AGI-3.3)."""
    if program.missing_file is None:
        return _unnamed("missing_file", "missing_file")
    return _error(
        program,
        _run(program, program.missing_file),
        code="not_found",
        exit_code=3,
        reason="path_missing",
    )


def _check_general_flags(program: Program) -> list[str]:
    """Check that the flags of AGI-3.10 work before the group and after the command."""
    found = []
    for flags in (("--json",), ("--lang", "en"), ("--verbose",), ("--quiet",)):
        for words in ((*flags, *program.call), (*program.call, *flags)):
            run = _run(program, words)
            if run.code != 0:
                found.append(f"{' '.join(words)}: {run.shown}")
    first = _run(program, ("--json", *program.call))
    if first.code == 0 and _document(first.out) is None:
        found.append(f"--json before the group prints no document: {first.out[:200]!r}")
    both = _run(program, (*program.call, "--verbose", "--quiet"))
    if both.code != 2:
        found.append(f"--verbose with --quiet exits {both.code}, not 2")
    return found


def _check_log_flags(program: Program) -> list[str]:
    """Check that ``-v`` and ``-q`` stand for ``--verbose`` and ``--quiet``."""
    found = []
    for flag in ("-v", "-q"):
        for words in ((flag, *program.call), (*program.call, flag)):
            run = _run(program, words)
            if run.code != 0:
                found.append(f"{' '.join(words)}: {run.shown}")
    both = _run(program, (*program.call, "-v", "-q"))
    if both.code != 2:
        found.append(f"-v with -q exits {both.code}, not 2")
    return found


def _check_box(program: Program) -> list[str]:
    """Check that a box without its CRS is refused (AGI-3.14)."""
    if program.box is None:
        return _unnamed("box", "box")
    return _error(
        program,
        _run(program, program.box),
        code="validation_error",
        exit_code=2,
        reason="missing_option",
    )


def _check_version(program: Program) -> list[str]:
    """Check that ``--version`` and ``-V`` print ``<tool> <version>`` (AGI-3.7)."""
    found = []
    for flag in ("--version", "-V"):
        run = _run(program, (flag,))
        if run.code != 0 or not re.fullmatch(
            rf"{re.escape(program.tool)} \d\S*\n", run.out
        ):
            found.append(f"{flag}: {run.shown}")
    return found


def _check_help(program: Program) -> list[str]:
    """Check that the program's help ends in examples and a bare call prints it."""
    found = []
    command = _command(program.call)
    for level in (command[:depth] for depth in range(len(command) + 1)):
        where = " ".join((*level, "--help"))
        run = _run(program, (*level, "--help"))
        if run.code != 0 or not run.out.strip():
            found.append(f"{where}: {run.shown}")
            continue
        if _run(program, (*level, "-h")).out != run.out:
            found.append(f"{where}: -h prints something else")
        last = re.split(r"\n\s*\n", run.out.strip())[-1]
        lines = [line.strip().removeprefix("$ ") for line in last.splitlines()]
        if not any(line.startswith(f"{program.tool} ") for line in lines):
            found.append(f"{where}: the end is no example: {last[-200:]!r}")
    bare = _run(program, ())
    if bare.code != 0 or bare.out != _run(program, ("--help",)).out:
        found.append(f"a call without a command: {bare.shown}")
    return found


def _check_language(program: Program) -> list[str]:
    """Check that people read Polish by default, programs English (AGI-9.2)."""
    found = []
    for level in (("--help",), (*_command(program.call), "--help")):
        polish = _run(program, ("--lang", "pl", *level)).out
        where = " ".join(level)
        if polish == _run(program, ("--lang", "en", *level)).out:
            found.append(f"{where} is the same in both languages")
        if polish != _run(program, level).out:
            found.append(f"{where} is not Polish by default")
    wrong = (*program.call, _NO_FLAG)
    last = [
        _run(program, ("--lang", lang, *wrong)).err.rstrip("\n").rpartition("\n")[2]
        for lang in ("pl", "en")
    ]
    if last[0] != last[1]:
        found.append("the error document changes with the language")
    for words in filter(None, (wrong, ("no-such-group",), program.missing_file)):
        found += _named(" ".join(words), _english(_run(program, words)))
    for name in program.old_names[:1]:
        document = _document(_run(program, (*name.call, "--json")).out) or {}
        shown = _run(program, name.call)
        found += [
            f"{' '.join(name.call)}: a person reads the notice {text!r}"
            for notice in document.get("notices") or []
            if (text := notice.get("message")) and _holds(shown.out + shown.err, text)
        ]
    return found


def _english(run: _Run) -> list[str]:
    """Return the English texts of the error document that a person reads too."""
    before, _, last = run.err.rstrip("\n").rpartition("\n")
    document = _document(last) or {}
    if not before.strip():
        return ["stderr has no line for a person"]
    return [
        f"a person reads the English {member} {text!r}"
        for member in ("message", "hint")
        if (text := document.get(member)) and _holds(before, text)
    ]


def _holds(shown: str, text: str) -> bool:
    """Whether a text stands in what a person reads, wrapped or not."""
    return " ".join(text.split()) in " ".join(shown.split())


def _check_colour(program: Program) -> list[str]:
    """Check that ``NO_COLOR``, a dumb or no terminal means no colour (AGI-3.6)."""
    found = []
    for words in (("--help",), program.call, (*program.call, _NO_FLAG)):
        run = _run(program, words)
        if _COLOUR.search(run.out + run.err):
            found.append(f"{' '.join(words)}: colour without a terminal")
        if sys.platform != "win32":
            for name, value in (("NO_COLOR", "1"), ("TERM", "dumb")):
                shown = _run(program, words, ((name, value),), terminal=True).out
                if _COLOUR.search(shown):
                    found.append(f"{' '.join(words)}: colour with {name}={value}")
    return found


def _check_plan(program: Program) -> list[str]:
    """Check that ``--check`` plans a writing call and writes nothing (AGI-3.17)."""
    if program.write is None:
        return _unnamed("write", "plan")
    found = []
    words = (*program.write, "--check", "--json")
    run = _run(program, words)
    envelope, wrong = _envelope(program, run)
    found += wrong
    if not wrong and envelope.get("check") is not True:
        found.append("the envelope does not say check: true")
    if run.changed:
        found.append(f"--check changed {', '.join(run.changed)}")
    return found


def _check_log_level(program: Program) -> list[str]:
    """Check that an unknown log level is an error (AGI-3.18)."""
    found = []
    for name in (f"{program.tool.upper()}_LOG_LEVEL", "NOGAT_LOG_LEVEL"):
        run = _run(program, program.call, ((name, "no-such-level"),))
        if run.code != 2:
            found.append(f"{name}=no-such-level: {run.shown}")
    return found


def _check_settings(program: Program) -> list[str]:
    """Check that ``config show --json`` has the form of DEV-18.6."""
    if not program.settings:
        return []
    envelope, found = _envelope(program, _run(program, ("config", "show", "--json")))
    if found:
        return found
    result = envelope.get("result") or {}
    if result.get("schema", f"{program.tool}-config/1") != f"{program.tool}-config/1":
        found.append(f"the result is {result['schema']!r}")
    if not {"path", "exists"} <= (result.get("config_file") or {}).keys():
        found.append("config_file has no path and exists")
    for member, keys in (
        ("settings", {"key", "value", "source", "name"}),
        ("credentials", {"name", "state", "files", "source", "hidden"}),
    ):
        entries = result.get(member)
        if not isinstance(entries, list):
            found.append(f"{member} is no list")
            continue
        for entry in entries:
            if missing := sorted(keys - entry.keys()):
                found.append(f"an entry of {member} has no {', '.join(missing)}")
                break
    if "store" not in result:
        found.append("store is missing; it is null without a store")
    return found


def _check_old_names(program: Program) -> list[str]:
    """Check that an old name does what the new one does, and warns (AGI-3.20)."""
    found = []
    for name in program.old_names:
        envelope, wrong = _envelope(program, _run(program, (*name.call, "--json")))
        found += _named(name.old, wrong)
        run = _run(program, (*name.by_new_name, "--json"))
        current, other = _envelope(program, run)
        found += _named(f"{name.new} for {name.old}", other)
        if not wrong and not other and envelope.get("result") != current.get("result"):
            found.append(f"{name.old}: the result is not that of {name.new}")
        notices = [
            json.dumps(notice, ensure_ascii=False)
            for notice in envelope.get("notices") or []
            if notice.get("code") == "deprecated"
        ]
        if not wrong and not any(
            _says(notice, name.old) and _says(notice, name.new) for notice in notices
        ):
            found.append(f"{name.old}: no notice deprecated that names {name.new}")
        failed = _run(program, (*name.call, _NO_FLAG)).err.rstrip("\n")
        before = failed.rpartition("\n")[0]
        if not any(
            "deprecated" in line and _says(line, name.old) and _says(line, name.new)
            for line in before.splitlines()
        ):
            found.append(f"{name.old}: a failed run does not warn")
        shown = _run(program, (*_command(name.call), "--help")).out
        if not (_says(shown, name.old) and _says(shown, name.new)):
            found.append(f"{name.old}: --help does not name it with {name.new}")
    return found


CHECKS: Final[Mapping[str, Callable[[Program], list[str]]]] = MappingProxyType(
    {
        "json": _check_json,
        "unknown_command": _check_unknown_command,
        "unknown_option": _check_unknown_option,
        "short_flag": _check_short_flag,
        "repeated_option": _check_repeated_option,
        "missing_file": _check_missing_file,
        "general_flags": _check_general_flags,
        "log_flags": _check_log_flags,
        "box": _check_box,
        "version": _check_version,
        "help": _check_help,
        "language": _check_language,
        "colour": _check_colour,
        "plan": _check_plan,
        "log_level": _check_log_level,
        "settings": _check_settings,
        "old_names": _check_old_names,
    }
)
"""The checks by name."""


def problems(program: Program, check: str) -> list[str]:
    """Return what the program does against the convention in one check.

    Parameters
    ----------
    program : Program
        The project's program and its calls.
    check : str
        A name of ``CHECKS``.

    Returns
    -------
    list of str
        One sentence per problem; empty when the program keeps the rule. A run is
        made once, whatever number of checks reads it.
    """
    return CHECKS[check](program)
