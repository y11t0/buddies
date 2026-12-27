//! What an agent tells the hook: the files a tool is about, or a command and how
//! it ended. Each agent has its own way to say it.

use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

use serde::Deserialize;
use serde_json::{Value, json};

use super::text::USER_FIRST;

/// The tools that change the files they name. Cursor calls every edit `Write`;
/// the names in lower case are omp's.
pub const EDITING: [&str; 5] = ["Edit", "Write", "apply_patch", "edit", "write"];
/// The server takes no more files than this at once.
const FILES_NAMED: usize = 50;
const PATCH_MARKS: [&str; 4] = [
    "*** Add File: ",
    "*** Update File: ",
    "*** Delete File: ",
    "*** Move to: ",
];

/// What an agent writes to a hook's standard input. Claude Code and Codex name
/// the session and its folder alike; Cursor has names of its own for both.
#[derive(Deserialize)]
pub struct Event {
    pub hook_event_name: String,
    session_id: Option<String>,
    conversation_id: Option<String>,
    cwd: Option<PathBuf>,
    #[serde(default)]
    workspace_roots: Vec<PathBuf>,
    #[serde(default)]
    pub tool_name: String,
    #[serde(default)]
    tool_input: Value,
    /// The same before a tool runs and after it has.
    pub tool_use_id: Option<String>,
    /// How many milliseconds a tool took, from Cursor.
    duration: Option<f64>,
    /// What a failed command printed, from Claude Code.
    #[serde(default)]
    error: Value,
    /// Whether the user stopped the command, from Claude Code.
    is_interrupt: Option<bool>,
    /// What a command printed, from Codex and omp as text and from Claude Code by its parts.
    #[serde(default)]
    tool_response: Value,
    /// What became of a command, from Cursor: JSON in a string.
    #[serde(default)]
    tool_output: Value,
    /// Why a command failed, from Cursor.
    #[serde(default)]
    error_message: Value,
    /// What omp keeps about a tool's result besides its text: the files it was
    /// about, and how a command ended.
    #[serde(default)]
    details: Value,
    /// Whether a tool failed, from omp.
    #[serde(default)]
    is_error: bool,
}

/// The agents differ in when they run a hook and in how they take what it says.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Dialect {
    /// Claude Code and Codex: before a tool runs, and when the user sends a prompt.
    Claude,
    /// Cursor: after a tool has run, and when a session starts.
    Cursor,
    /// omp: after a tool has run, and when the user sends a prompt.
    Omp,
}

/// What an event is about.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum About {
    /// The start of a turn, when there is no file yet.
    Turn,
    /// The files a tool names.
    Files,
    /// A command, before it runs or after it has.
    Command,
}

impl Event {
    /// Whose event this is and what it is about; nothing for an event the hook
    /// has no use for.
    pub fn kind(&self) -> Option<(Dialect, About)> {
        let tool = |shell: &str, other: Option<About>| match self.tool_name == shell {
            true => Some(About::Command),
            false => other,
        };
        let (dialect, about) = match self.hook_event_name.as_str() {
            "PreToolUse" => (Dialect::Claude, tool("Bash", Some(About::Files))),
            "PostToolUse" | "PostToolUseFailure" => (Dialect::Claude, tool("Bash", None)),
            "UserPromptSubmit" => (Dialect::Claude, Some(About::Turn)),
            "postToolUse" => (Dialect::Cursor, tool("Shell", Some(About::Files))),
            "postToolUseFailure" => (Dialect::Cursor, tool("Shell", None)),
            "sessionStart" => (Dialect::Cursor, Some(About::Turn)),
            // A script of omp's `eval` is looked through like a command.
            "tool_result" if self.tool_name == "eval" => (Dialect::Omp, Some(About::Command)),
            "tool_result" => (Dialect::Omp, tool("bash", Some(About::Files))),
            "before_agent_start" => (Dialect::Omp, Some(About::Turn)),
            _ => return None,
        };
        Some((dialect, about?))
    }

    /// The text a lesson's triggers are looked for in: the command, and what it
    /// printed. That it failed is not asked for: Codex does not say, and for
    /// Claude Code `npm test; git status` has worked whatever the tests did.
    pub fn said(&self) -> String {
        let command = self.command();
        let printed = match self.hook_event_name.as_str() {
            "PostToolUseFailure" => self.error.as_str().map(String::from),
            "PostToolUse" | "tool_result" => Some(printed(&self.tool_response)),
            "postToolUseFailure" => self.error_message.as_str().map(String::from),
            "postToolUse" => self.tool_output.as_str().map(printed_on_failure),
            _ => None,
        };
        format!("{command}\n{}", printed.unwrap_or_default())
    }

