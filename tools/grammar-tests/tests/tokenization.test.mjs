/*
 * Tokenization tests for SQF.tmLanguage using vscode-textmate + vscode-oniguruma.
 * - Compatible with Node ESM + CommonJS packages via createRequire.
 * - No named ESM imports from CJS modules.
 * - No `await` inside onigLib factory functions.
 */

import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs/promises";
import path from "node:path";
import plist from "plist";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);

// Load vscode-textmate (CJS on some installs) via require
const vsctm = require("vscode-textmate");
// Extract Registry & INITIAL from the CJS object
const { Registry, INITIAL } = vsctm;

// Load vscode-oniguruma (CJS) via dynamic import then normalize
async function initOnigLib() {
  const wasmPath = path.resolve(
    process.cwd(),
    "node_modules",
    "vscode-oniguruma",
    "release",
    "onig.wasm"
  );
  const wasmBin = await fs.readFile(wasmPath);

  const onigMod = await import("vscode-oniguruma");
  const onig = onigMod.default ?? onigMod;
  const { loadWASM, OnigScanner, OnigString } = onig;

  await loadWASM(wasmBin.buffer);

  return {
    createOnigScanner(patterns) {
      return new OnigScanner(patterns);
    },
    createOnigString(s) {
      return new OnigString(s);
    }
  };
}

async function loadGrammar(grammarPath) {
  const xml = await fs.readFile(grammarPath, "utf8");
  const json = plist.parse(xml);
  assert.ok(json.scopeName, "Grammar must have a scopeName");

  const onigLib = await initOnigLib();

  const registry = new Registry({
    onigLib,
    loadGrammar: async (scopeName) => {
      if (scopeName === json.scopeName) return json;
      return null;
    }
  });

  const grammar = await registry.loadGrammar(json.scopeName);
  assert.ok(grammar, "Failed to load grammar for scopeName: " + json.scopeName);
  return { grammar, scopeName: json.scopeName };
}

function scopesContain(scopes, needle) {
  return scopes.some((s) => s.includes(needle));
}

test("SQF.tmLanguage has the metadata contract Linguist/starry-night expect", async () => {
  const grammarPath = path.resolve(process.cwd(), "..", "..", "SQF.tmLanguage");
  const xml = await fs.readFile(grammarPath, "utf8");
  const json = plist.parse(xml);

  assert.strictEqual(json.name, "SQF");
  assert.strictEqual(json.scopeName, "source.sqf");
  assert.strictEqual(json.uuid, "A36E13D0-57F2-3590-8ED7-F16B00AC67EC");
  assert.strictEqual(json.firstLineMatch, "//\\s*(?i:SQF)");

  for (const extension of ["sqf", "sqs", "sqm", "ext"]) {
    assert.ok(
      json.fileTypes.includes(extension),
      `Grammar fileTypes must include ${extension}`
    );
  }

  assert.ok(Array.isArray(json.patterns), "Grammar must have patterns array");
  assert.ok(json.patterns.length > 0, "Grammar patterns must not be empty");
  assert.ok(json.repository?.main?.patterns?.length, "repository.main must have patterns");
});

test("Tokenization basic: comments/strings/numbers/keywords recognized", async () => {
  const grammarPath = path.resolve(process.cwd(), "..", "..", "SQF.tmLanguage");
  const { grammar } = await loadGrammar(grammarPath);

  const sample = await fs.readFile(
    path.resolve(process.cwd(), "fixtures", "basic.sqf"),
    "utf8"
  );

  let ruleStack = INITIAL;
  const lines = sample.split(/\r?\n/);

  const found = {
    comment: false,
    string: false,
    number: false,
    keyword: false
  };

  for (const line of lines) {
    const { tokens, ruleStack: next } = grammar.tokenizeLine(line, ruleStack);
    ruleStack = next;

    for (const t of tokens) {
      const scopes = t.scopes;
      if (scopesContain(scopes, "comment")) found.comment = true;
      if (scopesContain(scopes, "string")) found.string = true;
      if (scopesContain(scopes, "constant.numeric")) found.number = true;
      if (scopesContain(scopes, "keyword")) found.keyword = true;
    }
  }

  assert.ok(found.comment, "Expected to find comment token(s)");
  assert.ok(found.string, "Expected to find string token(s)");
  assert.ok(found.number, "Expected to find numeric constant token(s)");
  assert.ok(found.keyword, "Expected to find keyword token(s)");
});

