use std::io::IsTerminal;

#[rustfmt::skip]
const ART: [[&str; 3]; 3] = [
    ["   .---.",  "   ", ".---."],
    ["  ( o o )", "-",   "( o o )"],
    ["   `---'",  "   ", "`---'"],
];
const JADE: &str = "38;2;63;203;174";
const GREEN: &str = "32";
const RED: &str = "31";
const BOLD: &str = "1";
const DIM: &str = "2";

/// Two linked buddies, the second in the logo's jade, with the version beside them.
pub fn banner() -> String {
    let version = format!("    client {}", env!("CARGO_PKG_VERSION"));
    let labels = [
        String::new(),
        paint(BOLD, "   buddies"),
        paint(DIM, &version),
    ];
    let mut out = String::from("\n");
    for ([left, link, right], label) in ART.iter().zip(labels) {
        out.push_str(left);
        out.push_str(&paint(DIM, link));
        out.push_str(&paint(JADE, right));
        out.push_str(&label);
        out.push('\n');
    }
    out.push('\n');
    out
}

pub fn ok(message: &str) -> String {
    format!("\n  {} {message}\n", paint(GREEN, "✓"))
}

/// A success line with a dim second line under it.
pub fn ok_with(message: &str, detail: &str) -> String {
    format!(
        "\n  {} {message}\n    {}\n",
        paint(GREEN, "✓"),
        paint(DIM, detail)
    )
}

pub fn fail(message: &str, hint: &str) -> String {
    format!(
        "\n  {} {message}\n    {}\n",
        paint(RED, "✗"),
        paint(DIM, hint)
    )
}

/// A bold title with dim lines under it.
pub fn entry(title: &str, lines: &[String]) -> String {
    let mut out = format!("\n  {}\n", paint(BOLD, title));
    for line in lines {
        out.push_str(&format!("    {}\n", paint(DIM, line)));
    }
    out
}

/// How long ago something happened, to the precision anyone needs.
pub fn ago(minutes: u64) -> String {
    match minutes {
        0 => "just now".to_string(),
        1..60 => format!("{minutes} min ago"),
        60..1440 => format!("{} h ago", minutes / 60),
        _ => format!("{} d ago", minutes / 1440),
    }
}

/// Wrap text in an ANSI style, unless output is piped or the user asked for no colour.
fn paint(style: &str, text: &str) -> String {
    if std::io::stdout().is_terminal() && std::env::var_os("NO_COLOR").is_none() {
        format!("\x1b[{style}m{text}\x1b[0m")
    } else {
        text.to_string()
    }
}
