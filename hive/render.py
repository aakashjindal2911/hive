"""Turn agent Markdown into safe HTML, and a whole campaign into one Markdown document."""
from __future__ import annotations

import re
from functools import lru_cache

from markdown_it import MarkdownIt

from . import agents as team

# html=False escapes any raw HTML in model output instead of passing it to the browser, and
# images are off so a reply cannot make the page load arbitrary remote files.
_markdown = (
    MarkdownIt("commonmark", {"html": False, "breaks": True})
    .enable(["table", "strikethrough"])
    .disable("image")
)


def _open_links_in_new_tab(self, tokens, idx, options, env):
    tokens[idx].attrSet("target", "_blank")
    tokens[idx].attrSet("rel", "noopener noreferrer")
    return self.renderToken(tokens, idx, options, env)


_markdown.add_render_rule("link_open", _open_links_in_new_tab)


@lru_cache(maxsize=512)
def to_html(markdown: str) -> str:
    return _markdown.render(markdown)


def word_count(markdown: str) -> int:
    return len(re.findall(r"\b[\w'’-]+\b", markdown))


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "campaign"


def campaign_markdown(campaign: dict) -> str:
    """The whole campaign as one Markdown document, for download or hand-off."""
    out = [f"# {campaign['title']}", "", "## Brief", "", campaign["brief"], ""]
    plan = campaign.get("strategy")
    if plan:
        out += ["## Strategy", "", team.strategy_text(plan), ""]
    for piece in campaign["deliverables"]:
        if piece["content"]:
            out += ["---", "", piece["content"], ""]
    if campaign.get("review_summary"):
        out += ["---", "", "## Brand review", "", campaign["review_summary"], ""]
        for piece in campaign["deliverables"]:
            notes = (piece.get("review") or {}).get("notes") or []
            if notes:
                name = team.specialist(piece["agent"]).deliverable
                out += [f"**{name}: changes requested**", "", *[f"- {note}" for note in notes], ""]
    return "\n".join(out)