test("Control flow & operators produce keyword/operator-like scopes", async () => {
  const grammarPath = path.resolve(process.cwd(), "..", "..", "SQF.tmLanguage");
  const { grammar } = await loadGrammar(grammarPath);
  const text = await fs.readFile(
    path.resolve(process.cwd(), "fixtures", "control_flow.sqf"),
    "utf8"
  );

  let ruleStack = INITIAL;
  const lines = text.split(/\r?\n/);
  let sawControl = false;
  let sawOperator = false;

  for (const line of lines) {
    const { tokens, ruleStack: next } = grammar.tokenizeLine(line, ruleStack);
    ruleStack = next;

    for (const tok of tokens) {
      if (scopesContain(tok.scopes, "keyword.control")) sawControl = true;
      if (scopesContain(tok.scopes, "keyword.operator") || scopesContain(tok.scopes, "operator"))
        sawOperator = true;
    }
  }

  assert.ok(sawControl, "Expected control-flow keyword scopes");
  assert.ok(sawOperator, "Expected operator scopes");
});

test("Common SQF commands/functions emit function-like or support scopes", async () => {
  const grammarPath = path.resolve(process.cwd(), "..", "..", "SQF.tmLanguage");
  const { grammar } = await loadGrammar(grammarPath);
  const text = await fs.readFile(
    path.resolve(process.cwd(), "fixtures", "commands.sqf"),
    "utf8"
  );

  let ruleStack = INITIAL;
  const lines = text.split(/\r?\n/);
  let sawSupportFunction = false;

  for (const line of lines) {
    const { tokens, ruleStack: next } = grammar.tokenizeLine(line, ruleStack);
    ruleStack = next;

    for (const tok of tokens) {
      if (
        scopesContain(tok.scopes, "support.function") ||
        scopesContain(tok.scopes, "entity.name.function") ||
        scopesContain(tok.scopes, "meta.function-call")
      ) {
        sawSupportFunction = true;
      }
    }
  }

  assert.ok(sawSupportFunction, "Expected SQF commands to be scoped as functions/support");
});

async function tokenizeFixture(name) {
  const grammarPath = path.resolve(process.cwd(), "..", "..", "SQF.tmLanguage");
  const { grammar } = await loadGrammar(grammarPath);
  const text = await fs.readFile(path.resolve(process.cwd(), "fixtures", name), "utf8");

  let ruleStack = INITIAL;
  const tokens = [];

  for (const line of text.split(/\r?\n/)) {
    const { tokens: lineTokens, ruleStack: next } = grammar.tokenizeLine(line, ruleStack);
    ruleStack = next;

    for (const token of lineTokens) {
      const value = line.slice(token.startIndex, token.endIndex);
      if (value.trim()) {
        tokens.push({ text: value, scopes: token.scopes });
      }
    }
  }

  return tokens;
}

function tokensWithText(tokens, text) {
  return tokens.filter((token) => token.text === text);
}

function assertTokenScope(tokens, text, scope, message) {
  const matches = tokensWithText(tokens, text);
  assert.ok(matches.length > 0, `Expected to find token ${JSON.stringify(text)}`);
  assert.ok(
    matches.some((token) => scopesContain(token.scopes, scope)),
    message || `Expected ${JSON.stringify(text)} to have scope ${scope}`
  );
}

