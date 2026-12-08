"""Guide for AI agents (AGI section 8): AGENTS.md, llms.txt and the block, of the toy.

The guide is rendered from a tool's templates (``tests/toy/_data/agents/``) and its
:class:`~szkarpawa.Guide`: the tests check the size budgets (DOC-1.7), the structure
rules of the files (DOC-4.2, DOC-5.1), that every marker is filled, that the guide says
what the catalog says (commands, errors, schemas), that its flows really run, that a
stale flow or template stops the generator, that ``inject_block`` is idempotent and
that ``commands guide`` gives every format.

Ported from Hydrolog's ``tests/contract/test_agent_guide.py``; what it checks of its
own repository (the committed AGENTS.md and llms.txt, links, paths, the texts of its
templates) is Hydrolog's.
"""

from __future__ import annotations

import dataclasses
import re
import shlex
from importlib.resources import files
from typing import Any, get_args

import pytest

from szkarpawa import Tool
from szkarpawa.exceptions import (
    ERROR_CODES,
    ConflictError,
    InvalidParameterError,
    NotFoundError,
)
from szkarpawa.guide import (
    GUIDE_FORMATS,
    Flow,
    GuideFormat,
    Step,
    _checked,
    _render,
    agent_guide,
    block_markers,
    inject_block,
    principles,
)
from tests.toy import TOOL
from tests.toy.guide import GUIDE

BLOCK_BEGIN, BLOCK_END = block_markers(TOOL.name)
# The guides describe the listed commands: a replaced one (``calc sum``, the group
# ``legacy``) is left out (Nogat ECO-108).
COMMANDS = TOOL.listed_commands()
REPLACED = [command for command in TOOL.commands() if command.replaced_by]
# The guides describe the agent tools; ``view serve`` (a person starts it) is not one.
TOOLS = [command for command in COMMANDS if command.agent_tool]
GROUPS = list(dict.fromkeys(command.group for command in TOOLS))


def guide(format: str, tool: Tool = TOOL) -> str:
    return agent_guide(tool, format)  # type: ignore[arg-type]


def with_guide(**changes: Any) -> Tool:
    """The toy tool with its guide changed."""
    return dataclasses.replace(TOOL, guide=dataclasses.replace(GUIDE, **changes))


def section(markdown: str, heading: str) -> str:
    """Text of the ``## heading`` section, up to the next ``## `` heading."""
    start = markdown.index(f"\n## {heading}\n")
    end = markdown.find("\n## ", start + 1)
    return markdown[start : None if end < 0 else end]


def code_spans(markdown: str) -> list[str]:
    return re.findall(r"`([^`\n]+)`", markdown)


def llms_link_lines(markdown: str) -> list[int]:
    """Indexes of the lines that open a link list: an item with a Markdown link."""
    return [
        n
        for n, line in enumerate(markdown.splitlines())
        if re.match(r"- \[[^\]]+\]\(", line)
    ]


def index_lines(index: str) -> dict[str, list[str]]:
    """The ``- `` lines of the command index under the heading of each group."""
    lines: dict[str, list[str]] = {}
    group = ""
    for line in index.splitlines():
        heading = re.match(r"### \[(\w+):", line)
        if heading:
            group = heading[1]
            lines[group] = []
        elif line.startswith("- "):
            lines[group].append(line)
    return lines


def flow_lines(text: str) -> list[list[str]]:
    """The line of every step of every flow in the guide, flow by flow."""
    flows = section(text, "Typical flows")
    return [
        re.findall(r"^\d+\. `([^`]+)`", part, re.MULTILINE)
        for part in flows.split("\n### ")[1:]
    ]


def block_lines(block: str) -> list[str]:
    fence = re.search(r"```bash\n(.*?)\n```", block, re.DOTALL)
    assert fence is not None
    return fence.group(1).splitlines()


# --- the text ---------------------------------------------------------------------


@pytest.mark.parametrize("format", GUIDE_FORMATS)
def test_guide_is_plain_deterministic_english_text(format, tmp_path, monkeypatch):
    first = guide(format)
    monkeypatch.chdir(tmp_path)

    again = guide(format)

    assert again == first
    assert first.endswith("\n") and not first.endswith("\n\n")
    assert "\r" not in first
    assert all(line == line.rstrip() for line in first.splitlines())
    assert f"<!-- {TOOL.name}:" not in first  # every marker is filled
    assert not re.search(r"\{(?:opt|cmd):", first)  # every placeholder is filled
    assert len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", first)) <= 2
    assert str(tmp_path) not in first
    unlinked = re.sub(r"https://\S+", "", first)  # a link may carry a date
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b", unlinked)  # no generation date


