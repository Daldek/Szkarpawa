"""Tests for the atomic writing shared by the writers of a tool.

A command that writes a file (``files write`` of the toy, ``commands guide --output``)
writes it aside and renames it over the target. The MCP server runs the calls in
worker threads of one process, so two calls may write the same file: a temporary name
that held only the process id made the second call fail with ``[Errno 2] No such file
or directory: '.<name>.<pid>.tmp'`` after the first one had renamed the shared file.
"""

import os
import threading
import time
from pathlib import Path

import pytest

from nogat_core import _atomic
from nogat_core._atomic import atomic_output, staging_directory, staging_name
from nogat_core.exceptions import NogatCoreError
from tests.toy import TOOL


class TestAtomicOutput:
    """The helper: a unique temporary file beside the target, renamed on success."""

    def test_the_content_appears_at_the_target_and_nothing_else_is_left(self, tmp_path):
        target = tmp_path / "report.md"

        with atomic_output(target) as temporary:
            temporary.write_text("new", encoding="utf-8")
            assert not target.exists()  # nothing is visible before the rename

        assert target.read_text(encoding="utf-8") == "new"
        assert [path.name for path in tmp_path.iterdir()] == ["report.md"]

    def test_the_temporary_file_is_a_hidden_sibling_of_the_target(self, tmp_path):
        target = tmp_path / "report.md"

        with atomic_output(target) as temporary:
            temporary.write_text("new", encoding="utf-8")
            assert temporary.parent == tmp_path
            assert temporary.name.startswith(".report.md.")
            assert temporary.name.endswith(".tmp")

    def test_an_existing_file_stays_until_the_block_succeeds(self, tmp_path):
        target = tmp_path / "report.md"
        target.write_text("old", encoding="utf-8")

        with atomic_output(target) as temporary:
            temporary.write_text("new", encoding="utf-8")
            assert target.read_text(encoding="utf-8") == "old"

        assert target.read_text(encoding="utf-8") == "new"

    def test_a_failing_block_keeps_the_old_file_and_removes_the_temporary_one(
        self, tmp_path
    ):
        target = tmp_path / "report.md"
        target.write_text("old", encoding="utf-8")

        with (
            pytest.raises(RuntimeError, match="boom"),
            atomic_output(target) as temporary,
        ):
            temporary.write_text("partial", encoding="utf-8")
            raise RuntimeError("boom")

        assert target.read_text(encoding="utf-8") == "old"
        assert [path.name for path in tmp_path.iterdir()] == ["report.md"]

    def test_missing_directories_are_created(self, tmp_path):
        target = tmp_path / "a" / "b" / "report.md"

        with atomic_output(target) as temporary:
            temporary.write_text("new", encoding="utf-8")

        assert target.read_text(encoding="utf-8") == "new"

    def test_a_directory_that_cannot_be_created_is_an_oserror(self, tmp_path):
        blocker = tmp_path / "blocker"
        blocker.write_text("a file where a directory is needed", encoding="utf-8")

        with pytest.raises(OSError), atomic_output(blocker / "report.md"):
            pytest.fail("the block must not run")

    def test_calls_in_several_threads_get_their_own_temporary_files(self, tmp_path):
        """All the temporary files exist at the same moment: their names differ.

        With a name made of the process id only every thread would write, and then
        rename, the same file.
        """
        target = tmp_path / "report.md"
        workers = 8
        all_inside = threading.Barrier(workers, timeout=30)
        names: list[Path] = []
        errors: list[BaseException] = []

        def write() -> None:
            try:
                with atomic_output(target) as temporary:
                    temporary.write_text(threading.current_thread().name)
                    all_inside.wait()
                    names.append(temporary)
            except BaseException as exc:  # reported by the assertion
                errors.append(exc)

        threads = [
            threading.Thread(target=write, name=f"writer-{n}") for n in range(workers)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert errors == []
        assert len(set(names)) == workers
        assert [path.name for path in tmp_path.iterdir()] == ["report.md"]
        assert target.read_text() in {f"writer-{n}" for n in range(workers)}


class TestRefusedReplacement:
    """Windows refuses a move over a file that another writer holds, for a moment."""

    @staticmethod
    def refusing(monkeypatch, times):
        """Make ``os.replace`` refuse ``times`` times, as Windows does.

        Returns the targets of its calls.
        """
        calls = []
        replace = os.replace

        def refuse(source, target):
            calls.append(target)
            if len(calls) <= times:
                raise PermissionError(13, "Access is denied", str(target))
            replace(source, target)

        monkeypatch.setattr(_atomic.os, "replace", refuse)
        return calls

    def test_windows_waits_until_the_other_writer_is_done(self, tmp_path, monkeypatch):
        monkeypatch.setattr(_atomic, "_WINDOWS", True)
        calls = self.refusing(monkeypatch, times=3)
        target = tmp_path / "report.md"
        target.write_text("old", encoding="utf-8")

        with atomic_output(target) as temporary:
            temporary.write_text("new", encoding="utf-8")

        assert len(calls) == 4
        assert target.read_text(encoding="utf-8") == "new"
        assert [path.name for path in tmp_path.iterdir()] == ["report.md"]

    @pytest.mark.parametrize("windows", [True, False])
    def test_a_lasting_refusal_is_raised_and_keeps_the_old_file(
        self, tmp_path, monkeypatch, windows
    ):
        """On Windows after the patience, elsewhere at once."""
        monkeypatch.setattr(_atomic, "_WINDOWS", windows)
        monkeypatch.setattr(_atomic, "_REPLACE_PATIENCE_S", 0.05)
        calls = self.refusing(monkeypatch, times=1000)
        target = tmp_path / "report.md"
        target.write_text("old", encoding="utf-8")

        with pytest.raises(PermissionError), atomic_output(target) as temporary:
            temporary.write_text("new", encoding="utf-8")

        assert (len(calls) > 1) is windows
        assert target.read_text(encoding="utf-8") == "old"
        assert [path.name for path in tmp_path.iterdir()] == ["report.md"]


def _race(command, options_of, tmp_path, *, workers=4, rounds=12):
    """Errors of ``workers`` threads that run ``command`` on one output at once.

    Each round uses a new directory, so the calls of a round race for one target and
    the rounds do not influence each other.
    """
    errors = []
    outputs = []
    for number in range(rounds):
        output = tmp_path / f"round{number}" / "output"
        outputs.append(output)
        start = threading.Barrier(workers, timeout=30)

        def call(target=output, barrier=start) -> None:
            barrier.wait()
            try:
                TOOL.run_command(command, options_of(target))
            except NogatCoreError as exc:
                errors.append(f"{type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=call) for _ in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    return errors, outputs


class TestConcurrentWriters:
    """Four threads replace the same file at once (``force``), as MCP calls do."""

    def test_files_write(self, tmp_path):
        def options(target):
            return {"text": "hello", "output": str(target), "force": True}

        errors, outputs = _race("files write", options, tmp_path)

        assert errors == []
        for output in outputs:
            assert output.read_text(encoding="utf-8") == "hello"
            assert [path.name for path in output.parent.iterdir()] == [output.name]

    def test_commands_guide(self, tmp_path):
        errors, outputs = _race(
            "commands guide",
            lambda target: {"format": "llms", "output": str(target), "force": True},
            tmp_path,
        )

        assert errors == []
        for output in outputs:
            assert output.read_text(encoding="utf-8").startswith("# Toy")
            assert [path.name for path in output.parent.iterdir()] == [output.name]


class TestStagingDirectory:
    """A write of several files stages them first and leaves nothing of its own."""

    def test_the_staging_is_named_after_the_tool(self):
        assert staging_name("toy") == ".toy-incoming"

    def test_the_staging_is_a_new_directory_of_the_run_inside_the_output_directory(
        self, tmp_path
    ):
        with staging_directory(tmp_path / "out", "toy") as staging:
            assert staging.parent == tmp_path / "out" / staging_name("toy")
            assert staging.is_dir()
            assert list(staging.iterdir()) == []
            host, pid, token = staging.name.rsplit("_", 2)
            assert (pid, len(token)) == (str(os.getpid()), 8)
            assert host

    def test_it_is_removed_with_its_parent_when_the_block_ends(self, tmp_path):
        with staging_directory(tmp_path / "out", "toy") as staging:
            (staging / "a.csv").write_text("x", encoding="utf-8")

        assert list((tmp_path / "out").iterdir()) == []  # the directory stays, empty

    def test_it_is_removed_after_an_error_and_after_an_interrupt(self, tmp_path):
        for error in (RuntimeError("boom"), KeyboardInterrupt()):
            with (
                pytest.raises(type(error)),
                staging_directory(tmp_path, "toy") as staging,
            ):
                (staging / "a.csv").write_text("x", encoding="utf-8")
                raise error

            assert list(tmp_path.iterdir()) == []

    def test_a_file_moved_into_place_stays_when_the_block_ends(self, tmp_path):
        with staging_directory(tmp_path, "toy") as staging:
            (staging / "a.csv").write_text("x", encoding="utf-8")
            os.replace(staging / "a.csv", tmp_path / "a.csv")

        assert [path.name for path in tmp_path.iterdir()] == ["a.csv"]

    def test_two_runs_in_one_directory_do_not_meet(self, tmp_path):
        with staging_directory(tmp_path, "toy") as first:
            with staging_directory(tmp_path, "toy") as second:
                assert first != second
            assert first.is_dir()  # the other run's end does not remove its staging

        assert list(tmp_path.iterdir()) == []

    def test_the_leftover_of_a_killed_run_goes_after_a_day_and_a_fresh_one_stays(
        self, tmp_path
    ):
        parent = tmp_path / staging_name("toy")
        old, fresh = parent / "host_1_old", parent / "host_2_fresh"
        for leftover in (old, fresh):
            leftover.mkdir(parents=True)
            (leftover / "a.csv").write_text("x", encoding="utf-8")
        two_days_ago = time.time() - 2 * 24 * 3600.0
        os.utime(old, (two_days_ago, two_days_ago))

        with staging_directory(tmp_path, "toy"):
            assert not old.exists()
            assert fresh.is_dir()

        assert fresh.is_dir()  # still there: the parent is not empty

    def test_nothing_but_the_staging_is_created_or_deleted(self, tmp_path):
        (tmp_path / "keep.csv").write_text("x", encoding="utf-8")

        with staging_directory(tmp_path, "toy"):
            pass

        assert [path.name for path in tmp_path.iterdir()] == ["keep.csv"]
