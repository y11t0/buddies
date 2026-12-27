// Written by `buddies setup omp`, which replaces this file when it is run again.
//
// omp hands its events to modules it loads and runs no commands of its own, so
// this passes them to `buddies hook` and what that prints back to the model.
// Everything else is decided there. Nothing here may get in the agent's way:
// every failure ends quietly.

import { spawn } from "node:child_process";

const BUDDIES = "buddies";
const TIMEOUT = 5000;
const TOOLS = new Set(["read", "edit", "write", "bash", "eval"]);

/** What `buddies hook` has to say about an event, or nothing. */
function ask(event) {
  return new Promise((resolve) => {
    const hook = spawn(BUDDIES, ["hook"], { stdio: ["pipe", "pipe", "ignore"], timeout: TIMEOUT });
    let said = "";
    hook.stdout.setEncoding("utf8").on("data", (part) => (said += part));
    hook.stdin.on("error", () => {});
    hook.on("error", () => resolve());
    hook.on("close", () => {
      try {
        resolve(JSON.parse(said).additional_context);
      } catch {
        resolve();
      }
    });
    hook.stdin.end(JSON.stringify(event));
  });
}

/**
 * The session as the hook is to know it. An advisor works in the session of the agent it
 * advises, and neither sees what the other was given, so it counts as one of its own.
 */
function session(ctx) {
  const id = ctx.sessionManager.getSessionId();
  return ctx.agent?.kind === "sub" ? `${id}-${ctx.agent.id}` : id;
}

/** @param {import("@oh-my-pi/pi-coding-agent").ExtensionAPI} pi */
export default function (pi) {
  // A tool that a script calls answers the script, which may parse it. What there is
  // to say about it waits here, by session, for the next result that the model reads itself.
  const held = new Map();

  const about = (event, ctx) =>
    ask({
      hook_event_name: event.type,
      session_id: session(ctx),
      cwd: ctx.cwd,
      ...(event.type === "tool_result" && {
        tool_name: event.toolName,
        tool_input: event.input,
        tool_response: event.content.map((part) => part.text ?? "").join("\n"),
        details: event.details,
        is_error: event.isError,
      }),
    });

  pi.on("before_agent_start", async (event, ctx) => {
    // A subagent that is woken takes nothing from here.
    if (event.reason === "revive") return;
    try {
      const said = await about(event, ctx);
      if (said) return { message: { customType: "buddies", content: said, display: false } };
    } catch {}
  });

  pi.on("tool_result", async (event, ctx) => {
    try {
      const id = session(ctx);
      const said = TOOLS.has(event.toolName) ? await about(event, ctx) : undefined;
      if (said) held.set(id, [...(held.get(id) ?? []), said]);
      if (event.parentToolCallId || !held.has(id)) return;
      // In the result and not as `additionalContext`, which has the weight of
      // instructions: these are teammates' words.
      const text = `\n${held.get(id).join("\n")}`;
      held.delete(id);
      return { content: [...event.content, { type: "text", text }] };
    } catch {}
  });
}