# --- budgets (DOC-1.7) and structure (DOC-4.2, DOC-5.1) ----------------------------


def test_agents_md_stays_within_its_budget():
    text = guide("agents")

    assert len(text.splitlines()) <= 200
    assert len(text.encode("utf-8")) <= 16 * 1024


def test_llms_txt_text_before_the_first_link_list_stays_within_its_budget():
    text = guide("llms")
    first = (llms_link_lines(text) or [len(text.splitlines())])[0]

    assert len("\n".join(text.splitlines()[:first])) <= 8000


def test_the_block_stays_within_its_budget():
    assert len(guide("agents-md-block").splitlines()) <= 60


def test_llms_txt_has_the_llms_txt_structure():
    lines = guide("llms").splitlines()
    headings = [n for n, line in enumerate(lines) if line.startswith("#")]

    assert lines[0] == f"# {TOOL.title}"
    assert next(line for line in lines[1:] if line).startswith("> ")
    assert all(lines[n].startswith("## ") for n in headings[1:])
    # short paragraphs without headings between the summary and the first H2
    ends = [*headings[1:], len(lines)]
    assert all(not line.startswith("#") for line in lines[1 : ends[0]])
    for start, end in zip(headings[1:], ends[1:], strict=True):
        items = [line for line in lines[start + 1 : end] if line]
        assert items, lines[start]
        assert all(
            re.fullmatch(r"- \[[^\]]+\]\(https://[^)\s]+\): \S.*", item)
            for item in items
        ), items


def test_the_block_is_delimited_by_its_markers():
    block = guide("agents-md-block")

    assert (BLOCK_BEGIN, BLOCK_END) == ("<!-- BEGIN toy -->", "<!-- END toy -->")
    assert block.startswith(BLOCK_BEGIN + "\n")
    assert block.endswith("\n" + BLOCK_END + "\n")
    assert block.count(BLOCK_BEGIN) == block.count(BLOCK_END) == 1


def test_every_command_line_of_the_block_is_accepted_by_the_cli():
    lines = block_lines(guide("agents-md-block"))

    assert len(lines) == len(GUIDE.block_commands)
    for line, (name, options) in zip(lines, GUIDE.block_commands, strict=True):
        words = shlex.split(line)
        assert words[0] == TOOL.name and words[-1] == "--json"
        parsed = TOOL.parse_command(line)
        assert parsed.command == name
        assert parsed.run == {"json": True}
        assert TOOL.validate_command(name, parsed.options) == TOOL.validate_command(
            name, options
        )


# --- the catalog in the guide ------------------------------------------------------


def test_every_group_has_a_title_and_an_index_heading_linking_the_paths():
    index = section(guide("agents"), "Command index")
    headings = re.findall(r"^### (.+)$", index, re.MULTILINE)

    assert set(GUIDE.group_titles) == set(GROUPS), "every group needs its title"
    assert len(headings) == len(GROUPS)
    reference = re.search(r"^\[(\w+)\]: (\S+)$", index, re.MULTILINE)
    assert reference is not None
    assert reference[2] == GUIDE.paths_url
    for group, heading in zip(GROUPS, headings, strict=True):
        assert heading == f"[{group}: {GUIDE.group_titles[group]}][{reference[1]}]"


def test_without_a_page_of_paths_the_headings_are_plain():
    text = guide("agents", with_guide(paths_url=None))
    index = section(text, "Command index")

    assert re.findall(r"^### (.+)$", index, re.MULTILINE) == [
        f"{group}: {GUIDE.group_titles[group]}" for group in GROUPS
    ]
    assert not re.search(r"^\[\w+\]: ", index, re.MULTILINE)


def test_the_index_names_every_command_once_in_catalog_order():
    """A line per command; a compact group has one line that names all of them."""
    by_group = index_lines(section(guide("agents"), "Command index"))

    assert list(by_group) == GROUPS
    for group in GROUPS:
        commands = [c for c in TOOLS if c.group == group]
        if group in GUIDE.compact_groups:
            assert len(by_group[group]) == 1, group
            names = re.findall(
                r"`(\w+ [\w-]+)`", by_group[group][0].split(" (tools")[0]
            )
            assert names == [c.name for c in commands], group
        else:
            lines = [
                re.fullmatch(r"- `([^`]+)` \(`([^`]+)`\): (.+)", line)
                for line in by_group[group]
            ]
            assert all(lines), group
            assert [m.groups() for m in lines if m] == [
                (c.name, c.operation_id, c.summary) for c in commands
            ]