test("Modern operators have distinct scopes", async () => {
  const tokens = await tokenizeFixture("operators.sqf");

  assertTokenScope(tokens, "==", "keyword.operator.comparison");
  assertTokenScope(tokens, "!=", "keyword.operator.comparison");
  assertTokenScope(tokens, "<=", "keyword.operator.comparison");
  assertTokenScope(tokens, "&&", "keyword.operator.logical");
  assertTokenScope(tokens, "||", "keyword.operator.logical");
  assertTokenScope(tokens, "+", "keyword.operator.arithmetic");
  assertTokenScope(tokens, "-", "keyword.operator.arithmetic");
  assertTokenScope(tokens, "=", "keyword.operator.assignment");
  assertTokenScope(tokens, "and", "keyword.operator.word");
  assertTokenScope(tokens, "or", "keyword.operator.word");
  assertTokenScope(tokens, "not", "keyword.operator.word");
  assertTokenScope(tokens, "mod", "keyword.operator.word");
  assertTokenScope(tokens, "in", "keyword.operator.word");
  assertTokenScope(tokens, ">>", "keyword.operator");
  assertTokenScope(tokens, "#", "keyword.operator");
});

test("Preprocessor directives and macros are scoped", async () => {
  const tokens = await tokenizeFixture("preprocessor.sqf");

  assertTokenScope(tokens, "define", "keyword.control.preprocessor.define");
  assertTokenScope(tokens, "include", "keyword.control.preprocessor.include");
  assertTokenScope(tokens, "ifdef", "keyword.control.preprocessor.conditional");
  assertTokenScope(tokens, "pragma", "keyword.control.preprocessor.pragma");
  assertTokenScope(tokens, "__A3_DEBUG__", "keyword.control.preprocessor.macro");
  assert.ok(
    tokens.some(
      (token) =>
        scopesContain(token.scopes, "string.quoted.double") &&
        token.text.includes("file.hpp")
    ),
    "Expected the quoted include path to be scoped as a string"
  );
  assert.ok(
    tokens.some(
      (token) =>
        scopesContain(token.scopes, "meta.preprocessor.define") &&
        token.text.includes("(x + 1)")
    ),
    "Expected a backslash-continued #define body to stay in the define scope"
  );
});

test("Strings, numbers, variables, and function names are modernized", async () => {
  const tokens = await tokenizeFixture("modern.sqf");

  assertTokenScope(tokens, "0xFF", "constant.numeric");
  assertTokenScope(tokens, "1.5", "constant.numeric");
  assertTokenScope(tokens, ".5", "constant.numeric");
  assertTokenScope(tokens, "1e3", "constant.numeric");
  assertTokenScope(tokens, "1.2e-3", "constant.numeric");

  assertTokenScope(tokens, "_this", "variable.language");
  assertTokenScope(tokens, "_x", "variable.language");
  assertTokenScope(tokens, "_forEachIndex", "variable.language");
  assertTokenScope(tokens, "_localValue", "variable.other");

  assertTokenScope(tokens, "BIS_fnc_localize", "entity.name.function");
  assertTokenScope(tokens, "TAG_fnc_doSomething", "entity.name.function");
  assertTokenScope(tokens, "diag_captureFrame", "support.function");

  // Double-quoted strings use "" as an escape, and single-quoted strings use ''.
  assert.ok(
    tokens.some(
      (token) =>
        scopesContain(token.scopes, "string.quoted.double") &&
        token.text.includes("quoted")
    ),
    "Expected a double-quoted string token"
  );
  assert.ok(
    tokens.some(
      (token) =>
        scopesContain(token.scopes, "string.quoted.single") &&
        token.text.includes("quoted")
    ),
    "Expected a single-quoted string token"
  );
});

test("Nested arrays and code blocks recurse into the grammar", async () => {
  const tokens = await tokenizeFixture("modern.sqf");

  assert.ok(
    tokens.some((token) => scopesContain(token.scopes, "meta.array")),
    "Expected meta.array scopes"
  );
  assert.ok(
    tokens.some((token) => scopesContain(token.scopes, "meta.block")),
    "Expected meta.block scopes"
  );
  assertTokenScope(tokens, "[", "punctuation.section.array.begin");
  assertTokenScope(tokens, "{", "punctuation.section.block.begin");
  assertTokenScope(tokens, "}", "punctuation.section.block.end");
  assertTokenScope(tokens, "params", "support.function");
  assertTokenScope(tokens, "apply", "support.function");
});

