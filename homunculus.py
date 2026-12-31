"""Homunculus: run one agent with two tools, and log every step.

Read it from top to bottom: the agent file, the tools, the gate, the review,
the log, the loop, the model, the command line.
"""

import argparse
import difflib
import hashlib
import json
import os
import posixpath
import re
import secrets
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from pathlib import Path

import yaml

DEFAULT_MAX_TURNS = 10
MAX_FILE_BYTES = 100_000
LOG_FORMAT = "homunculus-log-1"  # other tools read the log: see the README
RUNNER = "homunculus"


def home():
    """Where the logs are kept: outside this repository, so that a new clone loses nothing."""
    return Path(os.environ.get("HOMUNCULUS_HOME", Path.home() / ".bibliotheca" / "homunculus")).expanduser()


def revision():
    """Say which version of this loop ran: a fingerprint of this file, with no clock or git."""
    return "sha256:" + hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


# --- The agent file ---------------------------------------------------------

# Names used by Claude Code (Read, Edit) and by GitHub Copilot (read, edit and
# the VS Code forms), in lower case because Copilot ignores case. `Write` is
# missing on purpose: edit_file cannot create or overwrite a file.
TOOL_NAMES = {
    "read": "read_file",
    "read/readfile": "read_file",
    "edit": "edit_file",
    "edit/editfiles": "edit_file",
    "multiedit": "edit_file",
}
USED_SETTINGS = {"name", "description", "model", "tools", "disallowedTools", "maxTurns"}


class AgentFileError(Exception):
    """The agent file cannot be used."""


@dataclass
class Agent:
    name: str
    prompt: str
    tools: list[str]
    model: str | None = None
    max_turns: int | None = None
    unsupported: list[str] = field(default_factory=list)  # tools it lists but does not get
    ignored: list[str] = field(default_factory=list)  # settings that have no effect here
    lists_tools: bool = True


class NoDoubleSettings(yaml.SafeLoader):
    """YAML keeps the last of two equal settings without a word. Refuse them instead."""

    def construct_mapping(self, node, deep=False):
        keys = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode)]
        double = sorted({key for key in keys if keys.count(key) > 1})
        if double:
            raise yaml.YAMLError(f"these settings are there twice: {', '.join(double)}")
        return super().construct_mapping(node, deep)


def load_agent(path):
    path = Path(path)
    match = re.match(
        r"---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)(.*)",
        path.read_text(encoding="utf-8-sig"),
        re.DOTALL | re.MULTILINE,
    )
    if not match:
        raise AgentFileError(f"{path}: no frontmatter between two '---' lines")
    try:
        settings = yaml.load(match[1], Loader=NoDoubleSettings) or {}
    except yaml.YAMLError as error:
        raise AgentFileError(f"{path}: the frontmatter is not valid YAML: {error}") from error
    if not isinstance(settings, dict):
        raise AgentFileError(f"{path}: the frontmatter must be a list of settings")

    max_turns = settings.get("maxTurns")
    if max_turns is not None and (type(max_turns) is not int or max_turns < 1):
        raise AgentFileError(f"{path}: maxTurns must be a whole number above 0")

    # Copilot accepts a list of models, in order of preference. Take the first.
    model = settings.get("model")
    if isinstance(model, list):
        model = model[0] if model else None

    tools, unsupported = choose_tools(settings.get("tools"), settings.get("disallowedTools"))
    return Agent(
        name=str(settings.get("name") or path.name.removesuffix(".md").removesuffix(".agent")),
        prompt=match[2].strip(),
        tools=tools,
        model=str(model) if model else None,
        max_turns=max_turns,
        unsupported=unsupported,
        ignored=sorted(str(key) for key in settings if key not in USED_SETTINGS),
        lists_tools=settings.get("tools") is not None,
    )


def choose_tools(listed, denied):
    """Return the tools the agent gets, and the entries that are not supported."""
    # A limit on a denied tool, as in Edit(docs/**), still denies the whole tool.
    denied_names = {entry.split("(")[0].strip().lower() for entry in split_list(denied)}
    denied_tools = {TOOL_NAMES.get(name) for name in denied_names}

    tools, unsupported = [], []
    for entry in split_list(listed):
        if entry == "*":
            found = list(TOOLS)
        elif entry.lower() in TOOL_NAMES:
            found = [TOOL_NAMES[entry.lower()]]
        else:
            # This includes Read(docs/**): without its limit it would be too much.
            unsupported.append(entry)
            continue
        for tool in found:
            if tool not in tools and tool not in denied_tools and "*" not in denied_names:
                tools.append(tool)
    return tools, unsupported


