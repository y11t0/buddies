//! `buddies setup`: connects one coding agent to Buddies, in the user's own
//! configuration for that agent.

use std::error::Error;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::{env, fs, io};

use clap::ValueEnum;
use serde_json::{Value, json};

use crate::config;

#[derive(Clone, Copy, ValueEnum)]
pub enum Agent {
    /// Claude Code
    Claude,
    /// OpenAI Codex CLI
    Codex,
    /// Cursor
    Cursor,
    /// omp (oh-my-pi)
    Omp,
}

pub struct Outcome {
    /// The file the hook was written to.
    pub hooks: PathBuf,
    /// Whether the MCP server was registered, or else what to do by hand.
    pub registered: Result<(), String>,
    pub next: &'static str,
}

type Registration = (&'static str, &'static [&'static str], Vec<String>);

/// The module that runs the hook in omp.
const OMP: &str = include_str!("setup/omp.js");

pub fn run(agent: Agent, server: &str) -> Result<Outcome, Box<dyn Error>> {
    let buddies = env::current_exe()?.display().to_string();
    let folder = agent.folder()?;
    let hooks = folder.join(agent.hooks_file());
    match agent {
        Agent::Omp => add_module(&hooks, &buddies)?,
        _ => add_hooks(&hooks, agent, &format!("\"{buddies}\" hook"))?,
    }

    let url = format!("{server}/mcp");
    let registered = match agent.register(&url, &buddies) {
        Some((program, remove, add)) => {
            Command::new(program).args(remove).output().ok();
            let added = Command::new(program).args(&add).output();
            let typed: Vec<String> = add.iter().map(|arg| quoted(arg)).collect();
            match added.is_ok_and(|output| output.status.success()) {
                true => Ok(()),
                false => Err(format!("Run: {program} {}", typed.join(" "))),
            }
        }
        // Cursor and omp have no command for it: the server goes in their `mcp.json`.
        None => add_server(&folder.join("mcp.json"), agent.server(&url, &buddies))
            .map_err(|error| error.to_string()),
    };
    Ok(Outcome {
        hooks,
        registered,
        next: agent.next(),
    })
}

impl Agent {
    /// Where the agent keeps its user's configuration.
    fn folder(self) -> io::Result<PathBuf> {
        let (variable, folder) = match self {
            Agent::Claude => (Some("CLAUDE_CONFIG_DIR"), ".claude"),
            Agent::Codex => (Some("CODEX_HOME"), ".codex"),
            Agent::Cursor => (None, ".cursor"),
            Agent::Omp => (Some("PI_CODING_AGENT_DIR"), ".omp/agent"),
        };
        match variable.and_then(env::var_os) {
            Some(custom) => Ok(PathBuf::from(custom)),
            None => Ok(config::home()?.join(folder)),
        }
    }

    fn hooks_file(self) -> &'static str {
        match self {
            Agent::Claude => "settings.json",
            Agent::Codex | Agent::Cursor => "hooks.json",
            Agent::Omp => "extensions/buddies.js",
        }
    }

    /// When the agent is to run the hook: around the tools that name the files
    /// they touch, around commands, and when a turn starts. Claude Code and
    /// Codex share a shape and take what a hook says before a tool runs; Cursor
    /// has its own shape and takes it only after one, and at the start of a
    /// session. Claude Code and Cursor run a hook of its own after a command
    /// that failed; Codex has one hook for after any command. omp runs a module
    /// of ours in place of commands, and that names its events itself.
    fn hooks(self, command: &str) -> Vec<(&'static str, Value)> {
        let hook = json!({"type": "command", "command": command, "timeout": 5});
        let around = |tools: &str| json!({"matcher": tools, "hooks": [hook]});
        let after = |tools: &str| json!({"command": command, "matcher": tools, "timeout": 5});
        match self {
            Agent::Claude => vec![
                ("PreToolUse", around("Read|Edit|Write|Bash")),
                ("PostToolUse", around("Bash")),
                ("PostToolUseFailure", around("Bash")),
                ("UserPromptSubmit", json!({"hooks": [hook]})),
            ],
            Agent::Codex => vec![
                ("PreToolUse", around("apply_patch|Bash")),
                ("PostToolUse", around("Bash")),
                ("UserPromptSubmit", json!({"hooks": [hook]})),
            ],
            Agent::Cursor => vec![
                ("postToolUse", after("Read|Write|Shell")),
                ("postToolUseFailure", after("Shell")),
                ("sessionStart", json!({"command": command, "timeout": 5})),
            ],
            Agent::Omp => vec![],
        }
    }

    /// The MCP server as an entry of the agent's `mcp.json`. The file is not
    /// private, so the token stays out of it: Cursor reads it from the
    /// environment, and omp asks `buddies token` for it.
    fn server(self, url: &str, buddies: &str) -> Value {
        let bearer = match self {
            Agent::Omp => format!("!printf 'Bearer %s' \"$(\"{buddies}\" token)\""),
            _ => "Bearer ${env:BUDDIES_TOKEN}".to_string(),
        };
        let mut entry = json!({"url": url, "headers": {"Authorization": bearer}});
        if matches!(self, Agent::Omp) {
            entry["type"] = json!("http");
        }
        entry
    }

    /// The agent's program with what it takes to drop an earlier registration
    /// of the MCP server and to add this one, where the agent has such commands.
    fn register(self, url: &str, buddies: &str) -> Option<Registration> {
        match self {
            // Claude Code asks `buddies headers` for the token each time it connects.
            Agent::Claude => {
                let helper = format!("\"{buddies}\" headers");
                let entry = json!({"type": "http", "url": url, "headersHelper": helper});
                let entry = entry.to_string();
                let remove = &["mcp", "remove", "--scope", "user", "buddies"];
                let add = ["mcp", "add-json", "--scope", "user", "buddies", &entry];
                Some(("claude", remove, add.map(String::from).to_vec()))
            }
            Agent::Codex => {
                let token = "--bearer-token-env-var";
                let add = [
                    "mcp",
                    "add",
                    "buddies",
                    "--url",
                    url,
                    token,
                    "BUDDIES_TOKEN",
                ];
                let remove = &["mcp", "remove", "buddies"];
                Some(("codex", remove, add.map(String::from).to_vec()))
            }
            Agent::Cursor | Agent::Omp => None,
        }
    }

    fn next(self) -> &'static str {
        match self {
            Agent::Claude => "Start a new Claude Code session to pick it up.",
            Agent::Codex => {
                "Codex runs a new hook only after you review it: type /hooks in Codex once.\n    \
                 Its MCP connection reads your token from BUDDIES_TOKEN: put this in your shell profile.\n    \
                 export BUDDIES_TOKEN=$(buddies token)"
            }
            Agent::Cursor => {
                "Restart Cursor to pick it up.\n    \
                 Its MCP connection reads your token from BUDDIES_TOKEN: put this in your shell profile.\n    \
                 export BUDDIES_TOKEN=$(buddies token)"
            }
            Agent::Omp => "Start a new omp session to pick it up.",
        }
    }
}