    pub fn command(&self) -> &str {
        let script = self.tool_input["code"].as_str();
        let command = self.tool_input["command"].as_str();
        command.or(script).unwrap_or_default()
    }

    /// The parts of a script that omp ran, each with how long it took and what it did.
    fn cells(&self) -> impl Iterator<Item = &Value> {
        self.details["cells"].as_array().into_iter().flatten()
    }

    /// The files a command names, and those omp saw a script read or write,
    /// whose names the script may have put together.
    pub fn named(&self, cwd: &Path) -> Vec<PathBuf> {
        let mut files = named(self.command(), cwd);
        let done = self
            .cells()
            .filter_map(|cell| cell["statusEvents"].as_array());
        let paths = done.flatten().filter_map(|did| did["path"].as_str());
        for file in paths.map(|path| cwd.join(path)) {
            if files.len() < FILES_NAMED && !files.contains(&file) && file.is_file() {
                files.push(file);
            }
        }
        files
    }

    /// Whether a command worked, where the agent says so. Claude Code runs one
    /// hook after a command that worked and another after one that failed.
    /// Codex runs the first after either, and passes no more than plain text.
    /// omp gives the exit code of one that failed, and none if it was stopped.
    /// A script is not asked about: it is seldom run again as it was.
    pub fn worked(&self) -> Option<bool> {
        let in_background = self.tool_input["run_in_background"] == true;
        match self.hook_event_name.as_str() {
            "PostToolUse" if self.tool_response.is_object() && !in_background => Some(true),
            "PostToolUseFailure" if self.is_interrupt != Some(true) => Some(false),
            "tool_result" if self.tool_name == "eval" => None,
            "tool_result" if self.is_error => self.details["exitCode"].is_i64().then_some(false),
            "tool_result" => {
                let going_on = ["async", "backgroundJobs"].map(|key| !self.details[key].is_null());
                (!going_on.contains(&true)).then_some(true)
            }
            _ => None,
        }
    }

    /// How many milliseconds a command took, where the agent says so.
    pub fn took(&self) -> Option<f64> {
        let script = self.cells().filter_map(|cell| cell["durationMs"].as_f64());
        let command = self.duration.or(self.details["wallTimeMs"].as_f64());
        command.or_else(|| script.reduce(|all, cell| all + cell))
    }

    pub fn folder(&self) -> Option<&PathBuf> {
        self.cwd.as_ref().or(self.workspace_roots.first())
    }

    pub fn session(&self) -> Option<&String> {
        self.session_id.as_ref().or(self.conversation_id.as_ref())
    }
}

impl Dialect {
    /// What the hook prints for the agent to add to the model's context.
    pub fn say(self, event: &str, text: &str) -> Value {
        let text = format!("{text}\n{USER_FIRST}");
        match self {
            Dialect::Claude => {
                let output = json!({"hookEventName": event, "additionalContext": text});
                json!({ "hookSpecificOutput": output })
            }
            Dialect::Cursor | Dialect::Omp => json!({ "additional_context": text }),
        }
    }
}

/// What a command printed: Codex and omp pass it as text, Claude Code as the text of each stream.
fn printed(response: &Value) -> String {
    let streams = [response, &response["stdout"], &response["stderr"]];
    let texts: Vec<&str> = streams.into_iter().filter_map(Value::as_str).collect();
    texts.join("\n")
}

/// What a command printed, if it failed. Cursor passes what became of a
/// command as JSON in a string, with its exit code and its output.
fn printed_on_failure(result: &str) -> String {
    let result: Value = serde_json::from_str(result).unwrap_or_default();
    let failed = result["exitCode"].as_i64().is_some_and(|code| code != 0);
    let fields = result.as_object().into_iter().flat_map(|all| all.values());
    let printed: Vec<&str> = fields.filter_map(Value::as_str).collect();
    match failed {
        true => printed.join("\n"),
        false => String::new(),
    }
}

