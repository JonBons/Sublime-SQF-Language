import importlib.util
import json
import plistlib
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "generate_sqf_template", TOOLS_DIR / "generate_sqf_template.py"
)
GENERATOR = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(GENERATOR)


COMMAND_ABS = """name: abs
desc: Returns absolute value.
groups:
- Math
syntax:
- call: !Unary x
  ret:
    type: Number
  right: !Item
    name: x
    type: Number
"""

COMMAND_ACTION = """name: action
groups:
- Interaction
syntax:
- call: !Binary
  - unit
  - actionArray
- call: !Unary actionArray
"""

COMMAND_DIAG = """name: diag captureFrame
groups:
- Diagnostic
- Performance Profiling
syntax:
- call: !Unary frame
"""

COMMAND_EQUALS = """name: =
groups:
- Variables
syntax:
- call: !Binary
  - a
  - b
"""

EVENT = """id: AnimChanged
desc: Triggered when an animation changes.
params:
- name: unit
  type: Object
- name: anim
  type: String
"""

FUNCTION_ARMA3 = """name: BIS_fnc_localize
desc: Localizes a string.
syntax:
- call: !Unary
  - string
"""

FUNCTION_ACE = """name: ace_test_fnc_foo
desc: Test function.
syntax:
- call: !Unary
  - first
  - second
"""