/// Write the module omp loads, with the path of this program in it.
fn add_module(file: &Path, buddies: &str) -> io::Result<()> {
    let ours = format!("const BUDDIES = {};", json!(buddies));
    let module = OMP.replacen("const BUDDIES = \"buddies\";", &ours, 1);
    fs::create_dir_all(file.parent().unwrap_or(file))?;
    fs::write(file, module)
}

/// Add our hooks to the agent's file, replacing earlier ones of ours and
/// keeping everything else.
fn add_hooks(file: &Path, agent: Agent, command: &str) -> Result<(), Box<dyn Error>> {
    let mut settings = read(file)?;
    if matches!(agent, Agent::Cursor) && settings["version"].is_null() {
        settings["version"] = json!(1);
    }
    let unknown = || format!("{} has hooks in a shape we do not know", file.display());
    let hooks = object(&mut settings, "hooks").ok_or_else(unknown)?;
    for (event, group) in agent.hooks(command) {
        let groups = &mut hooks[event];
        if groups.is_null() {
            *groups = json!([]);
        }
        let groups = groups.as_array_mut().ok_or_else(unknown)?;
        groups.retain(|group| !is_ours(group));
        groups.push(group);
    }
    write(file, &settings)
}

/// Add the server to an agent's `mcp.json`, next to any others.
fn add_server(file: &Path, server: Value) -> Result<(), Box<dyn Error>> {
    let mut settings = read(file)?;
    let unknown = || format!("{} has servers in a shape we do not know", file.display());
    let servers = object(&mut settings, "mcpServers").ok_or_else(unknown)?;
    servers["buddies"] = server;
    write(file, &settings)
}

