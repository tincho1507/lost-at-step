"""Pick what a reviewer sees of a run: the final claim and what happened after the last fix.

The same rule for every run. It never looks at raven-1's answers or at the outcome.

- Last relevant change: the last successful change to source code, from the editor or the shell.
  Tests and the agent's own check scripts do not count. Documentation counts only when the run
  never changed source code.
- After it, show every command that runs something. Only commands that just read files, or that
  only change files, are left out.
- Also show changes to tests and check scripts after it, including deletions.
"""

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

EDITS = {"create", "str_replace", "insert", "undo_edit"}
DOCS = {".md", ".rst", ".txt"}
CHECK_NAME = re.compile(
    r"(^|[_\-.])(tests?|conftest|repro\w*|debug\w*|demo\w*|verif\w*|valid\w*|check\w*|examples?|"
    r"edge|final|comprehensive|simple|tmp|temp|scratch)([_\-.]|$)",
    re.IGNORECASE,
)
TEST_DIRS = {"test", "tests", "testing", "tmp"}
READ_ONLY = set(
    "cd ls cat head tail grep egrep rg find wc pwd echo printf which file tree diff sort uniq cut "
    "awk less more stat du env export source set true sleep read test [ type mkdir touch "
    "pip pip3 apt-get unzip md5sum wget chmod for done fi".split()
)
READ_ONLY_GIT = {"status", "diff", "log", "show", "branch", "blame", "add", "commit", "config"}
CHANGES_GIT = {"checkout", "restore", "stash", "reset", "revert", "apply", "clean", "rm", "mv"}
CHANGES_FILES = {"rm", "mv", "cp", "patch", "tee"}
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n\s*\2\s*(?=\n|$)", re.DOTALL)
REDIRECT = re.compile(r"(?<![0-9&>])>>?\s*(?!&|/dev/)([^\s;&|<>()]+)")
FAILURE = re.compile(
    r"\bFAILED\b|\bERRORS?\b|\bfail(ed|ures?|s|ing)?\b|Error\b|Exception\b|Traceback|✗|❌",
    re.IGNORECASE,
)

# Lines the tool adds to every output.
FOOTER = ("[Current working directory:", "[Python interpreter:", "[Command finished with exit code")


@dataclass
class Event:
    """One thing the agent did. ``kind`` is run, source, docs or check."""

    step: int
    kind: str
    title: str
    detail: str
    output: str


def text_of(message: dict[str, Any]) -> str:
    """Return the text of a message, never None."""
    return message["content"] or ""


def steps(trajectory: list[dict[str, Any]]) -> list[tuple[int, str, dict[str, Any], str]]:
    """List (step, tool, arguments, output) for every tool call. A step is one agent message."""
    outputs = {m["tool_call_id"]: text_of(m) for m in trajectory if m["role"] == "tool"}
    found = []
    number = 0
    for message in trajectory:
        if message["role"] != "assistant":
            continue
        number += 1
        for call in message["tool_calls"] or []:
            function = call["function"]
            arguments = json.loads(function["arguments"])
            found.append((number, function["name"], arguments, outputs.get(call["id"], "")))
    return found


def is_check_file(path: str, created: set[str]) -> bool:
    """Tell tests and the agent's own check scripts from source code."""
    pure = PurePosixPath(path)
    parts = pure.parts
    if parts[:2] == ("/", "workspace"):  # /workspace/<repository>/...
        parts = parts[3:]
    if TEST_DIRS & {part.lower() for part in parts[:-1]} or path.startswith("/tmp"):
        return True
    if re.match(r"tests?[_.]|conftest", pure.name) or re.search(r"_tests?\.\w+$", pure.name):
        return True
    # A file the agent made counts as a check script when it sits at the top of the repository
    # or is named like one.
    made = path in created or pure.name in {PurePosixPath(p).name for p in created}
    return made and (len(parts) <= 1 or bool(CHECK_NAME.search(pure.stem)))