def split_list(value):
    """Both formats accept a YAML list and a comma-separated string."""
    if value is None:
        return []
    if isinstance(value, str):
        value = re.split(r",(?![^()]*\))", value)  # not at a comma inside brackets
    elif not isinstance(value, list):
        value = [value]
    return [str(entry).strip() for entry in value if str(entry).strip()]


# --- The tools --------------------------------------------------------------


class ToolError(Exception):
    """A tool call failed. The model gets the message and can try again."""


def find_file(workspace, path):
    """Follow `..` and symlinks first, then check where the path ends up."""
    root = Path(workspace).resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ToolError(f"{path} is outside the workspace")
    if not target.is_file():
        raise ToolError(f"{path} is not a file in the workspace")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise ToolError(f"{path} is larger than {MAX_FILE_BYTES} bytes")
    return target


def read_text(file, path):
    # Decode the bytes directly: read_text() would change Windows line endings.
    try:
        return file.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise ToolError(f"{path} is not a UTF-8 text file") from None


def read_file(workspace, path):
    return read_text(find_file(workspace, path), path)


def edit_file(workspace, path, old_text, new_text):
    file = find_file(workspace, path)
    text = read_text(file, path)
    count = text.count(old_text) if old_text else 0
    if count != 1:
        raise ToolError(f"old_text must occur exactly once in {path}, but occurs {count} times")
    file.write_bytes(text.replace(old_text, new_text).encode("utf-8"))
    return f"Edited {path}"


# Every parameter is a required string.
TOOLS = {
    "read_file": {
        "run": read_file,
        "description": "Read a UTF-8 text file in the workspace.",
        "parameters": {"path": "Path of the file, relative to the workspace."},
    },
    "edit_file": {
        "run": edit_file,
        "description": (
            "Replace one piece of text in an existing file in the workspace. "
            "It cannot create a file."
        ),
        "parameters": {
            "path": "Path of the file, relative to the workspace.",
            "old_text": "The exact text to replace. It must occur exactly once in the file.",
            "new_text": "The text to put in its place.",
        },
    },
}


# --- The gate ---------------------------------------------------------------

DECISIONS = ["refuse", "ask", "allow"]  # in this order: the strictest rule wins


class RulesError(Exception):
    """The rules cannot be used."""


@dataclass
class Gate:
    """Decides about each tool call. What no rule names is refused."""

    rules: dict[str, dict[str, list[str]]]  # tool -> decision -> patterns
    revision: str

    def decide(self, tool, path):
        """Return the decision and the rule behind it, for a path from the workspace down."""
        for decision in DECISIONS:
            for rule in self.rules.get(tool, {}).get(decision, []):
                # In fnmatch, * also matches a /, so prices/* covers every level below it.
                if fnmatchcase(same_name(path), same_name(rule)):
                    return decision, rule
        return "refuse", None


def same_name(path):
    # On a Mac, capitals and the two ways to write an accent all open the same file.
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


def load_gate(path):
    try:
        data = Path(path).read_bytes()
        rules = yaml.load(data.decode("utf-8-sig"), Loader=NoDoubleSettings)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise RulesError(f"{path}: the rules cannot be read: {error}") from error
    if not isinstance(rules, dict) or not rules:
        raise RulesError(f"{path}: the rules must name at least one tool")
    for tool, decisions in rules.items():
        if tool not in TOOLS:
            raise RulesError(f"{path}: {tool} is not one of: {', '.join(TOOLS)}")
        if not isinstance(decisions, dict) or not set(decisions) <= set(DECISIONS):
            raise RulesError(f"{path}: {tool} can only hold: {', '.join(DECISIONS)}")
        for decision, patterns in decisions.items():
            if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
                raise RulesError(f"{path}: {tool}, {decision}: must be a list of paths")
            for pattern in patterns:
                # Such a rule would never match, and nobody would notice.
                if pattern.startswith("/") or pattern != posixpath.normpath(pattern) \
                        or pattern.split("/")[0] in ("..", "."):
                    raise RulesError(
                        f"{path}: {tool}, {decision}: write {pattern!r} from the workspace down, "
                        "without a / at the start or the end, and without . or .."
                    )
    return Gate(rules, "sha256:" + hashlib.sha256(data).hexdigest())