/// An agent's JSON file as an object; an empty one for a file that is not there.
fn read(file: &Path) -> Result<Value, Box<dyn Error>> {
    let settings: Value = match fs::read_to_string(file) {
        Ok(text) => serde_json::from_str(&text)
            .map_err(|error| format!("{} is not valid JSON: {error}", file.display()))?,
        Err(error) if error.kind() == io::ErrorKind::NotFound => json!({}),
        Err(error) => return Err(error.into()),
    };
    match settings.is_object() {
        true => Ok(settings),
        false => Err(format!("{} is not a JSON object", file.display()).into()),
    }
}

fn write(file: &Path, settings: &Value) -> Result<(), Box<dyn Error>> {
    fs::create_dir_all(file.parent().unwrap_or(file))?;
    fs::write(file, serde_json::to_string_pretty(settings)? + "\n")?;
    Ok(())
}

/// The object under `key` of an object, made if it is not there yet.
fn object<'a>(settings: &'a mut Value, key: &str) -> Option<&'a mut Value> {
    let inner = &mut settings[key];
    if inner.is_null() {
        *inner = json!({});
    }
    inner.is_object().then_some(inner)
}

/// Whether a hook entry runs `buddies hook`, in either agent's shape.
fn is_ours(group: &Value) -> bool {
    let nested = group["hooks"].as_array().into_iter().flatten();
    std::iter::once(group).chain(nested).any(|hook| {
        let command = hook["command"].as_str().unwrap_or_default();
        command.contains("buddies") && command.ends_with(" hook")
    })
}

