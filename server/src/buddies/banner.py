from rich.text import Text

from buddies import __version__

ART = (
    ("   .---.", "   ", ".---."),
    ("  ( o o )", "-", "( o o )"),
    ("   `---'", "   ", "`---'"),
)
JADE = "rgb(63,203,174)"


def banner(role: str) -> Text:
    """Two linked buddies, the second in the logo's jade, with the role and version beside them."""
    labels = ("", Text("   buddies", style="bold"), Text(f"    {role} {__version__}", style="dim"))
    text = Text("\n")
    for (left, link, right), label in zip(ART, labels):
        text.append(left).append(link, style="dim").append(right, style=JADE)
        text.append(label).append("\n")
    return text