def someone_there():
    return sys.stdin is not None and sys.stdin.isatty()


def plain(text):
    """Text from the model, for a terminal: nothing in it may move the cursor or hide a word."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in text)


def ask_person(tool, path, details):
    """Show the call and wait. Return "yes", "no", or "nobody" without a terminal."""
    if not someone_there():
        return "nobody"
    for name, text in details.items():
        print(f"\n{name}:", file=sys.stderr)
        for line in text.split("\n"):
            print(f"  | {plain(line)}", file=sys.stderr)
    print(f"\nAllow {tool} on {plain(path)}? [y/N] ", end="", file=sys.stderr, flush=True)
    return "yes" if sys.stdin.readline().strip().lower() == "y" else "no"


def pass_gate(gate, workspace, call, decided):
    """Raise a ToolError unless the call may run. Write the decision in `decided`."""
    # Judge where the path ends up, not how the model wrote it.
    root = Path(workspace).resolve()
    path = find_file(root, call.input["path"]).relative_to(root).as_posix()
    decision, rule = gate.decide(call.name, path)
    decided |= {"decision": decision, "rule": rule, "answer": None}
    if decision == "refuse":
        raise ToolError(f"the rules refuse {call.name} on {path}")
    if decision == "ask":
        decided["answer"] = "no"  # until there is another answer
        decided["answer"] = ask_person(call.name, path, call.input)
        if decided["answer"] == "nobody":
            raise ToolError(f"{call.name} on {path} needs a person to allow it, and nobody is there")
        if decided["answer"] != "yes":
            raise ToolError(f"a person refused {call.name} on {path}")


def run_tool(agent, workspace, call, gate=None, changes=None):
    """Run one tool call. Return (ok, content, what the gate decided).

    A failure never stops the run. The decision is empty when the call never got to a gate.
    """
    decided = {}
    try:
        if call.name not in agent.tools:
            raise ToolError(f"{call.name} is not a tool of this agent")
        names = TOOLS[call.name]["parameters"]
        if not isinstance(call.input, dict) or set(call.input) != set(names):
            raise ToolError(f"{call.name} needs exactly: {', '.join(names)}")
        if not all(isinstance(value, str) for value in call.input.values()):
            raise ToolError(f"{call.name} accepts only text values")
        if gate:
            pass_gate(gate, workspace, call, decided)
        if changes and call.name == "edit_file":
            changes.remember(call.input["path"])
        return True, TOOLS[call.name]["run"](workspace, **call.input), decided
    except ToolError as error:
        return False, str(error), decided
    except Exception as error:
        return False, f"{type(error).__name__}: {error}", decided


# --- The review -------------------------------------------------------------


class Changes:
    """What each edited file held before the run, to show the changes and to put them back."""

    def __init__(self, workspace):
        self.root = Path(workspace).resolve()
        self.before = {}  # one file can have several names, so the key is the file itself

    def remember(self, path):
        """Call this just before an edit. Only the first one of each file counts."""
        file = find_file(self.root, path)
        stat = file.stat()
        self.before.setdefault((stat.st_dev, stat.st_ino), (file, file.read_bytes()))

    def files(self):
        """Return (name, file, before, now) for each file that is not as it was."""
        found = []
        for file, before in self.before.values():
            now = read_if_possible(file)
            if now != before:
                found.append((file.relative_to(self.root).as_posix(), file, before, now))
        return sorted(found, key=lambda change: change[0])


def read_if_possible(file):
    try:
        return file.read_bytes()
    except OSError:  # it is gone, or closed to us
        return None


def review_changes(changes):
    """Show all changes as one diff and ask what to do. Return what goes into the log."""
    review = {"answer": None, "changed": [], "still_changed": []}
    try:
        shown = changes.files()
        review["changed"] = [name for name, *_ in shown]
        if shown:
            review["answer"] = ask_to_keep(shown)
        if review["answer"] == "put_back":
            for name, file, before, now in shown:
                # Leave it alone if somebody else changed it while the question was there.
                if now is not None and read_if_possible(file) == now:
                    file.write_bytes(before)
    except KeyboardInterrupt:
        review["answer"] = "interrupted"
    except OSError as error:
        print(f"The review went wrong: {plain(str(error))}", file=sys.stderr)
        review["answer"] = "error"
    review["still_changed"] = [name for name, *_ in changes.files()]
    if review["answer"] == "put_back":
        for name in review["still_changed"]:
            print(f"Not put back: {plain(name)}", file=sys.stderr)
    return review


def ask_to_keep(shown):
    """Return "keep", "put_back", or "nobody" when there is no answer."""
    for name, _, before, now in shown:
        old, new = [(text or b"").decode("utf-8", "replace").split("\n") for text in (before, now)]
        print(f"\n{plain(name)}:", file=sys.stderr)
        for line in difflib.unified_diff(old, new, "before", "after", lineterm=""):
            print(f"  | {plain(line)}", file=sys.stderr)
    while someone_there():
        print("\nKeep all of these changes? n puts every file back. [y/n] ",
              end="", file=sys.stderr, flush=True)
        typed = sys.stdin.readline()
        if not typed:
            break
        if typed.strip().lower() in ("y", "n"):
            return "keep" if typed.strip().lower() == "y" else "put_back"
    print("\nNobody reviewed these changes. They stay.", file=sys.stderr)
    return "nobody"


# --- The log ----------------------------------------------------------------


class Log:
    """One JSON line per step, written at once so that a crash loses nothing."""

    def __init__(self, folder):
        now = datetime.now(UTC)
        self.run = f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        self.step = 0
        self.path = Path(folder) / f"{self.run}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=False)

    def write(self, type, **details):
        self.step += 1
        time = datetime.now(UTC).isoformat(timespec="milliseconds")
        line = {"run": self.run, "step": self.step, "time": time, "type": type, **details}
        text = json.dumps(line, ensure_ascii=False)
        # JSON leaves these three as they are, but many readers take them for the end of a line.
        for character in "\x85\u2028\u2029":
            text = text.replace(character, f"\\u{ord(character):04x}")
        with self.path.open("a", encoding="utf-8", errors="backslashreplace") as file:
            file.write(text + "\n")


# --- The loop ---------------------------------------------------------------


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class Reply:
    """What the loop needs to know about a model's reply, whoever the vendor is."""

    text: str
    tool_calls: list[ToolCall]
    stop: str  # "tool_use" to go on; "final_answer" or another reason to end the run
    model: str
    tokens: dict[str, int]
    raw: object = None  # the vendor's own version, only for the function that made it
    settings: dict = field(default_factory=dict)  # what was sent that shapes the answer