/// An argument as it would be typed in a shell.
fn quoted(arg: &str) -> String {
    let plain = |c: char| c.is_ascii_alphanumeric() || "-_./:=".contains(c);
    if !arg.is_empty() && arg.chars().all(plain) {
        arg.to_string()
    } else {
        format!("'{}'", arg.replace('\'', "'\\''"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_hook_is_added_once_and_other_settings_are_kept() {
        let file = env::temp_dir().join(format!("buddies-setup-{}.json", std::process::id()));
        let theirs = json!({"matcher": "Bash", "hooks": [{"type": "command", "command": "lint"}]});
        let before = json!({"model": "opus", "hooks": {"PreToolUse": [theirs.clone()]}});
        fs::write(&file, before.to_string()).unwrap();

        add_hooks(&file, Agent::Codex, "\"/old/buddies\" hook").unwrap();
        add_hooks(&file, Agent::Claude, "\"/usr/bin/buddies\" hook").unwrap();

        let after: Value = serde_json::from_str(&fs::read_to_string(&file).unwrap()).unwrap();
        let ours = json!({"type": "command", "command": "\"/usr/bin/buddies\" hook", "timeout": 5});
        let before_tools = json!([theirs, {"matcher": "Read|Edit|Write|Bash", "hooks": [ours]}]);
        let hooks = json!({
            "PreToolUse": before_tools,
            "PostToolUse": [{"matcher": "Bash", "hooks": [ours]}],
            "UserPromptSubmit": [{"hooks": [ours]}],
            "PostToolUseFailure": [{"matcher": "Bash", "hooks": [ours]}],
        });
        assert_eq!(after, json!({"model": "opus", "hooks": hooks}));
        fs::remove_file(&file).ok();
    }

    #[test]
    fn a_settings_file_that_is_not_json_is_left_alone() {
        let file = env::temp_dir().join(format!("buddies-broken-{}.json", std::process::id()));
        fs::write(&file, "{ // comment").unwrap();

        assert!(add_hooks(&file, Agent::Claude, "buddies hook").is_err());
        assert_eq!(fs::read_to_string(&file).unwrap(), "{ // comment");
        for unknown in ["[]", "{\"hooks\": []}", "{\"hooks\": {\"PreToolUse\": {}}}"] {
            fs::write(&file, unknown).unwrap();
            assert!(add_hooks(&file, Agent::Claude, "buddies hook").is_err());
            assert_eq!(fs::read_to_string(&file).unwrap(), unknown);
        }
        fs::remove_file(&file).ok();
    }

    #[test]
    fn cursor_gets_its_own_shape_of_hooks_and_the_server_without_the_token() {
        let folder = env::temp_dir().join(format!("buddies-cursor-setup-{}", std::process::id()));
        fs::create_dir_all(&folder).unwrap();
        let (hooks, servers) = (folder.join("hooks.json"), folder.join("mcp.json"));
        let theirs = json!({"command": "./format.sh"});
        let before = json!({"version": 1, "hooks": {"afterFileEdit": [theirs]}});
        fs::write(&hooks, before.to_string()).unwrap();
        fs::write(
            &servers,
            json!({"mcpServers": {"db": {"command": "npx"}}}).to_string(),
        )
        .unwrap();

        for _ in 0..2 {
            add_hooks(&hooks, Agent::Cursor, "\"/usr/bin/buddies\" hook").unwrap();
            let server = Agent::Cursor.server("http://127.0.0.1:8090/mcp", "/usr/bin/buddies");
            add_server(&servers, server).unwrap();
        }

        let after: Value = serde_json::from_str(&fs::read_to_string(&hooks).unwrap()).unwrap();
        let command = "\"/usr/bin/buddies\" hook";
        let ours = json!({
            "afterFileEdit": [theirs],
            "postToolUse": [{"command": command, "matcher": "Read|Write|Shell", "timeout": 5}],
            "postToolUseFailure": [{"command": command, "matcher": "Shell", "timeout": 5}],
            "sessionStart": [{"command": command, "timeout": 5}],
        });
        assert_eq!(after, json!({"version": 1, "hooks": ours}));
        let after: Value = serde_json::from_str(&fs::read_to_string(&servers).unwrap()).unwrap();
        let headers = json!({"Authorization": "Bearer ${env:BUDDIES_TOKEN}"});
        let buddies = json!({"url": "http://127.0.0.1:8090/mcp", "headers": headers});
        assert_eq!(
            after,
            json!({"mcpServers": {"db": {"command": "npx"}, "buddies": buddies}})
        );
        fs::remove_dir_all(&folder).ok();
    }

    #[test]
    fn omp_gets_a_module_that_runs_this_program_and_the_server_without_the_token() {
        let folder = env::temp_dir().join(format!("buddies-omp-setup-{}", std::process::id()));
        let file = folder.join(Agent::Omp.hooks_file());
        for path in ["/old/buddies", "/my \"own\"/buddies"] {
            add_module(&file, path).unwrap();
        }
        let module = fs::read_to_string(&file).unwrap();
        assert!(module.contains("\nconst BUDDIES = \"/my \\\"own\\\"/buddies\";\n"));
        assert_eq!(module.matches("const BUDDIES").count(), 1);
        fs::remove_dir_all(&folder).ok();

        let bearer = "!printf 'Bearer %s' \"$(\"/usr/bin/buddies\" token)\"";
        assert_eq!(
            Agent::Omp.server("http://127.0.0.1:8090/mcp", "/usr/bin/buddies"),
            json!({"type": "http", "url": "http://127.0.0.1:8090/mcp",
                   "headers": {"Authorization": bearer}})
        );
    }

    #[test]
    fn arguments_are_quoted_only_when_a_shell_needs_it() {
        assert_eq!(quoted("--scope"), "--scope");
        assert_eq!(quoted("{\"a\": \"it's\"}"), "'{\"a\": \"it'\\''s\"}'");
    }
}