def test_a_command_that_is_no_agent_tool_is_not_in_the_guides():
    """``view serve`` is for a person: no index line and no group (ADR-0015)."""
    hidden = [command for command in COMMANDS if not command.agent_tool]
    assert hidden
    for format in GUIDE_FORMATS:
        text = guide(format)
        for command in hidden:
            assert command.name not in text, (format, command.name)
            assert command.operation_id not in text, (format, command.name)
    assert "`view`" not in guide("llms")


def test_a_replaced_command_and_its_group_are_not_in_the_guides():
    """``calc sum`` and ``legacy mean`` run, but no guide names them (ECO-108)."""
    assert {command.name for command in REPLACED} == {"calc sum", "legacy mean"}
    for format in GUIDE_FORMATS:
        text = guide(format)
        for command in REPLACED:
            assert command.name not in text, (format, command.name)
            assert command.operation_id not in text, (format, command.name)
        assert "legacy" not in text, format


@pytest.mark.parametrize(
    "changes",
    [
        {"example": ("calc sum", {"a": 1, "b": 2})},
        {"block_commands": (("legacy mean", {"values": [1, 2]}),)},
        {"principles": ("Use `{cmd:calc sum}`.",)},
    ],
    ids=["example", "block", "rule"],
)
def test_a_guide_that_names_a_replaced_command_stops_the_generator(changes):
    format = "agents-md-block" if "block_commands" in changes else "agents"
    with pytest.raises(ValueError, match="calc sum|legacy mean"):
        guide(format, with_guide(**changes))


def test_every_compact_group_is_a_group_of_the_catalog():
    """A typo in ``compact_groups`` would silently keep a group at one line each."""
    assert set(GUIDE.compact_groups) <= set(GROUPS)
    for group, purpose in GUIDE.compact_groups.items():
        assert purpose and "\n" not in purpose, group


def test_an_operation_id_is_the_tool_prefix_of_its_group_and_the_verb():
    """What the line of a compact group promises: ``toy_<group>_<verb>``."""
    for command in COMMANDS:
        verb = command.subcommand.replace("-", "_")
        assert command.operation_id == f"{TOOL.name}_{command.group}_{verb}"


def test_a_compact_group_has_one_index_line_for_all_its_commands():
    plain = guide("agents")
    normal = index_lines(section(plain, "Command index"))
    tool = with_guide(
        compact_groups={**GUIDE.compact_groups, "calc": "add, divide, average, scale"}
    )

    text = guide("agents", tool)
    by_group = index_lines(section(text, "Command index"))

    calc = [c for c in COMMANDS if c.group == "calc"]
    assert len(calc) > 1 and len(by_group["calc"]) == 1
    line = by_group["calc"][0]
    assert re.findall(r"`(calc [\w-]+)`", line.split(" (tools")[0]) == [
        c.name for c in calc
    ]
    assert "`toy_calc_<verb>`" in line and "`commands list`" in line
    assert line.endswith(": add, divide, average, scale; summaries: `commands list`.")
    assert {k: v for k, v in by_group.items() if k != "calc"} == {
        k: v for k, v in normal.items() if k != "calc"
    }
    assert len(text.encode("utf-8")) < len(plain.encode("utf-8"))


def test_error_table_is_the_registry():
    text = guide("agents")
    table = [
        re.split(r"(?<!\\) \| ", line[2:-2])
        for line in text.splitlines()
        if line.startswith("| `")
    ]
    codes = [code for code in ERROR_CODES if code in GUIDE.error_advice]

    assert set(GUIDE.error_advice) <= set(ERROR_CODES)
    assert {code for c in COMMANDS for code in c.errors} <= set(GUIDE.error_advice)
    assert [(cells[0], cells[1]) for cells in table] == [
        (f"`{code}`", str(ERROR_CODES[code].exit_code)) for code in codes
    ]
    assert all(cells[2] for cells in table)
    for code in codes:
        assert f"`{code}` ({ERROR_CODES[code].exit_code})" in guide("llms")