/// The files a tool call is about: the files named in the patch for Codex's
/// `apply_patch`, those omp says a tool was about, otherwise the one file a
/// file tool names.
pub fn touched(event: &Event, dialect: Dialect, cwd: &Path) -> Vec<PathBuf> {
    let input = &event.tool_input;
    if dialect == Dialect::Omp {
        touched_in_omp(&event.tool_name, &event.details)
    } else if event.tool_name == "apply_patch" {
        let patch = input["command"].as_str().unwrap_or_default();
        let named = patch
            .lines()
            .filter_map(|line| PATCH_MARKS.iter().find_map(|mark| line.strip_prefix(mark)));
        named.map(|file| PathBuf::from(file.trim())).collect()
    } else if let Some(file) = input["file_path"].as_str() {
        vec![PathBuf::from(file)]
    } else if dialect == Dialect::Cursor {
        // Cursor does not say how its file tools name the file. It runs the hook
        // after the tool, so whatever in the tool's input is a file by then is it.
        let values = input
            .as_object()
            .into_iter()
            .flat_map(|input| input.values());
        let paths = values.filter_map(Value::as_str).map(PathBuf::from);
        paths.filter(|file| cwd.join(file).is_file()).collect()
    } else {
        Vec::new()
    }
}

/// The files a tool of omp was about. Its input may name a file with a range of
/// lines, or several files in a patch of one of many forms, so they are taken
/// from the result, which has them resolved. A call that failed has none.
fn touched_in_omp(tool: &str, details: &Value) -> Vec<PathBuf> {
    let path = |value: &Value| value.as_str().map(PathBuf::from);
    match tool {
        // It also reads folders and web pages.
        "read" => {
            let source = &details["meta"]["source"];
            let file = path(&source["value"]).filter(|_| source["type"] == "path");
            file.filter(|file| file.is_file()).into_iter().collect()
        }
        "write" => path(&details["resolvedPath"]).into_iter().collect(),
        "edit" => {
            let several = details["perFileResults"].as_array();
            let results = several.map_or(std::slice::from_ref(details), Vec::as_slice);
            let changed = results.iter().filter(|result| result["isError"] != true);
            // A file that was moved has the path it had as well.
            let paths = changed.flat_map(|result| [&result["sourcePath"], &result["path"]]);
            paths.filter_map(path).collect()
        }
        _ => Vec::new(),
    }
}

/// The files a command names, as far as its words tell: `cat src/pay.ts src/*.css`.
fn named(command: &str, cwd: &Path) -> Vec<PathBuf> {
    let here = glob::Pattern::escape(&cwd.to_string_lossy());
    let words = command.split(|c: char| c.is_whitespace() || "\"'`<>;|&".contains(c));
    let files = words.flat_map(|word| {
        let word = word.trim_matches(['(', ')']);
        // A shell reads `**` as `*` unless told otherwise, and a hook has no time to walk a tree.
        let word = word.replace("**", "*");
        match word.contains('*') && !word.starts_with('/') {
            true => glob::glob(&format!("{here}/{word}"))
                .into_iter()
                .flatten()
                .flatten()
                .collect(),
            false => vec![cwd.join(word)],
        }
    });
    let mut known = HashSet::new();
    let files = files.filter(|file| file.is_file() && known.insert(file.clone()));
    files.take(FILES_NAMED).collect()
}

/// The files among these that were written since a command began. A command does
/// not say what it changes, but the files it names tell when they last changed.
pub fn changed_since(began: Option<u64>, files: &[PathBuf]) -> Vec<PathBuf> {
    let written = |file: &&PathBuf| {
        let at = fs::metadata(file).and_then(|meta| meta.modified()).ok();
        let at = at.and_then(|at| at.duration_since(UNIX_EPOCH).ok());
        began.is_some_and(|began| at.is_some_and(|at| at.as_secs() >= began))
    };
    files.iter().filter(written).cloned().collect()
}

#[cfg(test)]
pub mod tests {
    use super::*;

    fn event(tool_name: &str, tool_input: Value) -> Event {
        let event = json!({
            "hook_event_name": "PreToolUse", "session_id": "s1", "cwd": "/work/shop",
            "tool_name": tool_name, "tool_input": tool_input,
        });
        serde_json::from_value(event).unwrap()
    }

    fn files(event: &Event) -> Vec<PathBuf> {
        let (dialect, _) = event.kind().unwrap();
        touched(event, dialect, event.folder().unwrap())
    }

    #[test]
    fn claude_code_file_tools_name_one_file() {
        let edit = event(
            "Edit",
            json!({"file_path": "/work/shop/src/pay.ts", "old_string": "a"}),
        );
        assert_eq!(files(&edit), [PathBuf::from("/work/shop/src/pay.ts")]);
        assert_eq!(edit.kind(), Some((Dialect::Claude, About::Files)));
        assert_eq!(edit.session().unwrap(), "s1");
    }