@dataclass
class Result:
    reason: str
    text: str
    turns: int
    tokens: dict[str, int]
    model: str | None


def run_agent(
    agent, task, workspace, ask, log, model=None, max_turns=None, budget=None, gate=None,
    review=False,
):
    """Ask the model, run its tools, return the results, until it is done.

    `ask(system, messages, tools, model)` returns a Reply. A message is one of:
        {"role": "user", "text": ...}
        {"role": "assistant", "reply": Reply}
        {"role": "tools", "results": [{"id": ..., "ok": ..., "content": ...}]}

    `budget` is a number of tokens, all kinds together. The run stops after the reply
    that used it up, before the tools of that reply run.

    `gate` decides about each tool call. Without one, the agent file is the only limit.

    With `review`, a person sees all changes at the end, and keeps them or puts them back.
    """
    model = model or agent.model
    max_turns = max_turns or agent.max_turns or DEFAULT_MAX_TURNS
    tools = {name: TOOLS[name] for name in agent.tools}
    messages = [{"role": "user", "text": task}]
    result = Result("turn_limit", "", 0, {}, None)
    problem = {}
    changes = Changes(workspace) if review else None

    log.write(
        "start", format=LOG_FORMAT, runner=RUNNER, revision=revision(),
        agent=agent.name, model=model, tools=agent.tools,
        unsupported=agent.unsupported, ignored=agent.ignored, max_turns=max_turns, budget=budget,
        gate={"rules": gate.rules, "revision": gate.revision} if gate else None,
        review=review, task=task,
    )
    try:
        for turn in range(1, max_turns + 1):
            reply = ask(agent.prompt, messages, tools, model)
            result.turns, result.text, result.model = turn, reply.text, reply.model
            for kind, count in reply.tokens.items():
                result.tokens[kind] = result.tokens.get(kind, 0) + count
            log.write(
                "reply", turn=turn, model=reply.model, text=reply.text,
                tool_calls=len(reply.tool_calls), stop=reply.stop, tokens=reply.tokens,
                settings=reply.settings,
            )
            if reply.stop != "tool_use":
                result.reason = reply.stop
                break
            # Only a reply says what was used, so the budget can be passed by one reply.
            if budget is not None and sum(result.tokens.values()) >= budget:
                result.reason = "budget"
                break

            results = []
            for call in reply.tool_calls:
                log.write("tool_call", turn=turn, id=call.id, tool=call.name, input=call.input)
                ok, content, decided = run_tool(agent, workspace, call, gate, changes)
                # Directly after its call, with nothing in between: other tools read it that way.
                log.write(
                    "tool_result", turn=turn, id=call.id, ok=ok, content=content,
                    **({"gate": decided} if decided else {}),
                )
                results.append({"id": call.id, "ok": ok, "content": content})
            messages.append({"role": "assistant", "reply": reply})
            messages.append({"role": "tools", "results": results})
    except KeyboardInterrupt:
        result.reason = "interrupted"
    except Exception as error:
        result.reason = "error"
        problem = {"error": f"{type(error).__name__}: {error}"}
        result.text = problem["error"]
    if changes:
        reviewed = review_changes(changes)
        log.write("review", **reviewed)
        # An answer whose work was put back is not a finished job. Other reasons stay.
        if result.reason == "final_answer" and reviewed["answer"] in ("put_back", "interrupted"):
            result.reason = reviewed["answer"]
    # Always the last line: other tools read it that way.
    log.write("end", reason=result.reason, turns=result.turns, tokens=result.tokens, **problem)
    return result