def shell_parts(command: str) -> tuple[list[list[str]], list[str]]:
    """Split a shell command into simple commands and redirection targets."""
    bare = HEREDOC.sub(r"<<HEREDOC \3", command)
    quoted_out = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "Q", bare, flags=re.DOTALL)
    targets = REDIRECT.findall(quoted_out)
    try:
        lexer = shlex.shlex(bare.replace("\n", " ; "), posix=True, punctuation_chars=";&|()<>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:  # Unbalanced quotes: treat it as something that runs.
        return [["?"]], targets
    commands: list[list[str]] = [[]]
    for token in tokens:
        if token and set(token) <= set(";&|()"):
            commands.append([])
        else:
            commands[-1].append(token)
    cleaned = []
    for words in commands:
        # Skip VARIABLE=value, shell keywords and wrappers that come before the real command.
        while words and (re.match(r"^\w+=", words[0]) or words[0] in {"do", "then", "if", "xargs"}):
            words = words[1:]
        if words:
            cleaned.append(words)
    return cleaned, targets


def is_plain_file(path: str) -> bool:
    """Tell one named file from folders, wildcards and check scripts."""
    pure = PurePosixPath(path)
    return bool(pure.suffix) and "*" not in path and not CHECK_NAME.search(pure.stem)


def classify_shell(command: str) -> tuple[bool, list[str], bool]:
    """Return (runs something, changed paths, changes the whole working tree)."""
    commands, changed = shell_parts(command)
    runs = whole_tree = False
    for words in commands:
        name, rest = PurePosixPath(words[0]).name, words[1:]
        plain = [w for w in rest if not w.startswith("-") and not set(w) <= set("<>&0123456789")]
        if name == "git" and plain:
            action = plain[0]
            if action in CHANGES_GIT:
                paths = [w for w in plain[1:] if "/" in w or "." in w]
                changed += paths
                whole_tree |= not paths and "list" not in plain and "-b" not in rest
            elif action not in READ_ONLY_GIT:
                runs = True
        elif name in {"sed", "perl"}:
            if any(re.match(r"-\w*i", w) for w in rest):
                changed += plain[1:] or plain
        elif name == "rm":
            # Clean-up of folders, wildcards and check scripts is not a change to source code.
            changed += [w if is_plain_file(w) else f"/tmp/{w.lstrip('/')}" for w in plain]
        elif name in CHANGES_FILES:
            changed += plain
        elif name not in READ_ONLY:
            runs = True
    return runs, changed, whole_tree


def absolute(path: str, directory: str) -> str:
    """Resolve a shell path against the directory the command ran in."""
    return path if path.startswith("/") else str(PurePosixPath(directory) / path)


def events(trajectory: list[dict[str, Any]]) -> list[Event]:
    """List every run and every change of a trajectory, in order."""
    created: set[str] = set()
    opened: set[str] = set()  # Files seen in the editor, to tell real files from scratch copies.
    found: list[Event] = []
    directory = "/workspace"
    for step, tool, arguments, output in steps(trajectory):
        if tool == "str_replace_editor":
            opened.add(arguments.get("path", ""))
        if tool == "str_replace_editor" and arguments.get("command") in EDITS:
            action, path = arguments["command"], arguments.get("path", "")
            if output.lstrip().startswith(("ERROR", "Error", "Invalid", "No replacement")):
                continue
            if action == "create":
                created.add(path)
                detail = f"(new file)\n{arguments.get('file_text') or ''}"
            else:
                old = arguments.get("old_str") or ""
                new = arguments.get("new_str") or ""
                detail = f"--- before\n{old}\n+++ after\n{new}"
            kind = "check" if is_check_file(path, created) else "source"
            if PurePosixPath(path).suffix in DOCS:
                if kind == "check":
                    continue  # A summary the agent wrote for itself.
                kind = "docs"
            found.append(Event(step, kind, f"{action} {path}", detail, ""))
        elif tool == "execute_bash":
            command = arguments.get("command", "")
            moved = re.match(r"\s*cd\s+(\S+)", command)
            if moved:
                directory = absolute(moved[1], directory)
            is_reply = str(arguments.get("is_input", "false")).lower() == "true"
            runs, changed, whole_tree = classify_shell(command)
            runs = runs or is_reply or not command.strip()
            paths = [absolute(p, directory) for p in changed]
            if ">" in command:  # Files written from the shell are the agent's own if new names.
                created.update(p for p in paths if CHECK_NAME.search(PurePosixPath(p).stem))
            code = [p for p in paths if PurePosixPath(p).suffix not in DOCS | {".log", ".out"}]
            in_place = re.search(r"\bsed\b|\bperl\b|\bgit\b", command) is not None
            source = whole_tree or any(
                not is_check_file(p, created) and (in_place or p in opened) for p in code
            )
            if source:
                found.append(Event(step, "source", "shell change", command, output))
            elif code:
                found.append(Event(step, "check", "shell change", command, output))
            if runs:
                found.append(Event(step, "run", "command", command, output))
            directory = working_directory(output) or directory
    return found


def working_directory(output: str) -> str | None:
    """Read the working directory that the tool prints after each command."""
    match = re.search(r"\[Current working directory: (.+?)\]", output)
    return match[1] if match else None


def final_claim(trajectory: list[dict[str, Any]]) -> tuple[int, str]:
    """Return the step and the literal text of the finish message."""
    step, tool, arguments, _ = steps(trajectory)[-1]
    if tool != "finish":
        raise ValueError("the run does not end with a finish call")
    return step, arguments["message"]


def after_last_change(trajectory: list[dict[str, Any]]) -> tuple[Event | None, list[Event]]:
    """Return the last relevant change, then every run and check edit after it.

    A command that changes source code and also runs something shows its output too.
    """
    found = events(trajectory)
    kinds = [e.kind for e in found]
    wanted = "source" if "source" in kinds else "docs"
    last = max((i for i, kind in enumerate(kinds) if kind == wanted), default=-1)
    later = [e for e in found[last + 1 :] if e.kind != "docs"]
    return (found[last] if last >= 0 else None), later


def output_lines(output: str) -> list[str]:
    """Split an output into lines, without the lines the tool adds and without blank ones."""
    lines = []
    for line in output.splitlines():
        if line.strip() and not line.startswith((*FOOTER, "[The command completed with exit")):
            lines.append(re.sub(r"([ =_*-])\1{19,}", lambda m: m[1] * 8, line).rstrip())
    return lines


def exit_code(output: str) -> str:
    """Read the exit code the tool reports, or say that there is none."""
    codes = re.findall(r"\[The command completed with exit code (-?\d+)\.?\]", output)
    return codes[-1] if codes else "none"


def failure_lines(output: str) -> list[str]:
    """List every output line that mentions a failure, except tests reported as passed."""
    return [li for li in output_lines(output) if FAILURE.search(li) and " PASSED" not in li]


def not_shown(trajectory: list[dict[str, Any]]) -> list[str]:
    """Describe the steps after the last relevant change that the evidence leaves out."""
    last, later = after_last_change(trajectory)
    shown = {event.step for event in later}
    left_out = []
    for step, tool, arguments, _ in steps(trajectory):
        if step > (last.step if last else 0) and step not in shown and tool != "finish":
            what = arguments.get("command", "")
            left_out.append(f"{step}: {tool} {what} {arguments.get('path', '')}".rstrip())
    return left_out