def test_schema_names_are_the_current_ones():
    allowed = {TOOL.schema(kind) for kind in ("result", "error", "commands")}

    for format in GUIDE_FORMATS:
        mentioned = set(re.findall(r"toy-(?:result|error|commands)/\d+", guide(format)))
        assert mentioned <= allowed
    assert TOOL.schema("error") in guide("llms")


# --- the rules ---------------------------------------------------------------------


def test_agents_md_carries_every_rule_in_order():
    rules = principles(TOOL)
    expected = "\n".join(f"{n}. {rule}" for n, rule in enumerate(rules, start=1))

    assert len(rules) == len(GUIDE.principles)
    assert f"\n{expected}\n" in guide("agents")


def test_the_rules_name_options_and_commands_of_the_catalog():
    """``{opt:...}`` and ``{cmd:...}`` are replaced by names that exist."""
    assert _checked("`{opt:input_file}` `{cmd:calc add}`", COMMANDS) == (
        "`input_file` `calc add`"
    )
    with pytest.raises(ValueError):
        _checked("{opt:no_such_option}", COMMANDS)
    with pytest.raises(ValueError):
        _checked("{cmd:calc nope}", COMMANDS)
    for rule in principles(TOOL):
        assert "{" not in rule


def test_a_rule_naming_an_unknown_option_stops_the_generator():
    tool = with_guide(principles=("Give `{opt:no_such_option}`.",))

    with pytest.raises(ValueError):
        principles(tool)
    with pytest.raises(ValueError):
        guide("agents", tool)


def test_a_tool_without_a_guide_has_no_rules_and_no_guide():
    tool = dataclasses.replace(TOOL, guide=None)

    assert principles(tool) == ()
    with pytest.raises(ValueError):
        guide("agents", tool)


# --- the flows ---------------------------------------------------------------------

COMMAND_STEPS = [
    pytest.param(
        flow_index, step_index, id=f"flow{flow_index + 1}-step{step_index + 1}"
    )
    for flow_index, flow in enumerate(GUIDE.flows)
    for step_index, step in enumerate(flow.steps)
    if step.command is not None
]


def test_every_flow_step_is_listed_with_its_line():
    lines = flow_lines(guide("agents"))

    assert [len(flow) for flow in lines] == [len(flow.steps) for flow in GUIDE.flows]


@pytest.mark.parametrize(("flow_index", "step_index"), COMMAND_STEPS)
def test_the_cli_accepts_the_line_of_a_flow_step_and_means_the_same_options(
    flow_index, step_index
):
    step = GUIDE.flows[flow_index].steps[step_index]
    line = flow_lines(guide("agents"))[flow_index][step_index]

    assert shlex.split(line)[: 1 + len(step.command.split())] == [
        TOOL.name,
        *step.command.split(),
    ]
    parsed = TOOL.parse_command(line)

    assert parsed.command == step.command
    assert TOOL.validate_command(step.command, parsed.options) == (
        TOOL.validate_command(step.command, step.options)
    )


@pytest.mark.parametrize("number", range(1, len(GUIDE.flows) + 1))
def test_every_flow_runs_and_has_the_result_fields_its_notes_name(number):
    """The commands of a flow, in order; ``result.<field>`` of a note is there."""
    ran = 0
    for step in GUIDE.flows[number - 1].steps:
        if step.command is None:
            continue
        envelope = TOOL.run_command(step.command, step.options).to_dict()
        ran += 1

        assert envelope["status"] == "ok"
        for field in re.findall(r"`result\.(\w+)`", step.note):
            assert field in envelope["result"], (step.command, field)
    assert ran


def test_an_external_step_is_shown_as_its_line_of_a_known_tool():
    external = [s for f in GUIDE.flows for s in f.steps if s.external is not None]
    lines = [line for flow in flow_lines(guide("agents")) for line in flow]

    assert external
    for step in external:
        assert shlex.split(step.external)[0] in GUIDE.external_tools
        assert step.external in lines


def test_a_step_is_a_command_or_a_line_of_another_tool():
    with pytest.raises(ValueError):
        Step("a")
    with pytest.raises(ValueError):
        Step("a", command="calc add", external="other x")


def test_a_stale_flow_stops_the_generator():
    """A renamed option or command is an error at generation, not a stale example."""
    wrong_option = Flow("t", "i", (Step("n", "calc add", {"a": 1, "addend_x": 1}),))
    wrong_command = Flow("t", "i", (Step("n", "calc nope", {}),))
    wrong_tool = Flow("t", "i", (Step("n", external="curl x"),))

    for flow, error in (
        (wrong_option, InvalidParameterError),
        (wrong_command, NotFoundError),
        (wrong_tool, ValueError),
    ):
        with pytest.raises(error):
            guide("agents", with_guide(flows=(flow,)))