# --- The model --------------------------------------------------------------


def ask_claude(system, messages, tools, model):
    """The only code that knows the Claude API. Another vendor needs its own `ask`."""
    import anthropic

    aliases = {
        "opus": "claude-opus-5-6",
        "sonnet": "claude-sonnet-5-6",
        "haiku": "claude-haiku-5-5",
        "fable": "claude-fable-5-2",
    }
    model = model or "opus"
    if not model.startswith("claude-"):  # an alias, `inherit`, or another vendor's model
        model = aliases.get(model.lower(), aliases["opus"])

    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")

    def convert(message):
        if message["role"] == "user":
            return {"role": "user", "content": message["text"]}
        if message["role"] == "assistant":
            # Unchanged, because Claude's thinking blocks must come back as they were.
            return {"role": "assistant", "content": message["reply"].raw}
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": result["id"],
                    "content": result["content"],
                    "is_error": not result["ok"],
                }
                for result in message["results"]
            ],
        }

    request = {
        "model": model,
        "max_tokens": 16_000,
        "messages": [convert(message) for message in messages],
        "cache_control": {"type": "ephemeral"},  # each turn sends the whole history again
    }
    if system:
        request["system"] = system
    if tools:
        request["tools"] = [
            {
                "name": name,
                "description": tool["description"],
                "input_schema": {
                    "type": "object",
                    "properties": {
                        parameter: {"type": "string", "description": description}
                        for parameter, description in tool["parameters"].items()
                    },
                    "required": list(tool["parameters"]),
                    "additionalProperties": False,
                },
            }
            for name, tool in tools.items()
        ]

    try:
        response = anthropic.Anthropic(api_key=key).messages.create(**request)
    except anthropic.AnthropicError as error:
        # The message goes into the log, so make sure that the key does not.
        message = str(error).replace(key, "[key]")
        raise RuntimeError(f"{type(error).__name__}: {message}") from None

    usage = response.usage
    return Reply(
        text="".join(block.text for block in response.content if block.type == "text"),
        tool_calls=[
            ToolCall(block.id, block.name, block.input)
            for block in response.content
            if block.type == "tool_use"
        ],
        stop="final_answer" if response.stop_reason == "end_turn" else str(response.stop_reason),
        model=response.model,
        tokens={
            "input": usage.input_tokens,
            "output": usage.output_tokens,
            "cache_read": usage.cache_read_input_tokens or 0,
            "cache_write": usage.cache_creation_input_tokens or 0,
        },
        raw=response.content,
        # Nothing else is sent that shapes the answer: no temperature, no thinking budget.
        settings={"max_tokens": request["max_tokens"]},
    )


