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
}

pub struct Outcome {
    /// The file the hook was written to.
    pub hooks: PathBuf,
    /// The command that registers the MCP server, and whether running it worked.
    pub register: String,
    pub registered: bool,
    pub next: &'static str,
}

pub fn run(agent: Agent, server: &str) -> Result<Outcome, Box<dyn Error>> {
    let buddies = env::current_exe()?.display().to_string();
    let hooks = agent.hooks_file()?;
    add_hooks(&hooks, agent.matcher(), &format!("\"{buddies}\" hook"))?;

    let program = agent.program();
    let add = agent.register(&format!("{server}/mcp"), &buddies);
    Command::new(program).args(agent.unregister()).output().ok();
    let registered = Command::new(program).args(&add).output();
    Ok(Outcome {
        hooks,
        register: std::iter::once(program.to_string())
            .chain(add.iter().map(|arg| quoted(arg)))
            .collect::<Vec<_>>()
            .join(" "),
        registered: registered.is_ok_and(|output| output.status.success()),
        next: agent.next(),
    })
}

impl Agent {
    fn program(self) -> &'static str {
        match self {
            Agent::Claude => "claude",
            Agent::Codex => "codex",
        }
    }

    /// Both agents keep hooks in the same JSON shape, in different files.
    fn hooks_file(self) -> io::Result<PathBuf> {
        let (variable, folder, file) = match self {
            Agent::Claude => ("CLAUDE_CONFIG_DIR", ".claude", "settings.json"),
            Agent::Codex => ("CODEX_HOME", ".codex", "hooks.json"),
        };
        let folder = match env::var_os(variable) {
            Some(custom) => PathBuf::from(custom),
            None => config::home()?.join(folder),
        };
        Ok(folder.join(file))
    }

    /// The tools that name the files they touch.
    fn matcher(self) -> &'static str {
        match self {
            Agent::Claude => "Read|Edit|Write",
            Agent::Codex => "apply_patch",
        }
    }

    fn unregister(self) -> &'static [&'static str] {
        match self {
            Agent::Claude => &["mcp", "remove", "--scope", "user", "buddies"],
            Agent::Codex => &["mcp", "remove", "buddies"],
        }
    }

    fn register(self, url: &str, buddies: &str) -> Vec<String> {
        let args: Vec<&str> = match self {
            // Claude Code asks `buddies headers` for the token each time it connects.
            Agent::Claude => {
                let helper = format!("\"{buddies}\" headers");
                let entry = json!({"type": "http", "url": url, "headersHelper": helper});
                let entry = entry.to_string();
                return ["mcp", "add-json", "--scope", "user", "buddies", &entry]
                    .map(String::from)
                    .to_vec();
            }
            Agent::Codex => vec![
                "mcp",
                "add",
                "buddies",
                "--url",
                url,
                "--bearer-token-env-var",
                "BUDDIES_TOKEN",
            ],
        };
        args.into_iter().map(String::from).collect()
    }

    fn next(self) -> &'static str {
        match self {
            Agent::Claude => "Start a new Claude Code session to pick it up.",
            Agent::Codex => {
                "Codex runs a new hook only after you review it: type /hooks in Codex once.\n    \
                 Its MCP connection reads your token from BUDDIES_TOKEN; export it in your shell profile."
            }
        }
    }
}

/// Add our hook to the agent's file, replacing an earlier one and keeping
/// everything else. It runs before the tools `matcher` names, and when the
/// user sends a prompt.
fn add_hooks(file: &Path, matcher: &str, command: &str) -> Result<(), Box<dyn Error>> {
    let mut settings: Value = match fs::read_to_string(file) {
        Ok(text) => serde_json::from_str(&text)
            .map_err(|error| format!("{} is not valid JSON: {error}", file.display()))?,
        Err(error) if error.kind() == io::ErrorKind::NotFound => json!({}),
        Err(error) => return Err(error.into()),
    };
    let hook = json!({"type": "command", "command": command, "timeout": 5});
    let ours = [
        ("PreToolUse", json!({"matcher": matcher, "hooks": [hook]})),
        ("UserPromptSubmit", json!({"hooks": [hook]})),
    ];
    for (event, group) in ours {
        let groups = &mut settings["hooks"][event];
        if groups.is_null() {
            *groups = json!([]);
        }
        let groups = groups
            .as_array_mut()
            .ok_or_else(|| format!("{} has hooks in a shape we do not know", file.display()))?;
        groups.retain(|group| !is_ours(group));
        groups.push(group);
    }

    fs::create_dir_all(file.parent().unwrap_or(file))?;
    fs::write(file, serde_json::to_string_pretty(&settings)? + "\n")?;
    Ok(())
}

fn is_ours(group: &Value) -> bool {
    let hooks = group["hooks"].as_array();
    hooks.is_some_and(|hooks| {
        hooks.iter().any(|hook| {
            let command = hook["command"].as_str().unwrap_or_default();
            command.contains("buddies") && command.ends_with(" hook")
        })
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

        add_hooks(&file, "Read", "\"/old/buddies\" hook").unwrap();
        add_hooks(&file, "Read|Edit|Write", "\"/usr/bin/buddies\" hook").unwrap();

        let after: Value = serde_json::from_str(&fs::read_to_string(&file).unwrap()).unwrap();
        let ours = json!({"type": "command", "command": "\"/usr/bin/buddies\" hook", "timeout": 5});
        let before_tools = json!([theirs, {"matcher": "Read|Edit|Write", "hooks": [ours]}]);
        let hooks = json!({"PreToolUse": before_tools, "UserPromptSubmit": [{"hooks": [ours]}]});
        assert_eq!(after, json!({"model": "opus", "hooks": hooks}));
        fs::remove_file(&file).ok();
    }

    #[test]
    fn a_settings_file_that_is_not_json_is_left_alone() {
        let file = env::temp_dir().join(format!("buddies-broken-{}.json", std::process::id()));
        fs::write(&file, "{ // comment").unwrap();

        assert!(add_hooks(&file, "Read", "buddies hook").is_err());
        assert_eq!(fs::read_to_string(&file).unwrap(), "{ // comment");
        fs::remove_file(&file).ok();
    }

    #[test]
    fn arguments_are_quoted_only_when_a_shell_needs_it() {
        assert_eq!(quoted("--scope"), "--scope");
        assert_eq!(quoted("{\"a\": \"it's\"}"), "'{\"a\": \"it'\\''s\"}'");
    }
}