@pytest.mark.parametrize(
    "changes",
    [
        {"example": ("calc add", {"a": 1, "c": 2})},
        {"block_commands": (("calc add", {"nonsense": 1}),)},
    ],
    ids=["example", "block_commands"],
)
def test_a_stale_example_stops_the_generator(changes):
    tool = with_guide(**changes)

    with pytest.raises(InvalidParameterError):
        for format in GUIDE_FORMATS:
            guide(format, tool)


def test_an_error_code_without_a_description_stops_the_generator():
    with pytest.raises(ValueError):
        guide("agents", with_guide(error_advice={}))


def test_a_description_of_an_unknown_error_code_stops_the_generator():
    tool = with_guide(error_advice={**GUIDE.error_advice, "no_such_code": "x"})

    with pytest.raises(ValueError):
        guide("agents", tool)


def test_a_group_without_a_title_is_shown_by_its_name():
    """A new group must not break the guide; the test above requires its title."""
    assert "\n### [calc: calc][paths]\n" in guide("agents", with_guide(group_titles={}))


# --- names in the guide ------------------------------------------------------------


@pytest.mark.parametrize("format", GUIDE_FORMATS)
def test_commands_named_in_the_guide_exist(format):
    names = {command.name for command in COMMANDS}
    mentioned = set()
    for span in code_spans(guide(format)):
        words = span.split()
        if words[:1] == [TOOL.name] and len(words) > 2 and words[1] in GROUPS:
            mentioned.add(f"{words[1]} {words[2]}")
        elif len(words) == 2 and words[0] in GROUPS:
            mentioned.add(span)

    assert mentioned or format != "agents"
    assert mentioned <= names, sorted(mentioned - names)


# --- templates and the engine ------------------------------------------------------


def test_render_replaces_markers_and_rejects_unknown_or_repeated_blocks():
    blocks = {"one": lambda: "1.0", "many": lambda: "a\nb"}

    assert _render(TOOL, "v<!-- toy:one -->\n<!-- toy:many -->\nend\n", blocks) == [
        "v1.0\n",
        "a\n",
        "b\n",
        "end\n",
    ]
    for template in (
        "<!-- toy:nothing -->\n",
        "<!-- toy:one -->\n<!-- toy:one -->\n",
        "x <!-- toy:many -->\n",
    ):
        with pytest.raises(ValueError):
            _render(TOOL, template, blocks)


def test_the_markers_of_another_tool_stay():
    blocks = {"one": lambda: "1.0"}

    assert _render(TOOL, "<!-- other:one -->\n", blocks) == ["<!-- other:one -->\n"]


def test_the_tool_has_a_template_per_format():
    package, *parts = GUIDE.templates
    directory = files(package).joinpath(*parts)
    templates = sorted(
        entry.name for entry in directory.iterdir() if entry.name.endswith(".md")
    )

    assert templates == sorted(f"{format}.md" for format in GUIDE_FORMATS)


# --- the guide API -----------------------------------------------------------------


def test_unknown_format_is_a_validation_error():
    with pytest.raises(InvalidParameterError) as caught:
        guide("html")

    assert caught.value.details["option"] == "format"
    assert caught.value.details["reason"] == "choice"


def test_declared_formats_are_the_guide_formats():
    format_option = TOOL.get_command("commands guide").option("format")

    assert (
        set(format_option.choices) == set(get_args(GuideFormat)) == set(GUIDE_FORMATS)
    )


# --- commands guide ----------------------------------------------------------------


@pytest.mark.parametrize("format", GUIDE_FORMATS)
def test_commands_guide_gives_the_guide_of_each_format(format):
    envelope = TOOL.run_command("commands guide", {"format": format}).to_dict()

    assert envelope["status"] == "ok"
    assert envelope["result"] == {
        "schema": TOOL.schema("guide"),
        "format": format,
        "text": guide(format),
    }


def test_commands_guide_gives_agents_md_by_default():
    envelope = TOOL.run_command("commands guide").to_dict()

    assert envelope["result"]["format"] == "agents"


