#!/usr/bin/env python3
"""Validate the generated SQF artifacts without external dependencies.

This is intentionally stricter than "the file parses": it protects the public
contract that GitHub Linguist and downstream editors rely on, and it catches a
truncated/empty generation before the weekly workflow commits it.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

EXPECTED_NAME = "SQF"
EXPECTED_SCOPE = "source.sqf"
EXPECTED_UUID = "A36E13D0-57F2-3590-8ED7-F16B00AC67EC"
EXPECTED_FILE_TYPES = {"sqf", "sqs", "sqm", "ext"}
EXPECTED_FIRST_LINE = "//\\s*(?i:SQF)"
MIN_COMMANDS = 2000
MIN_EVENTS = 100
MIN_FUNCTIONS = 1000

# Downstream themes, Linguist, starry-night and Sublime packages rely on these
# established scope names. New sub-scopes are fine; losing these is not.
REQUIRED_SCOPES = {
    "keyword.control.sqf",
    "constant.language.sqf",
    "support.function.sqf",
    "support.function.sqf.nular",
    "support.function.sqf.unary",
    "support.function.sqf.binary",
    "support.function.sqf.overloaded",
    "string.quoted.double.sqf",
    "string.quoted.single.sqf",
    "comment.line.double-slash.sqf",
    "comment.block.sqf",
    "constant.numeric.sqf",
    "variable.other.sqf",
    "variable.language.sqf",
    "keyword.declaration.sqf",
    "keyword.operator.comparison.sqf",
    "keyword.operator.logical.sqf",
    "keyword.operator.arithmetic.sqf",
    "keyword.operator.assignment.sqf",
    "entity.name.function.sqf",
    "meta.array.sqf",
    "meta.block.sqf",
}


class ValidationError(SystemExit):
    pass


def fail(message: str) -> None:
    raise ValidationError(f"validation failed: {message}")


def load_plist(path: Path) -> dict:
    try:
        with path.open("rb") as handle:
            return plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException) as exc:
        fail(f"could not parse {path}: {exc}")


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"could not parse {path}: {exc}")


def validate_xml(path: Path) -> None:
    try:
        ET.parse(path)
    except ET.ParseError as exc:
        fail(f"{path} is not well-formed XML: {exc}")


def find_legacy_block_wrapper(value, path="patterns") -> None:
    """Reject the old Sublime ``block`` wrapper around begin/end rules."""
    if isinstance(value, dict):
        if "block" in value:
            fail(f"legacy Sublime 'block' wrapper found at {path}")
        for key, child in value.items():
            find_legacy_block_wrapper(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            find_legacy_block_wrapper(child, f"{path}[{index}]")


def validate_grammar(path: Path) -> dict:
    validate_xml(path)
    grammar = load_plist(path)
    find_legacy_block_wrapper(grammar)

    if grammar.get("name") != EXPECTED_NAME:
        fail(f"grammar name changed: {grammar.get('name')!r}")
    if grammar.get("scopeName") != EXPECTED_SCOPE:
        fail(f"scopeName changed: {grammar.get('scopeName')!r}")
    if grammar.get("uuid") != EXPECTED_UUID:
        fail(f"uuid changed: {grammar.get('uuid')!r}")
    if grammar.get("firstLineMatch") != EXPECTED_FIRST_LINE:
        fail(f"firstLineMatch changed: {grammar.get('firstLineMatch')!r}")

    file_types = set(grammar.get("fileTypes") or [])
    missing = EXPECTED_FILE_TYPES - file_types
    if missing:
        fail(f"fileTypes lost: {sorted(missing)}")

    patterns = grammar.get("patterns")
    if not isinstance(patterns, list) or not patterns:
        fail("patterns must be a non-empty array")

    repository = grammar.get("repository")
    if not isinstance(repository, dict) or "main" not in repository:
        fail("repository.main is missing")

    main_patterns = repository["main"].get("patterns")
    if not isinstance(main_patterns, list) or not main_patterns:
        fail("repository.main.patterns must be a non-empty array")

    scope_names = {
        pattern.get("name")
        for pattern in main_patterns
        if isinstance(pattern.get("name"), str)
    }
    missing_scopes = REQUIRED_SCOPES - scope_names
    if missing_scopes:
        fail(f"required grammar scopes lost: {sorted(missing_scopes)}")

    command_patterns = [
        pattern.get("match")
        for pattern in main_patterns
        if isinstance(pattern.get("name"), str)
        and pattern["name"].startswith("support.function")
        and pattern.get("match")
    ]
    if not command_patterns:
        fail("support.function command patterns are missing")
    command_pattern = "|".join(command_patterns)
    if "$$" in command_pattern:
        fail("unresolved placeholder in command pattern")

    for scope in (
        "support.function.sqf.nular",
        "support.function.sqf.unary",
        "support.function.sqf.binary",
        "support.function.sqf.overloaded",
    ):
        pattern = next(
            (
                item.get("match", "")
                for item in main_patterns
                if item.get("name") == scope
            ),
            "",
        )
        if "(?!x)x" in pattern:
            fail(f"{scope} has no commands")

    for command in ("abs", "setPos", "diag_captureFrame", "player", "allSites"):
        if command.lower() not in command_pattern.lower():
            fail(f"known command {command!r} is missing from the command pattern")

    text = path.read_text(encoding="utf-8")
    if "$$" in text:
        fail("unresolved placeholder in grammar")

    return grammar


def completion_trigger(entry, label: str) -> str:
    if isinstance(entry, str):
        if not entry:
            fail(f"{label}: empty completion")
        return entry
    if not isinstance(entry, dict):
        fail(f"{label}: completion must be a string or object")
    trigger = entry.get("trigger")
    contents = entry.get("contents")
    if not isinstance(trigger, str) or not trigger:
        fail(f"{label}: completion object is missing a trigger")
    if not isinstance(contents, str) or not contents:
        fail(f"{label}: completion object is missing contents")
    if "annotation" in entry and not isinstance(entry["annotation"], str):
        fail(f"{label}: completion annotation must be a string")
    return trigger


def completion_sort_key(entry, label: str):
    trigger = completion_trigger(entry, label)
    base = trigger.split("\t", 1)[0]
    payload = (
        json.dumps(entry, sort_keys=True, ensure_ascii=False)
        if isinstance(entry, dict)
        else entry
    )
    return (base.lower(), base, payload)


def validate_completions(path: Path, label: str) -> int:
    data = load_json(path)
    scope = data.get("scope")
    if not scope:
        fail(f"{label}: missing scope")
    if not scope.startswith(EXPECTED_SCOPE):
        fail(f"{label}: scope does not start with {EXPECTED_SCOPE}: {scope!r}")
    completions = data.get("completions")
    if not isinstance(completions, list) or not completions:
        fail(f"{label}: completions must be a non-empty array")

    lowered = [
        completion_trigger(item, label).split("\t", 1)[0].lower()
        for item in completions
    ]
    if len(lowered) != len(set(lowered)):
        fail(f"{label}: duplicate completion triggers")

    expected_order = sorted(
        completions, key=lambda entry: completion_sort_key(entry, label)
    )
    if completions != expected_order:
        fail(f"{label}: completions are not sorted deterministically")

    return len(completions)


def validate_metadata(
    path: Path,
    core_completions: int,
    event_completions: int,
    community_completions: int,
) -> dict:
    metadata = load_json(path)
    if not isinstance(metadata.get("version"), str) or not metadata["version"]:
        fail("metadata.version is missing")
    if not isinstance(metadata.get("source"), str) or not metadata["source"].startswith(
        "https://github.com/hemtt/wiki"
    ):
        fail(f"metadata.source is unexpected: {metadata.get('source')!r}")

    counts = metadata.get("counts")
    if not isinstance(counts, dict):
        fail("metadata.counts is missing")

    if counts.get("commands", 0) < MIN_COMMANDS:
        fail(f"metadata command count is suspiciously low: {counts.get('commands')}")
    if counts.get("events", 0) < MIN_EVENTS:
        fail(f"metadata event count is suspiciously low: {counts.get('events')}")
    if counts.get("functions", 0) < MIN_FUNCTIONS:
        fail(f"metadata function count is suspiciously low: {counts.get('functions')}")

    if counts.get("completions") != core_completions:
        fail(
            "metadata.completions does not match SQF.sublime-completions: "
            f"{counts.get('completions')} != {core_completions}"
        )
    if counts.get("events") != event_completions:
        fail(
            "metadata.events does not match SQF-EventName.sublime-completions: "
            f"{counts.get('events')} != {event_completions}"
        )
    if counts.get("communityFunctions") != community_completions:
        fail(
            "metadata.communityFunctions does not match "
            "SQF-CommunityFunctions.sublime-completions: "
            f"{counts.get('communityFunctions')} != {community_completions}"
        )

    functions_by_mod = metadata.get("functionsByMod")
    if not isinstance(functions_by_mod, dict):
        fail("metadata.functionsByMod is missing")
    if sum(functions_by_mod.values()) != counts.get("functions"):
        fail("metadata.functionsByMod does not sum to metadata.counts.functions")
    if functions_by_mod.get("arma3", 0) != counts.get("arma3Functions"):
        fail("metadata.arma3Functions does not match functionsByMod.arma3")

    for key in ("legacyCommands", "legacyEvents", "legacyFunctions"):
        value = counts.get(key)
        if not isinstance(value, int) or value < 0:
            fail(f"metadata.counts.{key} must be a non-negative integer")

    return metadata


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)

    root = args.root
    validate_grammar(root / "SQF.tmLanguage")
    completions = validate_completions(root / "SQF.sublime-completions", "SQF.sublime-completions")
    events = validate_completions(
        root / "SQF-EventName.sublime-completions", "SQF-EventName.sublime-completions"
    )
    event_snippets = validate_completions(
        root / "SQF-EventHandlerSnippets.sublime-completions",
        "SQF-EventHandlerSnippets.sublime-completions",
    )
    community = validate_completions(
        root / "SQF-CommunityFunctions.sublime-completions",
        "SQF-CommunityFunctions.sublime-completions",
    )
    metadata = validate_metadata(
        root / "tools" / "hemtt-source.json",
        core_completions=completions,
        event_completions=events,
        community_completions=community,
    )

    print(
        "SQF artifacts valid: "
        f"HEMTT {metadata.get('version', '?')}, "
        f"{metadata['counts'].get('commands', 0)} commands, "
        f"{events} events, "
        f"{event_snippets} event snippets, "
        f"{completions} core completions, "
        f"{community} community completions"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValidationError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc