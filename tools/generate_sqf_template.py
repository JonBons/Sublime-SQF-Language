#!/usr/bin/env python3
"""Generate Sublime Text SQF artifacts from the HEMTT wiki.

The HEMTT wiki publishes one YAML file per SQF command, event handler and
function on its ``dist`` branch:

    https://github.com/hemtt/wiki/tree/dist

This script downloads that branch as a single ZIP archive (or reads a local
archive with ``--source``), extracts the information needed by the grammar,
and writes:

    SQF.tmLanguage
    SQF.sublime-completions
    SQF-EventName.sublime-completions
    SQF-CommunityFunctions.sublime-completions
    tools/hemtt-source.json

It intentionally uses only the Python standard library.  The YAML files are
read with a small, purpose-built parser for the handful of top-level keys we
need (``name``, ``groups`` and ``syntax``), which keeps the weekly workflow
dependency-free.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape as xml_escape

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent

DEFAULT_SOURCE_URL = os.environ.get(
    "HEMTT_WIKI_ZIP_URL",
    "https://codeload.github.com/hemtt/wiki/zip/refs/heads/dist",
)
SOURCE_HOMEPAGE = "https://github.com/hemtt/wiki/tree/dist"

OUT_TMLANGUAGE = REPO_ROOT / "SQF.tmLanguage"
OUT_COMPLETIONS = REPO_ROOT / "SQF.sublime-completions"
OUT_EVENTS = REPO_ROOT / "SQF-EventName.sublime-completions"
OUT_EVENT_SNIPPETS = REPO_ROOT / "SQF-EventHandlerSnippets.sublime-completions"
OUT_COMMUNITY_FUNCTIONS = REPO_ROOT / "SQF-CommunityFunctions.sublime-completions"
OUT_METADATA = ROOT / "hemtt-source.json"

TEMPLATE_PATH = ROOT / "template_file"
LEGACY_COMMANDS_PATH = ROOT / "legacy_commands.txt"
LEGACY_FUNCTIONS_PATH = ROOT / "legacy_functions.txt"
LEGACY_EVENTS_PATH = ROOT / "legacy_events.txt"
KEY_CONSTANTS_PATH = ROOT / "key_constants.txt"

# Completion scope shared by all generated completion files.  It deliberately
# excludes strings so command/function names are not suggested while typing
# text inside a quoted string.
COMPLETION_SCOPE = (
    "source.sqf - string.quoted.double.sqf, "
    "source.sqf - string.quoted.single.sqf, "
    "source.sqf - string.quoted.sqf"
)

# Wiki group for commands that are documented but do not work in retail Arma 3.
BROKEN_GROUP = "Broken Commands"

# Control-flow constructs.  These are kept as keyword.control rather than
# support.function for backwards compatibility with existing themes/tests.
CONTROL_KEYWORDS = {
    "if", "then", "else", "exit", "exitwith", "while", "do", "switch", "case",
    "default", "for", "from", "to", "step", "foreach", "foreachmember",
    "foreachmemberagent", "foreachmemberteam", "foreachreversed", "try", "throw",
    "catch", "scopename", "break", "breakwith", "breakto", "breakout",
    "continue", "continuewith", "waituntil", "with", "call", "spawn",
    "preprocessfile", "preprocessfilelinenumbers", "execvm", "execfsm",
}

# Word operators.  SQF's ``a and b`` is an operator, not a function call.
WORD_OPERATORS = {"and", "or", "not", "mod", "in"}

# Language constants.
CONSTANT_KEYWORDS = {
    "blufor", "civilian", "confignull", "controlnull", "diaryrecordnull",
    "displaynull", "east", "endl", "false", "grpnull", "independent",
    "linebreak", "locationnull", "netobjnull", "nil", "objnull", "opfor", "pi",
    "resistance", "scriptnull", "sideambientlife", "sideempty", "sideenemy",
    "sidefriendly", "sidelogic", "sideunknown", "tasknull", "teammembernull",
    "true", "west", "__eval", "__exec", "__file__", "__line__",
}

# Magic variables available in scripts, event handlers, forEach bodies, etc.
MAGIC_VARIABLES = {
    "_exception", "_foreachindex", "_this", "_thisargs", "_thisevent",
    "_thiseventhandler", "_thisfsm", "_thislist", "_thisscript",
    "_thisscriptedeventhandler", "_x", "_y", "_fnc_scriptname",
    "_fnc_scriptnameparent", "_self", "this", "thislist", "thistrigger",
}

# Symbolic operators documented by HEMTT.  These are handled by the static
# operator rules in tools/template_file rather than by the command alternation.
OPERATOR_SYMBOLS = {
    "!", "!=", "#", "%", "&&", "*", "+", "-", "/", ":", "<", "<=", "=", "==",
    ">", ">=", ">>", "^", "||",
}

# Common predefined preprocessor macros (completion-only; the grammar scopes
# any __NAME__ macro generically).
PREPROCESSOR_MACROS = {
    "__A3_DEBUG__", "__ARMA__", "__ARMA3__", "__COUNTER__", "__COUNTER_RESET__",
    "__DATE_ARR__", "__DATE_STR__", "__DATE_STR_ISO8601__", "__DAY__",
    "__FILE__", "__FILE_NAME__", "__FILE_SHORT__", "__GAME_BUILD__",
    "__GAME_VER__", "__GAME_VER_MAJ__", "__GAME_VER_MIN__", "__LINE__",
    "__MONTH__", "__RAND_INT__", "__RAND_UINT__", "__TIME__", "__TIME_UTC__",
    "__TIMESTAMP_UTC__", "__YEAR__", "__has_include",
}

# Extra completion-only entries for preprocessor directives and syntax that is
# not a normal command.
BASE_COMPLETIONS = {
    "!", "#", "#define", "#else", "#elseif", "#endif", "#if", "#ifdef",
    "#ifndef", "#include", "#pragma", "#undef", ":", ">>", "__EVAL", "__EXEC",
    "__FILE__", "__LINE__", "private",
} | PREPROCESSOR_MACROS

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
TOP_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_ ]*):(?:\s*(.*))?$")
CALL_RE = re.compile(r"^-\s+call:\s*!?(Nular|Unary|Binary)\b")
FUNCTION_CALL_RE = re.compile(r"^-\s+call:\s*!?(Nular|Unary|Binary)\b(.*)$")

MOD_LABELS = {
    "arma3": "Arma 3",
    "ace": "ACE",
    "cba": "CBA",
    "zen": "Zen",
    "acre": "ACRE",
    "tfar": "TFAR",
}


# ---------------------------------------------------------------------------
# Small YAML-ish parser
# ---------------------------------------------------------------------------

def split_document(text: str) -> dict[str, tuple[str, list[str]]]:
    """Return top-level ``key: value`` pairs from a HEMTT wiki YAML document.

    The wiki files use simple YAML: scalar top-level keys and block values made
    of ``- item`` lines or indented continuation lines.  We only need the
    top-level keys, so this deliberately does not attempt to be a full YAML
    parser (and avoids a PyYAML dependency in CI).
    """

    lines = text.splitlines()
    fields: dict[str, tuple[str, list[str]]] = {}
    index = 0

    while index < len(lines):
        match = TOP_KEY_RE.match(lines[index])
        if not match:
            index += 1
            continue

        key = match.group(1)
        inline = (match.group(2) or "").strip()
        index += 1
        block: list[str] = []

        while index < len(lines) and not TOP_KEY_RE.match(lines[index]):
            block.append(lines[index])
            index += 1

        fields[key] = (inline, block)

    return fields


def scalar(value: str) -> str:
    """Strip matching YAML single/double quotes from a scalar."""

    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def document_name(text: str) -> str | None:
    fields = split_document(text)
    if "name" not in fields:
        return None

    inline, block = fields["name"]
    if inline:
        return scalar(inline)
    if block:
        return scalar(block[0])
    return None


def parse_command_document(text: str) -> tuple[str | None, set[str], set[str]]:
    """Return ``(name, arities, groups)`` for one command document."""

    fields = split_document(text)
    name: str | None = None
    if "name" in fields:
        inline, block = fields["name"]
        if inline:
            name = scalar(inline)
        elif block:
            name = scalar(block[0])

    groups: set[str] = set()
    for line in fields.get("groups", ("", []))[1]:
        if line.startswith("- "):
            groups.add(scalar(line[1:].strip()))

    arities: set[str] = set()
    for line in fields.get("syntax", ("", []))[1]:
        match = CALL_RE.match(line.strip())
        if match:
            arities.add(match.group(1))

    return name, arities, groups


def normalize_command_name(name: str) -> str:
    """HEMTT writes multi-word diagnostic commands as ``diag foo``."""

    return re.sub(r"\s+", "_", name.strip())


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------

def load_archive(source: str) -> zipfile.ZipFile:
    if source.startswith(("http://", "https://")):
        request = Request(
            source,
            headers={"User-Agent": "Sublime-SQF-Language generator/2.0"},
        )
        try:
            with urlopen(request, timeout=120) as response:
                data = response.read()
        except HTTPError as exc:
            raise SystemExit(
                f"HTTP error fetching {source}: {exc.code} {exc.reason}"
            ) from exc
        except URLError as exc:
            raise SystemExit(f"Network error fetching {source}: {exc.reason}") from exc
    else:
        path = Path(source)
        if not path.exists():
            raise SystemExit(f"Source archive not found: {path}")
        data = path.read_bytes()

    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise SystemExit(f"Source is not a valid ZIP archive: {source}") from exc


def archive_prefix(names: list[str]) -> str:
    if not names:
        raise SystemExit("HEMTT wiki archive is empty")
    first = names[0].split("/", 1)[0]
    return f"{first}/"


def read_version(archive: zipfile.ZipFile) -> str:
    for name in archive.namelist():
        if name.endswith("/version.txt") or name == "version.txt":
            return archive.read(name).decode("utf-8", errors="replace").strip()
    return "unknown"


# ---------------------------------------------------------------------------
# Data extraction
# ---------------------------------------------------------------------------

def load_commands(archive: zipfile.ZipFile, prefix: str) -> dict[str, dict]:
    commands: dict[str, dict] = {}

    for name in archive.namelist():
        if not (name.startswith(f"{prefix}commands/") and name.endswith(".yml")):
            continue

        text = archive.read(name).decode("utf-8", errors="replace")
        raw_name, arities, groups = parse_command_document(text)
        if not raw_name:
            raw_name = unquote(Path(name).stem)

        command_name = normalize_command_name(raw_name)
        if not IDENT_RE.match(command_name) and command_name not in OPERATOR_SYMBOLS:
            raise SystemExit(
                f"Unsupported command name {raw_name!r} in {name}. "
                "Add it to OPERATOR_SYMBOLS and the operator rules in template_file."
            )

        key = command_name.lower()
        if key not in commands:
            commands[key] = {
                "name": command_name,
                "arity": set(),
                "groups": set(),
            }
        commands[key]["arity"].update(arities)
        commands[key]["groups"].update(groups)

    return commands


def load_events(archive: zipfile.ZipFile, prefix: str) -> dict[str, dict]:
    events: dict[str, dict] = {}

    for name in archive.namelist():
        if not (name.startswith(f"{prefix}events/") and name.endswith(".yml")):
            continue

        text = archive.read(name).decode("utf-8", errors="replace")
        fields = split_document(text)
        event_name = None
        if "id" in fields:
            inline, block = fields["id"]
            if inline:
                event_name = scalar(inline)
            elif block:
                event_name = scalar(block[0])
        if not event_name:
            event_name = Path(name).stem

        event_name = event_name.strip()
        if not IDENT_RE.match(event_name):
            raise SystemExit(f"Unsupported event handler name {event_name!r} in {name}")

        parts = name[len(prefix):].split("/")
        category = parts[1] if len(parts) > 2 else "unknown"

        params: list[str] = []
        for line in fields.get("params", ("", []))[1]:
            match = re.match(r"^-\s+name:\s*(.+)$", line.strip())
            if match:
                param = scalar(match.group(1)).strip()
                if param:
                    params.append(param)

        events.setdefault(
            event_name.lower(),
            {"name": event_name, "params": params, "category": category},
        )

    return events


def command_arity_label(arity: set[str]) -> str:
    if arity == {"Nular"}:
        return "Nular"
    if arity == {"Unary"}:
        return "Unary"
    if arity == {"Binary"}:
        return "Binary"
    if {"Unary", "Binary"} <= arity:
        return "Unary/Binary"
    if arity:
        return "Overloaded"
    return "Command"


def build_command_completion_entries(context: dict) -> list[dict]:
    entries = []

    for category, names in context["command_categories"].items():
        for name in names:
            item = context["commands"].get(name.lower())
            if item is None:
                annotation = "Legacy"
            else:
                annotation = command_arity_label(item["arity"])
                groups = sorted(item["groups"] - {BROKEN_GROUP})
                if BROKEN_GROUP in item["groups"]:
                    annotation = f"Broken {annotation}"
                if groups:
                    annotation = f"{annotation} · {' / '.join(groups[:2])}"

            entries.append(
                {
                    "trigger": f"{name}\t{annotation}",
                    "contents": name,
                }
            )

    return entries


def function_arg_label(counts: set[int]) -> str:
    if not counts:
        return "? args"
    values = sorted(counts)
    if values == [1]:
        return "1 arg"
    return "/".join(str(value) for value in values) + " args"


def build_function_completion_entries(context: dict, mods=None) -> list[dict]:
    entries = []

    for mod, items in context["functions"].items():
        if mods is not None and mod not in mods:
            continue
        label = MOD_LABELS.get(mod, mod.upper())
        for item in items.values():
            annotation = f"{function_arg_label(item['arg_counts'])} · {label}"
            entries.append(
                {
                    "trigger": f"{item['name']}\t{annotation}",
                    "contents": item["name"],
                }
            )

    return entries


def build_event_snippet_entries(events: dict[str, dict]) -> list[dict]:
    entries = []

    for event in sorted(events.values(), key=lambda item: item["name"].lower()):
        params = []
        seen = set()
        for raw in event["params"]:
            name = re.sub(r"[^A-Za-z0-9_]", "_", raw.strip())
            if not name:
                continue
            if not name.startswith("_"):
                name = "_" + name
            if name.lower() not in seen:
                seen.add(name.lower())
                params.append(name)

        lines = [f'["{event["name"]}", {{']
        if params:
            rendered = ", ".join(json.dumps(param) for param in params)
            lines.append(f"    params [{rendered}];")
        lines.append("    $0")
        lines.append("}];")

        category = event["category"].replace("_", " ")
        annotation = f"{category} · {len(params)} params"
        entries.append(
            {
                "trigger": f"{event['name']} (EH)\t{annotation}",
                "contents": "\n".join(lines),
            }
        )

    return entries


def load_functions(archive: zipfile.ZipFile, prefix: str) -> dict[str, dict[str, dict]]:
    functions: dict[str, dict[str, dict]] = {}

    for name in archive.namelist():
        if not (name.startswith(f"{prefix}functions/") and name.endswith(".yml")):
            continue

        parts = name[len(prefix):].split("/")
        if len(parts) < 3:
            continue
        mod = parts[1]

        text = archive.read(name).decode("utf-8", errors="replace")
        function_name = document_name(text) or unquote(Path(name).stem)
        function_name = normalize_command_name(function_name)
        if not IDENT_RE.match(function_name):
            raise SystemExit(f"Unsupported function name {function_name!r} in {name}")

        fields = split_document(text)
        syntax_lines = fields.get("syntax", ("", []))[1]
        arg_counts = set()
        index = 0
        while index < len(syntax_lines):
            match = FUNCTION_CALL_RE.match(syntax_lines[index].strip())
            if not match:
                index += 1
                continue

            kind = match.group(1)
            inline = match.group(2).strip()
            count = 1 if inline else (0 if kind == "Nular" else 1)

            next_index = index + 1
            listed = 0
            while (
                next_index < len(syntax_lines)
                and re.match(r"^\s+-\s+", syntax_lines[next_index])
            ):
                listed += 1
                next_index += 1
            if listed:
                count = listed

            arg_counts.add(count)
            index = next_index

        key = function_name.lower()
        entry = functions.setdefault(mod, {}).setdefault(
            key,
            {"name": function_name, "arg_counts": set()},
        )
        entry["arg_counts"].update(arg_counts)

    return functions


def read_word_list(path: Path) -> list[str]:
    if not path.exists():
        print(f"warning: {path} does not exist", file=sys.stderr)
        return []

    values: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            values.append(line)
    return values


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

def unique_casefold(values) -> list[str]:
    # Sorting first makes the canonical spelling deterministic even though the
    # input is often a set (whose iteration order depends on hash randomization).
    seen: dict[str, str] = {}
    for value in sorted(values, key=lambda item: (item.lower(), item)):
        if value:
            seen.setdefault(value.lower(), value)
    return list(seen.values())


def sort_alpha(values) -> list[str]:
    return sorted(unique_casefold(values), key=lambda value: (value.lower(), value))


def sort_regex(values) -> list[str]:
    # Longest first avoids backtracking through prefixes such as get/getPos.
    return sorted(unique_casefold(values), key=lambda value: (-len(value), value.lower(), value))


def regex_alternation(values) -> str:
    return "|".join(xml_escape(value) for value in sort_regex(values))


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def completion_trigger(entry) -> str:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict) and isinstance(entry.get("trigger"), str):
        return entry["trigger"]
    raise SystemExit(f"Invalid completion entry: {entry!r}")


def completion_sort_key(entry):
    trigger = completion_trigger(entry)
    base = trigger.split("\t", 1)[0]
    payload = (
        json.dumps(entry, sort_keys=True, ensure_ascii=False)
        if isinstance(entry, dict)
        else entry
    )
    return (base.lower(), base, payload)


def sort_completion_entries(entries) -> list:
    ordered = sorted(entries, key=completion_sort_key)
    seen: dict[str, object] = {}
    for entry in ordered:
        base = completion_trigger(entry).split("\t", 1)[0].lower()
        seen.setdefault(base, entry)
    return list(seen.values())


def write_completions(path: Path, completions) -> None:
    payload = {
        "scope": COMPLETION_SCOPE,
        "completions": sort_completion_entries(completions),
    }
    write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

def build_context(archive: zipfile.ZipFile, prefix: str, legacy_commands: list[str]):
    commands = load_commands(archive, prefix)
    events = load_events(archive, prefix)
    functions = load_functions(archive, prefix)
    version = read_version(archive)

    command_names = {item["name"] for item in commands.values()}
    for name in legacy_commands:
        if not IDENT_RE.match(name):
            raise SystemExit(f"Invalid legacy command name: {name!r}")
        command_names.add(name)

    excluded_from_function_scope = {
        value.lower()
        for value in (
            CONTROL_KEYWORDS | CONSTANT_KEYWORDS | WORD_OPERATORS | MAGIC_VARIABLES | {"private"}
        )
    }

    categories = {
        "nular": [],
        "unary": [],
        "binary": [],
        "overloaded": [],
        "broken": [],
        "legacy": [],
    }

    for name in command_names:
        if not IDENT_RE.match(name) or name.lower() in excluded_from_function_scope:
            continue

        item = commands.get(name.lower())
        if item is None:
            category = "legacy"
        else:
            arity = item["arity"]
            if BROKEN_GROUP in item["groups"]:
                category = "broken"
            elif arity == {"Nular"}:
                category = "nular"
            elif arity == {"Unary"}:
                category = "unary"
            elif arity == {"Binary"}:
                category = "binary"
            elif arity:
                category = "overloaded"
            else:
                category = "legacy"

        categories[category].append(name)

    return {
        "commands": commands,
        "command_names": command_names,
        "command_categories": categories,
        "events": events,
        "functions": functions,
        "version": version,
    }


def build_placeholders(context: dict) -> dict[str, str]:
    def command_alternation(values) -> str:
        # An empty category must never match anything; \b(?i:)\b is not safe.
        return regex_alternation(values) if values else r"(?!x)x"

    categories = context["command_categories"]
    return {
        "SOURCE_VERSION": xml_escape(context["version"]),
        "COMMAND_COUNT": str(len(context["commands"])),
        "NULAR_COUNT": str(sum("Nular" in item["arity"] for item in context["commands"].values())),
        "UNARY_COUNT": str(sum("Unary" in item["arity"] for item in context["commands"].values())),
        "BINARY_COUNT": str(sum("Binary" in item["arity"] for item in context["commands"].values())),
        "NULAR_COMMANDS": command_alternation(categories["nular"]),
        "UNARY_COMMANDS": command_alternation(categories["unary"]),
        "BINARY_COMMANDS": command_alternation(categories["binary"]),
        "OVERLOADED_COMMANDS": command_alternation(categories["overloaded"]),
        "BROKEN_COMMANDS": command_alternation(categories["broken"]),
        "LEGACY_COMMANDS": command_alternation(categories["legacy"]),
        "CONTROL_KEYWORDS": regex_alternation(CONTROL_KEYWORDS),
        "CONSTANT_KEYWORDS": regex_alternation(CONSTANT_KEYWORDS),
        "WORD_OPERATORS": regex_alternation(WORD_OPERATORS),
        "MAGIC_VARIABLES": regex_alternation(MAGIC_VARIABLES),
    }


def render_template(template: str, placeholders: dict[str, str]) -> str:
    result = template
    for key, value in placeholders.items():
        result = result.replace(f"$${key}$$", value)

    if "$$" in result:
        raise SystemExit("Unresolved placeholder remains in generated grammar")
    return result


def guard_shrink(metadata: dict, context: dict, allow_shrink: bool) -> None:
    if allow_shrink or not metadata:
        return

    previous = metadata.get("counts", {})
    checks = [
        ("commands", len(context["commands"]), 0.90),
        ("events", len(context["events"]), 0.80),
        ("functions", sum(len(items) for items in context["functions"].values()), 0.80),
    ]

    for key, current, factor in checks:
        old = previous.get(key)
        if isinstance(old, int) and old > 0 and current < old * factor:
            raise SystemExit(
                f"Refusing to shrink {key} from {old} to {current}. "
                "Upstream may have changed unexpectedly; rerun with --allow-shrink "
                "after reviewing the diff."
            )


def make_metadata(
    context: dict,
    source: str,
    community_functions_path: Path | None,
    core_completion_count: int,
) -> dict:
    commands = context["commands"]
    functions = context["functions"]

    arity_counts = {"Nular": 0, "Unary": 0, "Binary": 0, "UnaryOrBinary": 0}
    for item in commands.values():
        if "Nular" in item["arity"]:
            arity_counts["Nular"] += 1
        if "Unary" in item["arity"]:
            arity_counts["Unary"] += 1
        if "Binary" in item["arity"]:
            arity_counts["Binary"] += 1
        if {"Unary", "Binary"} <= item["arity"]:
            arity_counts["UnaryOrBinary"] += 1

    mod_counts = {mod: len(items) for mod, items in sorted(functions.items())}

    return {
        "source": SOURCE_HOMEPAGE,
        "sourceArchive": source,
        "version": context["version"],
        "counts": {
            "commands": len(commands),
            "nular": arity_counts["Nular"],
            "unary": arity_counts["Unary"],
            "binary": arity_counts["Binary"],
            "unaryOrBinary": arity_counts["UnaryOrBinary"],
            "events": len(context["events"]),
            "functions": sum(mod_counts.values()),
            "arma3Functions": mod_counts.get("arma3", 0),
            "communityFunctions": sum(
                count for mod, count in mod_counts.items() if mod != "arma3"
            ),
            "completions": core_completion_count,
        },
        "functionsByMod": mod_counts,
        "communityCompletions": bool(community_functions_path),
    }


def generate(args: argparse.Namespace) -> dict:
    template_path = args.template or TEMPLATE_PATH
    if not template_path.exists():
        raise SystemExit(f"Missing grammar template: {template_path}")

    output_dir = args.output_dir or REPO_ROOT
    output_dir.mkdir(parents=True, exist_ok=True)

    legacy_commands = read_word_list(LEGACY_COMMANDS_PATH)
    legacy_functions = read_word_list(LEGACY_FUNCTIONS_PATH)
    legacy_events = read_word_list(LEGACY_EVENTS_PATH)
    key_constants = read_word_list(KEY_CONSTANTS_PATH)

    archive = load_archive(args.source)
    names = archive.namelist()
    prefix = archive_prefix(names)

    # Refuse to silently produce an empty grammar if the archive layout changes.
    if not any(name.startswith(f"{prefix}commands/") for name in names):
        raise SystemExit(
            f"Archive {args.source} does not contain a commands/ directory"
        )

    context = build_context(archive, prefix, legacy_commands)

    for event_name in legacy_events:
        if not IDENT_RE.match(event_name):
            raise SystemExit(f"Invalid legacy event name: {event_name!r}")
        context["events"].setdefault(
            event_name.lower(),
            {"name": event_name, "params": [], "category": "legacy"},
        )

    previous_metadata = {}
    if OUT_METADATA.exists():
        try:
            previous_metadata = json.loads(OUT_METADATA.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous_metadata = {}

    guard_shrink(previous_metadata, context, args.allow_shrink)

    template = template_path.read_text(encoding="utf-8")
    rendered = render_template(template, build_placeholders(context))

    tm_language_path = output_dir / OUT_TMLANGUAGE.name
    completions_path = output_dir / OUT_COMPLETIONS.name
    events_path = output_dir / OUT_EVENTS.name
    event_snippets_path = output_dir / OUT_EVENT_SNIPPETS.name
    community_path = output_dir / OUT_COMMUNITY_FUNCTIONS.name

    write_text(tm_language_path, rendered)

    legacy_function_entries = [
        {"trigger": f"{name}\t? args · Arma 3", "contents": name}
        for name in legacy_functions
    ]
    command_completions = (
        build_command_completion_entries(context)
        + build_function_completion_entries(context, mods={"arma3"})
        + legacy_function_entries
        + list(
            BASE_COMPLETIONS
            | CONTROL_KEYWORDS
            | CONSTANT_KEYWORDS
            | WORD_OPERATORS
            | MAGIC_VARIABLES
            | set(key_constants)
        )
    )
    write_completions(completions_path, command_completions)

    write_completions(
        events_path,
        [event["name"] for event in context["events"].values()],
    )
    write_completions(
        event_snippets_path,
        build_event_snippet_entries(context["events"]),
    )

    community_functions = build_function_completion_entries(
        context,
        mods={mod for mod in context["functions"] if mod != "arma3"},
    )

    if args.no_community:
        community_functions_path = None
        if community_path.exists():
            community_path.unlink()
    else:
        community_functions_path = community_path
        write_completions(community_path, community_functions)

    source_label = (
        args.source
        if args.source.startswith(("http://", "https://"))
        else "local archive"
    )
    metadata = make_metadata(
        context,
        source_label,
        community_functions_path,
        core_completion_count=len(sort_completion_entries(command_completions)),
    )
    metadata["counts"]["legacyCommands"] = len(legacy_commands)
    metadata["counts"]["legacyEvents"] = len(legacy_events)
    metadata["counts"]["legacyFunctions"] = len(legacy_functions)

    if not args.skip_metadata:
        write_text(OUT_METADATA, json.dumps(metadata, indent=2) + "\n")

    summary = {
        "version": metadata["version"],
        "counts": metadata["counts"],
        "outputs": [
            str(tm_language_path),
            str(completions_path),
            str(events_path),
            str(event_snippets_path),
        ]
        + ([str(community_functions_path)] if community_functions_path else []),
    }

    if args.summary_json:
        write_text(args.summary_json, json.dumps(summary, indent=2) + "\n")

    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        default=DEFAULT_SOURCE_URL,
        help="HEMTT wiki dist ZIP URL or path to a local ZIP archive",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=TEMPLATE_PATH,
        help="Path to the plist template",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT,
        help="Directory for generated grammar/completion files",
    )
    parser.add_argument(
        "--no-community",
        action="store_true",
        help="Do not generate SQF-CommunityFunctions.sublime-completions",
    )
    parser.add_argument(
        "--allow-shrink",
        action="store_true",
        help="Allow the command/event/function counts to drop significantly",
    )
    parser.add_argument(
        "--skip-metadata",
        action="store_true",
        help="Do not write tools/hemtt-source.json",
    )
    parser.add_argument(
        "--summary-json",
        type=Path,
        default=None,
        help="Write a JSON generation summary to this path",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        summary = generate(args)
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - defensive top-level handler
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