    #[test]
    fn a_codex_patch_names_every_file_it_changes() {
        let patch = "*** Begin Patch\n*** Update File: src/pay.ts\n@@\n-a\n+b\n\
                     *** Move to: src/payments.ts\n*** Add File: docs/pay.md\n+hi\n*** End Patch";
        let named = files(&event("apply_patch", json!({"command": patch})));
        assert_eq!(
            named,
            ["src/pay.ts", "src/payments.ts", "docs/pay.md"].map(PathBuf::from)
        );
    }

    #[test]
    fn other_tools_name_no_file() {
        assert!(files(&event("Grep", json!({"pattern": "cents"}))).is_empty());
        let stop = json!({"hook_event_name": "Stop", "session_id": "s1", "cwd": "/work/shop"});
        let stop: Event = serde_json::from_value(stop).unwrap();
        assert_eq!(stop.kind(), None);
    }

    /// A command event as an agent sends it, with what the agent adds about its outcome.
    pub fn command(name: &str, tool: &str, outcome: Value) -> Event {
        let mut event = json!({
            "hook_event_name": name, "session_id": "s1", "cwd": "/work/shop",
            "tool_name": tool, "tool_input": {"command": "npm test"},
        });
        event
            .as_object_mut()
            .unwrap()
            .extend(outcome.as_object().unwrap().clone());
        serde_json::from_value(event).unwrap()
    }

    #[test]
    fn a_command_and_what_it_printed_are_looked_through() {
        let before = command("PreToolUse", "Bash", json!({}));
        assert_eq!(before.kind(), Some((Dialect::Claude, About::Command)));
        assert_eq!(before.said(), "npm test\n");

        let failed = json!({"error": "Exit code 1\nCannot find module 'express'"});
        let failed = command("PostToolUseFailure", "Bash", failed);
        assert_eq!(failed.kind(), Some((Dialect::Claude, About::Command)));
        assert_eq!(
            failed.said(),
            "npm test\nExit code 1\nCannot find module 'express'"
        );

        // Codex says what a command printed and not how it ended.
        let codex = command("PostToolUse", "Bash", json!({"tool_response": "3 passed"}));
        assert_eq!(codex.said(), "npm test\n3 passed");
        // Claude Code says that a line worked when its last command did.
        let printed = json!({"stdout": "1 failed", "stderr": "ENOENT", "interrupted": false});
        let hidden = command("PostToolUse", "Bash", json!({"tool_response": printed}));
        assert_eq!(hidden.said(), "npm test\n1 failed\nENOENT");
        // After a file tool there is nothing to do: its files were asked about before it ran.
        let edited = command(
            "PostToolUse",
            "Edit",
            json!({"tool_response": {"filePath": "a"}}),
        );
        assert_eq!(edited.kind(), None);
    }

    #[test]
    fn only_claude_code_says_whether_a_command_worked() {
        let printed = json!({"stdout": "3 passed", "stderr": "", "interrupted": false});
        let passed = json!({"tool_response": printed});
        assert_eq!(
            command("PostToolUse", "Bash", passed.clone()).worked(),
            Some(true)
        );
        let failed = json!({"error": "Exit code 1", "is_interrupt": false});
        let failed = command("PostToolUseFailure", "Bash", failed);
        assert_eq!(failed.worked(), Some(false));

        let stopped = json!({"error": "stopped", "is_interrupt": true});
        let stopped = command("PostToolUseFailure", "Bash", stopped);
        assert_eq!(stopped.worked(), None);
        let codex = command("PostToolUse", "Bash", json!({"tool_response": "1 failed"}));
        assert_eq!(codex.worked(), None);
        // In the background it has only been started.
        let mut started = command("PostToolUse", "Bash", passed);
        started.tool_input["run_in_background"] = json!(true);
        assert_eq!(started.worked(), None);
    }