@pytest.mark.parametrize("format", GUIDE_FORMATS)
def test_commands_guide_writes_the_bytes_of_the_generator(format, tmp_path):
    """``commands guide --format F --output FILE`` regenerates a derived file."""
    target = tmp_path / "docs" / "guide.md"

    envelope = TOOL.run_command(
        "commands guide", {"format": format, "output": str(target)}
    ).to_dict()

    assert target.read_bytes() == guide(format).encode("utf-8")
    assert [item["path"] for item in envelope["result"]["files"]] == [
        str(target.resolve())
    ]


def test_commands_guide_injects_the_block_and_again_changes_nothing(tmp_path):
    target = tmp_path / "AGENTS.md"
    target.write_text("# Project\n\nOwn rules.\n", encoding="utf-8")
    options = {"format": "agents-md-block", "inject": str(target)}

    TOOL.run_command("commands guide", options)
    once = target.read_text(encoding="utf-8")
    TOOL.run_command("commands guide", options)

    assert once == inject_block(TOOL, "# Project\n\nOwn rules.\n", BLOCK)
    assert target.read_text(encoding="utf-8") == once


def test_commands_guide_injects_into_a_missing_file(tmp_path):
    target = tmp_path / "AGENTS.md"

    TOOL.run_command(
        "commands guide", {"format": "agents-md-block", "inject": str(target)}
    )

    assert target.read_text(encoding="utf-8") == BLOCK


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"format": "agents", "inject": "AGENTS.md"}, "not_applicable"),
        (
            {"format": "agents-md-block", "inject": "AGENTS.md", "output": "b.md"},
            "one_of",
        ),
    ],
    ids=["inject without the block", "inject and output"],
)
def test_commands_guide_refuses_inject_where_it_does_not_apply(
    options, reason, tmp_path
):
    with pytest.raises(InvalidParameterError) as caught:
        TOOL.run_command(
            "commands guide",
            {k: str(tmp_path / v) if k != "format" else v for k, v in options.items()},
        )

    assert caught.value.details["reason"] == reason
    assert not list(tmp_path.iterdir())


def test_commands_guide_with_check_plans_and_writes_nothing(tmp_path):
    target = tmp_path / "AGENTS.md"

    envelope = TOOL.check_command(
        "commands guide", {"format": "agents", "output": str(target)}
    ).to_dict()

    assert envelope["check"] is True
    assert envelope["result"]["targets"][0]["action"] == "write"
    assert not target.exists()


def test_commands_guide_keeps_an_existing_file_without_force(tmp_path):
    target = tmp_path / "AGENTS.md"
    target.write_text("mine", encoding="utf-8")

    with pytest.raises(ConflictError) as caught:
        TOOL.run_command("commands guide", {"output": str(target)})

    assert caught.value.code == "conflict"
    assert target.read_text(encoding="utf-8") == "mine"
    TOOL.run_command("commands guide", {"output": str(target), "force": True})
    assert target.read_text(encoding="utf-8") == guide("agents")


# --- inject_block (AGI-8.2) --------------------------------------------------------


BLOCK = guide("agents-md-block")


def test_a_block_is_appended_to_a_file_without_it():
    existing = "# Project\n\nOwn rules.\n"

    injected = inject_block(TOOL, existing, BLOCK)

    assert injected.startswith(existing + "\n")
    assert injected.endswith(BLOCK)


def test_a_block_goes_into_an_empty_file_as_it_is():
    assert inject_block(TOOL, "", BLOCK) == BLOCK


def test_an_existing_block_is_replaced_and_the_text_around_it_stays():
    old = f"{BLOCK_BEGIN}\nstale\n{BLOCK_END}"
    existing = f"# Project\n\n{old}\n\n## Other\n\nText.\n"

    injected = inject_block(TOOL, existing, BLOCK)

    assert "stale" not in injected
    assert injected == f"# Project\n\n{BLOCK.rstrip()}\n\n## Other\n\nText.\n"


def test_the_block_of_another_tool_stays():
    other = "<!-- BEGIN other -->\nkept\n<!-- END other -->\n"

    injected = inject_block(TOOL, other, BLOCK)

    assert injected == f"{other}\n{BLOCK}"


@pytest.mark.parametrize(
    "existing",
    ["", "# Project\n", f"# P\n\n{BLOCK_BEGIN}\nold\n{BLOCK_END}\n\nTail\n"],
    ids=["empty", "without block", "with block"],
)
def test_injecting_twice_changes_nothing(existing):
    once = inject_block(TOOL, existing, BLOCK)

    assert inject_block(TOOL, once, BLOCK) == once
    assert once.count(BLOCK_BEGIN) == once.count(BLOCK_END) == 1