test("Control keywords, constants, and declarations do not become functions", async () => {
  const tokens = await tokenizeFixture("modern.sqf");

  // 'params' is a command, but the control/declaration/constant words are not.
  assertTokenScope(tokens, "params", "support.function");
  const controlTokens = await tokenizeFixture("control_flow.sqf");
  assertTokenScope(controlTokens, "if", "keyword.control");
  assertTokenScope(controlTokens, "then", "keyword.control");
  assertTokenScope(controlTokens, "true", "constant.language");
  assertTokenScope(controlTokens, "private", "keyword.declaration");

  for (const token of controlTokens.filter((entry) => entry.text === "if")) {
    assert.ok(
      !scopesContain(token.scopes, "support.function"),
      "if must not be scoped as a function"
    );
  }
});

test("Newer SQF 2.20+ commands and syntax are recognized", async () => {
  const tokens = await tokenizeFixture("newer_syntax.sqf");

  const newerCommands = [
    "createHashMapFromArray",
    "getOrDefault",
    "getOrDefaultCall",
    "toJSON",
    "fromJSON",
    "jsonToGameValue",
    "gameValueToJSON",
    "keys",
    "values",
    "regexMatch",
    "regexFind",
    "regexReplace",
    "splitString",
    "joinString",
    "apply",
    "select",
    "findIf",
    "params",
    "getPylonMagazines",
    "setPylonLoadout",
    "setPylonsPriority",
    "getOpticsMode",
    "setOpticsMode",
    "getPilotCameraOpticsMode",
    "setPilotCameraOpticsMode",
    "getTurretOpticsMode",
    "setTurretOpticsMode",
    "vehicleReportRemoteTargets",
    "setVehicleReportRemoteTargets",
    "vehicleReceiveRemoteTargets",
    "setVehicleReceiveRemoteTargets",
    "vehicleReportOwnPosition",
    "setVehicleReportOwnPosition",
    "isVehicleRadarOn",
    "setVehicleRadar",
    "getUnitFreefallInfo",
    "getUnitMovesInfo",
    "getEntityInfo",
    "getObjectFOV",
    "setObjectScale",
    "getDLCs",
    "getAssetDLCInfo",
    "inAreaArray",
    "inAreaArrayIndexes",
    "vectorLinearConversion",
    "matrixMultiply",
    "matrixTranspose",
    "remoteExecCall",
    "getUnitLoadout",
    "setUnitLoadout",
    "currentZeroing",
    "setWeaponZeroing",
    "getCustomAimCoef",
    "setCustomAimCoef",
    "getCameraViewDirection",
    "createHashMapObject",
    "setObjectArguments",
    "getPersonUsedDLCs",
    "getMissionDLCs",
    "isDLCAvailable",
    "getLoadedModsInfo"
  ];

  for (const command of newerCommands) {
    assertTokenScope(
      tokens,
      command,
      "support.function",
      `Expected newer command ${command} to be scoped as support.function`
    );
  }

  // Arity-based sub-scopes add visual granularity without breaking
  // themes that only match the base support.function scope.
  assertTokenScope(tokens, "player", "support.function.sqf.nular");
  assertTokenScope(tokens, "configFile", "support.function.sqf.nular");
  assertTokenScope(tokens, "getPylonMagazines", "support.function.sqf.unary");
  assertTokenScope(tokens, "toJSON", "support.function.sqf.unary");
  assertTokenScope(tokens, "setPylonLoadout", "support.function.sqf.binary");
  assertTokenScope(tokens, "getOrDefault", "support.function.sqf.binary");
  assertTokenScope(tokens, "getOpticsMode", "support.function.sqf.binary");
  assertTokenScope(tokens, "createHashMapFromArray", "support.function.sqf.overloaded");
  assertTokenScope(tokens, "params", "support.function.sqf.overloaded");
  assertTokenScope(tokens, "action", "support.function.sqf.overloaded");
  assertTokenScope(tokens, "allSites", "support.function.sqf");

  assertTokenScope(tokens, "configFile", "support.function");
  assertTokenScope(tokens, "str", "support.function");

  assertTokenScope(tokens, "#", "keyword.operator");
  assertTokenScope(tokens, ">>", "keyword.operator");
  assertTokenScope(tokens, ":", "keyword.operator");
  assertTokenScope(tokens, "==", "keyword.operator.comparison");
  assertTokenScope(tokens, ">", "keyword.operator.comparison");
  assertTokenScope(tokens, "*", "keyword.operator.arithmetic");
  assertTokenScope(tokens, "+", "keyword.operator.arithmetic");

  assertTokenScope(tokens, "switch", "keyword.control");
  assertTokenScope(tokens, "case", "keyword.control");
  assertTokenScope(tokens, "default", "keyword.control");
  assertTokenScope(tokens, "try", "keyword.control");
  assertTokenScope(tokens, "catch", "keyword.control");
  assertTokenScope(tokens, "throw", "keyword.control");
  assertTokenScope(tokens, "forEachReversed", "keyword.control");
  assertTokenScope(tokens, "forEachMember", "keyword.control");
  assertTokenScope(tokens, "forEachMemberAgent", "keyword.control");
  assertTokenScope(tokens, "forEachMemberTeam", "keyword.control");

  assertTokenScope(tokens, "_x", "variable.language");
  assertTokenScope(tokens, "_exception", "variable.language");
  assertTokenScope(tokens, "objNull", "constant.language");
});

