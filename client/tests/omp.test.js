// The module `buddies setup omp` installs, with a stand-in for omp and one for `buddies`.

import assert from "node:assert/strict";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, test } from "node:test";

import omp from "../src/setup/omp.js";

const PATH = process.env.PATH;
const MAIN = agent({ kind: "main", id: "main" });
const ADVISOR = agent({ kind: "sub", id: "advisor" });

let folder;
let on;

beforeEach(() => {
  folder = mkdtempSync(join(tmpdir(), "buddies-omp-"));
  process.env.PATH = `${folder}:${PATH}`;
  on = {};
  omp({ on: (event, handler) => (on[event] = handler) });
});

afterEach(() => {
  process.env.PATH = PATH;
  rmSync(folder, { recursive: true });
});

function agent(agent) {
  return { cwd: "/repo", sessionManager: { getSessionId: () => "s1" }, agent };
}

/** Puts a `buddies` on the path that keeps what it is told and prints `text`. */
function hookPrints(text, exit = 0) {
  writeFileSync(join(folder, "prints"), text);
  const program = `#!/bin/sh\ncd '${folder}'\ncat >> told\necho >> told\ncat prints\nexit ${exit}\n`;
  writeFileSync(join(folder, "buddies"), program);
  chmodSync(join(folder, "buddies"), 0o755);
}

const hookSays = (text) => hookPrints(JSON.stringify({ additional_context: text }));

/** The events the hook was told of. */
function told() {
  try {
    return readFileSync(join(folder, "told"), "utf8").trim().split("\n").map((line) => JSON.parse(line));
  } catch {
    return [];
  }
}

function result(toolName, more = {}) {
  return {
    type: "tool_result",
    toolName,
    input: { path: "a.py" },
    content: [{ type: "text", text: "as read" }],
    details: { lines: 1 },
    isError: false,
    ...more,
  };
}

const followedBy = (text) => ({
  content: [
    { type: "text", text: "as read" },
    { type: "text", text: `\n${text}` },
  ],
});

test("a tool's result is followed by what the hook says about it", async () => {
  hookSays("a lesson");
  assert.deepEqual(await on.tool_result(result("read"), MAIN), followedBy("a lesson"));
  assert.deepEqual(told(), [
    {
      hook_event_name: "tool_result",
      session_id: "s1",
      cwd: "/repo",
      tool_name: "read",
      tool_input: { path: "a.py" },
      tool_response: "as read",
      details: { lines: 1 },
      is_error: false,
    },
  ]);
});

test("a turn starts with what the hook says, except when a subagent is woken", async () => {
  hookSays("a decision");
  const start = { type: "before_agent_start" };
  assert.deepEqual(await on.before_agent_start(start, MAIN), {
    message: { customType: "buddies", content: "a decision", display: false },
  });
  assert.equal(await on.before_agent_start({ ...start, reason: "revive" }, MAIN), undefined);
  assert.deepEqual(told(), [{ hook_event_name: "before_agent_start", session_id: "s1", cwd: "/repo" }]);
});

test("what is said about a script's tools waits for the next result the model reads", async () => {
  const inScript = { parentToolCallId: "t1" };
  hookSays("first");
  assert.equal(await on.tool_result(result("read", inScript), MAIN), undefined);
  hookSays("second");
  assert.equal(await on.tool_result(result("edit", inScript), MAIN), undefined);
  // The hook has nothing to do with this tool, so it is not told of it.
  assert.deepEqual(await on.tool_result(result("todo"), MAIN), followedBy("first\nsecond"));
  assert.equal(await on.tool_result(result("todo"), MAIN), undefined);
  assert.deepEqual(told().map((event) => event.tool_name), ["read", "edit"]);
});

test("an advisor counts as a session of its own", async () => {
  hookSays("for the advisor");
  await on.tool_result(result("read", { parentToolCallId: "t1" }), ADVISOR);
  assert.equal(await on.tool_result(result("todo"), MAIN), undefined);
  assert.deepEqual(await on.tool_result(result("todo"), ADVISOR), followedBy("for the advisor"));
  await on.tool_result(result("read"), MAIN);
  assert.deepEqual(told().map((event) => event.session_id), ["s1-advisor", "s1"]);
});

test("the agent goes on as if nothing happened when the hook is silent, fails or is missing", async () => {
  const goesOn = async () => {
    assert.equal(await on.tool_result(result("bash"), MAIN), undefined);
    assert.equal(await on.before_agent_start({ type: "before_agent_start" }, MAIN), undefined);
  };
  hookPrints("");
  await goesOn();
  hookPrints("not JSON", 1);
  await goesOn();
  assert.equal(told().length, 4);
  process.env.PATH = join(folder, "nowhere");
  await goesOn();
});