def build_archive(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("wiki-dist/version.txt", "9.99")
        archive.writestr("wiki-dist/commands/abs.yml", COMMAND_ABS)
        archive.writestr("wiki-dist/commands/action.yml", COMMAND_ACTION)
        archive.writestr("wiki-dist/commands/diag captureFrame.yml", COMMAND_DIAG)
        archive.writestr("wiki-dist/commands/a_%3D_b.yml", COMMAND_EQUALS)
        archive.writestr("wiki-dist/events/standard/AnimChanged.yml", EVENT)
        archive.writestr("wiki-dist/functions/arma3/BIS_fnc_localize.yml", FUNCTION_ARMA3)
        archive.writestr("wiki-dist/functions/ace/ace_test_fnc_foo.yml", FUNCTION_ACE)


class ParseTests(unittest.TestCase):
    def test_parse_multi_arity_command(self):
        name, arities, groups = GENERATOR.parse_command_document(COMMAND_ACTION)
        self.assertEqual(name, "action")
        self.assertEqual(arities, {"Binary", "Unary"})
        self.assertEqual(groups, {"Interaction"})

    def test_parse_symbol_command(self):
        name, arities, groups = GENERATOR.parse_command_document(COMMAND_EQUALS)
        self.assertEqual(name, "=")
        self.assertEqual(arities, {"Binary"})
        self.assertEqual(groups, {"Variables"})

    def test_parse_quoted_symbol(self):
        text = "name: '#'\ngroups:\n- Variables\nsyntax:\n- call: !Binary\n"
        name, arities, groups = GENERATOR.parse_command_document(text)
        self.assertEqual(name, "#")
        self.assertEqual(arities, {"Binary"})

    def test_normalize_diag_command(self):
        self.assertEqual(
            GENERATOR.normalize_command_name("diag captureFrame"),
            "diag_captureFrame",
        )

    def test_regex_alternation_is_longest_first(self):
        values = GENERATOR.regex_alternation({"get", "getPos", "abs"})
        self.assertEqual(values.split("|")[0], "getPos")

    def test_unresolved_placeholder_is_rejected(self):
        with self.assertRaises(SystemExit):
            GENERATOR.render_template("value: $$MISSING$$", {})

    def test_casefold_dedupe_is_deterministic(self):
        values = {"b", "B", "a", "A"}
        self.assertEqual(GENERATOR.unique_casefold(values), ["A", "B"])
        self.assertEqual(GENERATOR.sort_alpha(values), ["A", "B"])


class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory()
        cls.archive_path = Path(cls.tempdir.name) / "hemtt.zip"
        build_archive(cls.archive_path)
        cls.archive = GENERATOR.load_archive(str(cls.archive_path))
        cls.prefix = GENERATOR.archive_prefix(cls.archive.namelist())

    @classmethod
    def tearDownClass(cls):
        cls.archive.close()
        cls.tempdir.cleanup()

    def test_version(self):
        self.assertEqual(GENERATOR.read_version(self.archive), "9.99")

    def test_load_commands(self):
        commands = GENERATOR.load_commands(self.archive, self.prefix)
        self.assertIn("abs", commands)
        self.assertIn("action", commands)
        self.assertIn("diag_captureframe", commands)
        self.assertIn("=", commands)
        self.assertEqual(commands["action"]["arity"], {"Binary", "Unary"})
        self.assertEqual(commands["diag_captureframe"]["name"], "diag_captureFrame")
        self.assertEqual(commands["abs"]["groups"], {"Math"})

    def test_load_events(self):
        events = GENERATOR.load_events(self.archive, self.prefix)
        self.assertEqual(events["animchanged"]["name"], "AnimChanged")
        self.assertEqual(events["animchanged"]["params"], ["unit", "anim"])
        self.assertEqual(events["animchanged"]["category"], "standard")

    def test_load_functions(self):
        functions = GENERATOR.load_functions(self.archive, self.prefix)
        self.assertIn("arma3", functions)
        self.assertIn("ace", functions)
        self.assertEqual(
            functions["arma3"]["bis_fnc_localize"]["name"], "BIS_fnc_localize"
        )
        self.assertEqual(
            functions["arma3"]["bis_fnc_localize"]["arg_counts"], {1}
        )
        self.assertEqual(
            functions["ace"]["ace_test_fnc_foo"]["name"], "ace_test_fnc_foo"
        )
        self.assertEqual(functions["ace"]["ace_test_fnc_foo"]["arg_counts"], {2})

    def test_metadata_counts_are_consistent(self):
        context = GENERATOR.build_context(self.archive, self.prefix, [])
        metadata = GENERATOR.make_metadata(
            context,
            "https://codeload.github.com/hemtt/wiki/zip/refs/heads/dist",
            None,
            core_completion_count=123,
        )
        counts = metadata["counts"]
        self.assertEqual(metadata["version"], "9.99")
        self.assertEqual(counts["commands"], 4)
        self.assertEqual(counts["events"], 1)
        self.assertEqual(counts["completions"], 123)
        self.assertEqual(counts["functions"], 2)
        self.assertEqual(counts["arma3Functions"], 1)
        self.assertEqual(counts["communityFunctions"], 1)
        self.assertEqual(sum(metadata["functionsByMod"].values()), counts["functions"])
        self.assertEqual(metadata["functionsByMod"]["arma3"], counts["arma3Functions"])
        self.assertEqual(metadata["functionsByMod"]["ace"], 1)

    def test_unsupported_command_name_is_rejected(self):
        bad_path = Path(self.tempdir.name) / "bad.zip"
        with zipfile.ZipFile(bad_path, "w") as archive:
            archive.writestr("wiki-dist/commands/bad.yml", "name: weird$name\nsyntax:\n- call: !Unary\n")
        with self.assertRaises(SystemExit):
            GENERATOR.load_commands(GENERATOR.load_archive(str(bad_path)), "wiki-dist/")


class GuardTests(unittest.TestCase):
    def test_shrink_guard_rejects_large_drop(self):
        metadata = {"counts": {"commands": 1000, "events": 100, "functions": 1000}}
        context = {
            "commands": {str(i): {} for i in range(100)},
            "events": {},
            "functions": {},
        }
        with self.assertRaises(SystemExit):
            GENERATOR.guard_shrink(metadata, context, allow_shrink=False)

    def test_shrink_guard_can_be_overridden(self):
        metadata = {"counts": {"commands": 1000}}
        context = {
            "commands": {str(i): {} for i in range(100)},
            "events": {},
            "functions": {},
        }
        GENERATOR.guard_shrink(metadata, context, allow_shrink=True)


class EndToEndTests(unittest.TestCase):
    def test_generate_fixture_artifacts(self):
        with tempfile.TemporaryDirectory() as tempdir:
            temp = Path(tempdir)
            archive_path = temp / "hemtt.zip"
            output_dir = temp / "out"
            build_archive(archive_path)

            args = GENERATOR.parse_args(
                [
                    "--source",
                    str(archive_path),
                    "--output-dir",
                    str(output_dir),
                    "--skip-metadata",
                    "--allow-shrink",
                ]
            )
            summary = GENERATOR.generate(args)

            self.assertEqual(summary["version"], "9.99")
            self.assertEqual(summary["counts"]["commands"], 4)

            with (output_dir / "SQF.tmLanguage").open("rb") as handle:
                grammar = plistlib.load(handle)
            self.assertEqual(grammar["name"], "SQF")
            self.assertEqual(grammar["scopeName"], "source.sqf")
            self.assertEqual(grammar["uuid"], "A36E13D0-57F2-3590-8ED7-F16B00AC67EC")
            self.assertEqual(grammar["firstLineMatch"], "//\\s*(?i:SQF)")
            command_patterns = {
                pattern["name"]: pattern["match"]
                for pattern in grammar["repository"]["main"]["patterns"]
                if isinstance(pattern.get("name"), str)
                and pattern["name"].startswith("support.function")
                and "match" in pattern
            }
            command_pattern = "|".join(command_patterns.values()).lower()
            self.assertIn("abs", command_pattern)
            self.assertIn("diag_captureframe", command_pattern)
            self.assertIn("allsites", command_pattern)
            self.assertIn("abs", command_patterns["support.function.sqf.unary"].lower())
            self.assertIn(
                "action", command_patterns["support.function.sqf.overloaded"].lower()
            )
            self.assertIn(
                "allsites", command_patterns["support.function.sqf"].lower()
            )

            core = json.loads(
                (output_dir / "SQF.sublime-completions").read_text(encoding="utf-8")
            )
            self.assertTrue(core["scope"].startswith("source.sqf"))
            core_triggers = [
                entry
                if isinstance(entry, str)
                else entry["trigger"].split("\t", 1)[0]
                for entry in core["completions"]
            ]
            self.assertIn("abs", core_triggers)
            self.assertIn("BIS_fnc_localize", core_triggers)
            self.assertNotIn("ace_test_fnc_foo", core_triggers)

            bis_entry = next(
                entry
                for entry in core["completions"]
                if isinstance(entry, dict)
                and entry["trigger"].startswith("BIS_fnc_localize\t")
            )
            self.assertIn("Arma 3", bis_entry["trigger"])
            self.assertIn("1 arg", bis_entry["trigger"])

            abs_entry = next(
                entry
                for entry in core["completions"]
                if isinstance(entry, dict)
                and entry["trigger"].startswith("abs\t")
            )
            self.assertIn("Unary", abs_entry["trigger"])
            self.assertIn("Math", abs_entry["trigger"])

            events = json.loads(
                (output_dir / "SQF-EventName.sublime-completions").read_text(encoding="utf-8")
            )
            self.assertIn("AnimChanged", events["completions"])

            event_snippets = json.loads(
                (output_dir / "SQF-EventHandlerSnippets.sublime-completions").read_text(
                    encoding="utf-8"
                )
            )
            anim_snippet = next(
                entry
                for entry in event_snippets["completions"]
                if isinstance(entry, dict)
                and entry["trigger"].startswith("AnimChanged (EH)\t")
            )
            self.assertIn('params ["_unit", "_anim"];', anim_snippet["contents"])
            self.assertIn("$0", anim_snippet["contents"])

            community = json.loads(
                (output_dir / "SQF-CommunityFunctions.sublime-completions").read_text(
                    encoding="utf-8"
                )
            )
            community_triggers = [
                entry
                if isinstance(entry, str)
                else entry["trigger"].split("\t", 1)[0]
                for entry in community["completions"]
            ]
            self.assertIn("ace_test_fnc_foo", community_triggers)
            ace_entry = next(
                entry
                for entry in community["completions"]
                if isinstance(entry, dict)
                and entry["trigger"].startswith("ace_test_fnc_foo\t")
            )
            self.assertIn("ACE", ace_entry["trigger"])
            self.assertIn("2 args", ace_entry["trigger"])

            # Generate a second time and ensure the outputs are byte-stable.
            output_dir_2 = temp / "out2"
            args_2 = GENERATOR.parse_args(
                [
                    "--source",
                    str(archive_path),
                    "--output-dir",
                    str(output_dir_2),
                    "--skip-metadata",
                    "--allow-shrink",
                ]
            )
            GENERATOR.generate(args_2)
            for name in (
                "SQF.tmLanguage",
                "SQF.sublime-completions",
                "SQF-EventName.sublime-completions",
                "SQF-EventHandlerSnippets.sublime-completions",
                "SQF-CommunityFunctions.sublime-completions",
            ):
                self.assertEqual(
                    (output_dir / name).read_bytes(),
                    (output_dir_2 / name).read_bytes(),
                    f"{name} must be byte-stable across generator runs",
                )


if __name__ == "__main__":
    unittest.main()