test("Generated event handler snippets include HEMTT parameter names", async () => {
  const root = path.resolve(process.cwd(), "..", "..");
  const snippets = JSON.parse(
    await fs.readFile(
      path.join(root, "SQF-EventHandlerSnippets.sublime-completions"),
      "utf8"
    )
  );
  const anim = snippets.completions.find(
    (entry) =>
      typeof entry === "object" &&
      entry.trigger.startsWith("AnimChanged (EH)\t")
  );

  assert.ok(anim, "Expected an EH snippet for AnimChanged");
  assert.ok(
    anim.contents.includes('params ["_unit", "_anim"];'),
    "Expected AnimChanged params from HEMTT"
  );
  assert.ok(anim.contents.includes("$0"), "Expected a snippet cursor");
});

test("Grammar survives malformed and unterminated input", async () => {
  const tokens = await tokenizeFixture("malformed.sqf");
  assert.ok(tokens.length > 0, "Expected tokenization to produce tokens");
  // The point of this fixture is simply that no regex throws or hangs on
  // unterminated strings/comments, arrays, blocks, directives or numbers.
  assert.ok(
    tokens.some((token) => token.text.includes("_unclosed")),
    "Expected malformed input to still tokenize"
  );
});

test("Generated completion artifacts are deterministic and complete", async () => {
  const root = path.resolve(process.cwd(), "..", "..");
  const core = JSON.parse(
    await fs.readFile(path.join(root, "SQF.sublime-completions"), "utf8")
  );
  const events = JSON.parse(
    await fs.readFile(path.join(root, "SQF-EventName.sublime-completions"), "utf8")
  );
  const community = JSON.parse(
    await fs.readFile(
      path.join(root, "SQF-CommunityFunctions.sublime-completions"),
      "utf8"
    )
  );

  const triggerOf = (entry) => {
    if (typeof entry === "string") return entry;
    assert.ok(typeof entry.trigger === "string", "Completion object needs a trigger");
    return entry.trigger.split("\t", 1)[0];
  };
  const triggers = core.completions.map(triggerOf);

  assert.ok(
    core.scope.startsWith("source.sqf"),
    "Core completions must stay scoped to source.sqf"
  );
  assert.ok(triggers.includes("abs"), "Expected abs completion");
  assert.ok(
    triggers.includes("diag_captureFrame"),
    "Expected normalized diag_captureFrame completion"
  );
  for (const command of [
    "createHashMapFromArray",
    "getOrDefaultCall",
    "setPylonLoadout",
    "getOpticsMode",
    "vehicleReportRemoteTargets",
    "regexMatch"
  ]) {
    assert.ok(
      triggers.includes(command),
      `Expected newer command ${command} in core completions`
    );
  }
  assert.ok(
    triggers.includes("BIS_fnc_localize"),
    "Expected official function completion"
  );

  const getPylon = core.completions.find(
    (entry) =>
      typeof entry === "object" &&
      entry.trigger.startsWith("getPylonMagazines\t")
  );
  assert.ok(getPylon, "Expected a rich getPylonMagazines completion");
  assert.strictEqual(getPylon.contents, "getPylonMagazines");
  assert.match(getPylon.trigger, /Unary/);
  assert.match(getPylon.trigger, /Vehicle Loadouts/);

  const player = core.completions.find(
    (entry) => typeof entry === "object" && entry.trigger.startsWith("player\t")
  );
  assert.ok(player, "Expected a rich player completion");
  assert.match(player.trigger, /Nular/);

  const overloaded = core.completions.find(
    (entry) => typeof entry === "object" && entry.trigger.startsWith("action\t")
  );
  assert.ok(overloaded, "Expected a rich action completion");
  assert.match(overloaded.trigger, /Unary\/Binary/);

  const legacy = core.completions.find(
    (entry) => typeof entry === "object" && entry.trigger.startsWith("createTarget\t")
  );
  assert.ok(legacy, "Expected a rich legacy completion");
  assert.match(legacy.trigger, /Legacy/);

  const broken = core.completions.find(
    (entry) => typeof entry === "object" && entry.trigger.startsWith("allSites\t")
  );
  assert.ok(broken, "Expected a rich broken-command completion");
  assert.match(broken.trigger, /Broken Nular/);

  assert.ok(events.completions.includes("AnimChanged"), "Expected AnimChanged event");

  const communityTriggerOf = (entry) => {
    if (typeof entry === "string") return entry;
    assert.ok(typeof entry.trigger === "string", "Completion object needs a trigger");
    return entry.trigger.split("\t", 1)[0];
  };
  const communityTriggers = community.completions.map(communityTriggerOf);
  assert.ok(
    communityTriggers.includes(
      "ace_advanced_ballistics_fnc_calculateAmmoTemperatureVelocityShift"
    ),
    "Expected a community function completion"
  );

  const aceFunction = community.completions.find(
    (entry) =>
      typeof entry === "object" &&
      entry.trigger.startsWith(
        "ace_advanced_ballistics_fnc_calculateAmmoTemperatureVelocityShift\t"
      )
  );
  assert.ok(aceFunction, "Expected a rich community function completion");
  assert.strictEqual(
    aceFunction.trigger,
    "ace_advanced_ballistics_fnc_calculateAmmoTemperatureVelocityShift\t2 args · ACE"
  );

  const bisFunction = core.completions.find(
    (entry) =>
      typeof entry === "object" && entry.trigger.startsWith("BIS_fnc_localize\t")
  );
  assert.ok(bisFunction, "Expected a rich BIS_fnc_localize completion");
  assert.strictEqual(bisFunction.trigger, "BIS_fnc_localize\t1 arg · Arma 3");

  const sorted = [...triggers].sort((a, b) => {
    const al = a.toLowerCase();
    const bl = b.toLowerCase();
    if (al < bl) return -1;
    if (al > bl) return 1;
    if (a < b) return -1;
    if (a > b) return 1;
    return 0;
  });
  assert.deepStrictEqual(triggers, sorted, "Core completion triggers must be sorted");
});