# --- The command line -------------------------------------------------------


RESULT_FORMAT = "homunculus-result-1"  # the JSON result that other tools read: see the README


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Run one agent on one task.")
    parser.add_argument("agent", type=Path, help="agent file for Claude Code or GitHub Copilot")
    parser.add_argument("task", help="what the agent has to do")
    parser.add_argument("--workspace", type=Path, required=True, help="the only folder it can use")
    parser.add_argument("--model", help="use this model instead of the one in the agent file")
    parser.add_argument("--max-turns", type=int, help="use this limit instead of the agent's")
    parser.add_argument("--budget", type=int, help="stop when this many tokens are used, all kinds together")
    parser.add_argument("--rules", type=Path, help="file that says what to allow, refuse or ask")
    parser.add_argument("--review", action="store_true", help="show all changes at the end, to keep or put back")
    parser.add_argument("--logs", type=Path, help="folder for the log (default: logs/ in the home folder)")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    options = parser.parse_args(arguments)

    def note(text):
        print(text, file=sys.stderr)

    # The same fields every time, so that a reader never has to guess.
    outcome = {
        "format": RESULT_FORMAT, "result": "problem", "reason": None, "text": None, "turns": 0,
        "tokens": {}, "model": None, "log": None, "problem": None,
    }

    def finish():
        if options.json:
            print(json.dumps(outcome, indent=2, ensure_ascii=False))
        elif outcome["text"] is not None:
            print(outcome["text"])
        if outcome["problem"]:
            note(f"Problem: {outcome['problem']}")
        # 0: the agent finished. 2: it did not, or the run could not start.
        return 0 if outcome["result"] == "done" else 2

    logs = (options.logs or home() / "logs").resolve()
    workspace = options.workspace.resolve()
    agent = gate = None
    if not workspace.is_dir():
        outcome["problem"] = f"{options.workspace} is not a folder"
    elif logs.is_relative_to(workspace):
        outcome["problem"] = "the workspace holds the logs, so the agent could change them"
    elif options.rules and options.rules.resolve().is_relative_to(workspace):
        outcome["problem"] = "the workspace holds the rules, so the agent could change them"
    elif options.max_turns is not None and options.max_turns < 1:
        outcome["problem"] = "--max-turns must be above 0"
    elif options.budget is not None and options.budget < 1:
        outcome["problem"] = "--budget must be above 0"
    else:
        try:
            gate = load_gate(options.rules) if options.rules else None
            agent = load_agent(options.agent)
        except (AgentFileError, RulesError, OSError, UnicodeDecodeError) as error:
            outcome["problem"] = str(error)
    if agent is None:
        return finish()

    if not agent.lists_tools:
        note("Warning: the agent file lists no tools, so the agent gets none.")
    if agent.unsupported:
        note(f"Tools not supported, so not given: {', '.join(agent.unsupported)}")
    if agent.ignored:
        note(f"Settings without effect here: {', '.join(agent.ignored)}")

    log = Log(logs)
    result = run_agent(
        agent, options.task, workspace, ask_claude, log, options.model, options.max_turns,
        options.budget, gate, options.review,
    )
    outcome |= {
        "result": "done" if result.reason == "final_answer" else "not_done",
        "reason": result.reason, "text": result.text, "turns": result.turns,
        "tokens": result.tokens, "model": result.model, "log": str(log.path),
    }
    note(f"Stopped: {result.reason}. Turns: {result.turns}. Model: {result.model or 'no reply'}")
    note(f"Tokens: {result.tokens}")
    note(f"Log: {log.path}")
    return finish()


if __name__ == "__main__":
    sys.exit(main())