    #[test]
    fn a_command_is_about_the_files_it_names() {
        let root = std::env::temp_dir().join(format!("buddies [named] {}", std::process::id()));
        fs::create_dir_all(root.join("src/deep")).unwrap();
        for file in ["src/pay.ts", "src/tax.ts", "src/deep/old.ts", "notes.md"] {
            fs::write(root.join(file), "").unwrap();
        }
        let named = |command: &str| {
            let files = named(command, &root).into_iter();
            let files = files.map(|file| file.strip_prefix(&root).unwrap().display().to_string());
            files.collect::<Vec<_>>()
        };

        assert_eq!(
            named("head -20 'src/pay.ts'; cat notes.md"),
            ["src/pay.ts", "notes.md"]
        );
        assert_eq!(named("cat src/*.ts"), ["src/pay.ts", "src/tax.ts"]);
        assert_eq!(named("cat src/**/*.ts"), ["src/deep/old.ts"]);
        assert!(named("npm test -- src missing.ts *.zip").is_empty());
        assert_eq!(
            named("cat <<EOF >src/pay.ts\nhi\nEOF\npython3 -c 'open(\"notes.md\")'"),
            ["src/pay.ts", "notes.md"]
        );
        assert_eq!(named("cat notes.md && wc -l notes.md"), ["notes.md"]);
        fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn cursor_says_how_a_command_ended_inside_a_string() {
        let ended = |result: Value| json!({"tool_output": result.to_string()});
        let failed = ended(json!({"exitCode": 1, "stdout": "1 failed", "stderr": "ENOENT"}));
        let failed = command("postToolUse", "Shell", failed);
        assert_eq!(failed.kind(), Some((Dialect::Cursor, About::Command)));
        assert_eq!(failed.said(), "npm test\n1 failed\nENOENT");

        let passed = ended(json!({"exitCode": 0, "stdout": "ENOENT is handled"}));
        assert_eq!(command("postToolUse", "Shell", passed).said(), "npm test\n");
        let hidden = command(
            "postToolUse",
            "Shell",
            json!({"tool_output": {"redacted": true}}),
        );
        assert_eq!(hidden.said(), "npm test\n");

        let timed_out = json!({"error_message": "Command timed out after 30s"});
        let timed_out = command("postToolUseFailure", "Shell", timed_out);
        assert_eq!(timed_out.kind(), Some((Dialect::Cursor, About::Command)));
        assert_eq!(timed_out.said(), "npm test\nCommand timed out after 30s");
        assert_eq!(
            command("postToolUseFailure", "Read", json!({})).kind(),
            None
        );
    }

    /// A tool's result as `omp.js` passes it on.
    fn omp(tool: &str, is_error: bool, details: Value) -> Event {
        let event = json!({
            "hook_event_name": "tool_result", "session_id": "o1", "cwd": "/work/shop",
            "tool_name": tool, "tool_input": {"command": "npm test", "path": "src/pay.ts:5-10"},
            "tool_response": "1 failed", "details": details, "is_error": is_error,
        });
        serde_json::from_value(event).unwrap()
    }

    #[test]
    fn omp_says_which_files_a_tool_was_about() {
        let root = std::env::temp_dir().join(format!("buddies-omp-{}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        let pay = root.join("pay.ts");
        fs::write(&pay, "").unwrap();
        let read = |kind: &str, of: &Path| {
            let source = json!({"type": kind, "value": of});
            files(&omp("read", false, json!({"meta": {"source": source}})))
        };
        assert_eq!(read("path", &pay), std::slice::from_ref(&pay));
        assert!(read("path", &root).is_empty());
        assert!(read("url", &pay).is_empty());
        fs::remove_dir_all(&root).ok();

        let wrote = omp("write", false, json!({"resolvedPath": "/work/shop/new.ts"}));
        assert_eq!(wrote.kind(), Some((Dialect::Omp, About::Files)));
        assert_eq!(files(&wrote), [PathBuf::from("/work/shop/new.ts")]);
        let edited =
            json!({"diff": "", "path": "/work/shop/b.ts", "sourcePath": "/work/shop/a.ts"});
        assert_eq!(
            files(&omp("edit", false, edited)),
            ["/work/shop/a.ts", "/work/shop/b.ts"].map(PathBuf::from)
        );
        // Of several files some may have been changed though the call failed.
        let several = json!({"perFileResults": [
            {"path": "/work/shop/a.ts"},
            {"path": "/work/shop/b.ts", "isError": true},
        ]});
        assert_eq!(
            files(&omp("edit", true, several)),
            [PathBuf::from("/work/shop/a.ts")]
        );
        assert!(files(&omp("edit", true, json!({"errorKind": "no_match"}))).is_empty());
        assert!(files(&omp("read", true, Value::Null)).is_empty());
    }

    #[test]
    fn omp_says_how_a_command_ended() {
        let failed = omp("bash", true, json!({"exitCode": 1, "wallTimeMs": 71.8}));
        assert_eq!(failed.kind(), Some((Dialect::Omp, About::Command)));
        assert_eq!(failed.said(), "npm test\n1 failed");
        assert_eq!(failed.worked(), Some(false));
        assert_eq!(failed.took(), Some(71.8));

        let ended = |is_error, details| omp("bash", is_error, details).worked();
        assert_eq!(ended(false, json!({"wallTimeMs": 3.0})), Some(true));
        assert_eq!(ended(true, json!({"timedOut": true})), None);
        // In the background it has only been started.
        assert_eq!(ended(false, json!({"async": {"state": "running"}})), None);
        assert_eq!(ended(false, json!({"backgroundJobs": [{"id": "s"}]})), None);
    }

    #[test]
    fn a_script_in_omp_is_about_the_files_it_names_and_those_it_was_seen_to_use() {
        let root = std::env::temp_dir().join(format!("buddies-eval-{}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        for file in ["raw.ts", "built.ts", "both.ts"] {
            fs::write(root.join(file), "").unwrap();
        }
        let did = json!([
            {"op": "write", "path": root.join("built.ts")},
            {"op": "read", "path": "both.ts"},
            {"op": "read", "path": "gone.ts"},
            {"op": "run", "cmd": "ls"},
        ]);
        let cells = json!([{"durationMs": 900, "statusEvents": did}, {"durationMs": 600}]);
        let mut script = omp("eval", false, json!({"cells": cells}));
        script.tool_input =
            json!({"code": "await Bun.write('raw.ts', x); read('both.ts'); write(name, y)"});

        assert_eq!(script.kind(), Some((Dialect::Omp, About::Command)));
        let files = ["raw.ts", "both.ts", "built.ts"].map(|file| root.join(file));
        assert_eq!(script.named(&root), files);
        assert_eq!(script.took(), Some(1500.0));
        assert_eq!(script.worked(), None);
        fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn a_prompt_names_no_file() {
        let sent = json!({
            "hook_event_name": "UserPromptSubmit", "session_id": "s1", "cwd": "/work/shop",
            "prompt": "rename cents", "permission_mode": "default",
        });
        let event: Event = serde_json::from_value(sent).unwrap();
        assert_eq!(event.kind(), Some((Dialect::Claude, About::Turn)));
    }

    #[test]
    fn cursor_names_the_session_and_the_folder_its_own_way() {
        let root = std::env::temp_dir().join(format!("buddies-cursor-{}", std::process::id()));
        fs::create_dir_all(root.join("src")).unwrap();
        fs::write(root.join("src/pay.ts"), "export {}").unwrap();
        let start = json!({
            "hook_event_name": "sessionStart", "session_id": "c1", "conversation_id": "c1",
            "workspace_roots": [root], "cursor_version": "3.1", "is_background_agent": false,
        });
        let start: Event = serde_json::from_value(start).unwrap();
        assert_eq!(start.kind(), Some((Dialect::Cursor, About::Turn)));
        assert_eq!(
            (start.session().unwrap().as_str(), start.folder()),
            ("c1", Some(&root))
        );

        // The file is found whatever the tool calls it, and text that names no file is not.
        let read = |input: Value| -> Event {
            let read = json!({
                "hook_event_name": "postToolUse", "conversation_id": "c1", "cwd": root,
                "workspace_roots": [root], "tool_name": "Read", "tool_input": input,
                "tool_output": "{}",
            });
            serde_json::from_value(read).unwrap()
        };
        let named = read(json!({"file_path": root.join("src/pay.ts")}));
        assert_eq!(named.kind(), Some((Dialect::Cursor, About::Files)));
        assert_eq!(files(&named), [root.join("src/pay.ts")]);
        let other =
            read(json!({"target_file": "src/pay.ts", "content": "src/gone.ts", "limit": 9}));
        assert_eq!(files(&other), [PathBuf::from("src/pay.ts")]);
        assert_eq!(other.session().unwrap(), "c1");
        fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn each_agent_is_answered_in_its_own_form() {
        let claude = Dialect::Claude.say("PreToolUse", "hello");
        let cursor = Dialect::Cursor.say("postToolUse", "hello");
        let text = format!("hello\n{USER_FIRST}");
        let ours = json!({"hookEventName": "PreToolUse", "additionalContext": text});
        assert_eq!(claude, json!({ "hookSpecificOutput": ours }));
        assert_eq!(cursor, json!({ "additional_context": text }));
    }
}
