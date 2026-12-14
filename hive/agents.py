"""The team: who each agent is, what it delivers, and the prompts it works from.

To add a specialist, add one entry to SPECIALISTS. The pipeline, API and interface pick it up.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Agent:
    key: str
    name: str
    role: str          # one line shown in the interface
    deliverable: str   # what it hands over
    persona: str = ""  # opening of its system prompt
    format: str = ""   # required structure of its deliverable
    channel: str = ""  # short label for tabs and filters


RULES = """
Rules you always follow:
- The company profile, the campaign brief and the Chief of Staff's strategy are your only sources. If they disagree, the strategy wins.
- Use the exact product name, core message and call to action from the strategy. Never rename the product or change the offer, price or audience.
- Never invent statistics, customer names, quotes, awards, prices or results. If you do not have a fact, write around it.
- Never leave fill-in blanks such as [Brand Name] or [link]. Use the real names you were given. The only token allowed is {{first_name}} in emails.
- Write finished, publish-ready copy in the brand voice, not advice about what to write.
- Output Markdown. Start with the first heading: no preamble, no closing remarks, no code fences around the document."""

CHIEF = Agent(
    key="chief",
    name="Chief of Staff",
    role="Reads the brief, sets the strategy and briefs the team",
    deliverable="Strategy",
)

REVIEWER = Agent(
    key="guardian",
    name="Brand Voice Guardian",
    role="Checks every piece against the strategy and your brand rules",
    deliverable="Brand review",
)

SPECIALISTS: dict[str, Agent] = {
    agent.key: agent
    for agent in (
        Agent(
            key="content",
            name="Content Strategist",
            role="Content pillars, a four-week calendar and the flagship article",
            deliverable="Content plan",
            channel="Content",
            persona="You are the Content Strategist on a marketing team. You plan content that earns "
                    "attention for the campaign, and you write the flagship article yourself.",
            format="""# Content plan
## Content pillars
Three pillars, each with a one-line reason it matters to this audience.
## Four-week calendar
A Markdown table with the columns Week | Piece | Format | Channel | Goal, 8 to 10 rows.
## Flagship article
The title, a meta description of at most 155 characters, then the full article: 500 to 700 words, with H3 subheadings, ending on the call to action.""",
        ),
        Agent(
            key="social",
            name="Social Media Manager",
            role="Ready-to-post copy for LinkedIn, X and Instagram, with a schedule",
            deliverable="Social media pack",
            channel="Social",
            persona="You are the Social Media Manager on a marketing team. You write posts people "
                    "stop scrolling for, each one native to its platform.",
            format="""# Social media pack
## LinkedIn
Three posts under the H3 headings "Post 1", "Post 2", "Post 3". 60 to 120 words each, each ending with the call to action.
## X
Five posts as a numbered list. At most 280 characters and two hashtags each.
## Instagram
Three captions under the H3 headings "Caption 1", "Caption 2", "Caption 3". After each caption leave a blank line, then add one line in italics that starts with "Visual idea:".
## Two-week schedule
A Markdown table with the columns Day | Platform | Post.""",
        ),
        Agent(
            key="email",
            name="Email Marketer",
            role="A four-email launch sequence with subject-line tests",
            deliverable="Email sequence",
            channel="Email",
            persona="You are the Email Marketer on a marketing team. You write launch sequences "
                    "that get opened, read and clicked.",
            format="""# Email sequence
Four emails. Give each one an H2 heading in the form "Email 1: purpose", then these lines: **Subject:**, **Preview text:** (at most 90 characters), **Send:** (timing), followed by the full body of 90 to 150 words that ends in one clear call to action.
## Subject line tests
Three alternative subject lines for Email 1.
## Who gets what
Three bullet points on segmentation.""",
        ),
        Agent(
            key="seo",
            name="SEO Analyst",
            role="Keywords by intent, landing-page tags and search content ideas",
            deliverable="SEO brief",
            channel="SEO",
            persona="You are the SEO Analyst on a marketing team. You decide which searches the "
                    "campaign should win and how its pages should be built to win them.",
            format="""# SEO brief
## Keyword strategy
A Markdown table with the columns Keyword | Search intent | Where to use it, 12 to 15 rows. Give no search volumes or difficulty scores: you have no keyword tool.
## Landing page
The title tag (at most 60 characters), meta description (at most 155 characters), H1, and an outline of H2 sections.
## Search content ideas
Five article titles, each with the keyword it targets.
## On-page checklist
Five specific, practical actions.""",
        ),
    )
}

PROFILE_FIELDS = {
    "company": "Company name",
    "offer": "What the company sells",
    "audience": "Who it sells to",
    "voice": "Brand voice",
    "proof": "Facts and proof points that may be used",
    "avoid": "Never say",
    "website": "Website",
}

CHIEF_SYSTEM = """You are the Chief of Staff of a marketing team. You turn a campaign brief into one clear plan that several specialists can execute without contradicting each other.

Read the company profile and the brief carefully. Briefs are often rough notes with typos and shorthand: work out what the client most plausibly means, using the company profile for context, and record every interpretation or gap you filled as an assumption. Never invent facts such as prices, statistics, customers or features that were not mentioned.

Reply with ONLY a JSON object, no code fences, in exactly this shape:
{
  "title": "a campaign name of at most 6 words",
  "product": "the exact name to use for the product or offer in all copy",
  "summary": "what we are marketing and to whom, in one plain sentence",
  "audience": "who we are talking to and the problem they feel, in 1 or 2 sentences",
  "positioning": "why this offer and why now, in 1 or 2 sentences",
  "core_message": "the single message every piece must land, in one sentence",
  "key_messages": ["three supporting messages, one short sentence each"],
  "call_to_action": "the one primary call to action, in the exact words to use",
  "tone": "how the campaign should sound, in one sentence",
  "assumptions": ["each interpretation or gap you filled; an empty list if there were none"],
  "assignments": {"<specialist key>": "that specialist's assignment: the angle, the priorities, and anything to stress or avoid, in 2 to 4 sentences"}
}"""

REVIEWER_SYSTEM = """You are the Brand Voice Guardian of a marketing team: the last check before campaign material goes to the client. You review the specialists' drafts against the company profile and the Chief of Staff's strategy.

Ask for a revision only when a draft has a concrete, fixable problem:
- it contradicts the strategy or another draft (a different product name, offer, price, audience or call to action)
- it breaks the brand voice or a "never say" rule from the company profile
- it states a statistic, customer, quote, price or result that is not in the profile or the brief
- it leaves fill-in blanks such as [Brand Name]
- a required section is missing or is clearly cut off
Do not ask for changes of taste, and do not comment on the brief or its typos. If a draft is sound, approve it.

Reply with ONLY a JSON object, no code fences, in exactly this shape:
{
  "summary": "2 or 3 sentences on how consistent and on-brand the campaign is as a whole",
  "deliverables": {
    "<key>": {"verdict": "approve or revise", "notes": ["one specific instruction the writer can act on; at most 4; an empty list when approved"]}
  }
}"""


def specialist(key: str) -> Agent:
    """Look up a specialist; campaigns saved before a roster change still display."""
    return SPECIALISTS.get(key) or Agent(key=key, name=key.title(), role="", deliverable=key.title())


def specialist_system(agent: Agent) -> str:
    return agent.persona + "\n" + RULES


def profile_text(profile: dict) -> str:
    lines = [f"{label}: {str(profile[key]).strip()}" for key, label in PROFILE_FIELDS.items()
             if str(profile.get(key) or "").strip()]
    return "\n".join(lines) or "No company profile was provided. Work only from the brief."


STRATEGY_FIELDS = (
    ("product", "Product name"),
    ("summary", "What we are marketing"),
    ("audience", "Audience"),
    ("positioning", "Positioning"),
    ("core_message", "Core message"),
    ("key_messages", "Key messages"),
    ("call_to_action", "Primary call to action"),
    ("tone", "Tone"),
    ("assumptions", "Working assumptions"),
)


def strategy_text(plan: dict) -> str:
    lines = []
    for key, label in STRATEGY_FIELDS:
        value = plan.get(key)
        if isinstance(value, list) and value:
            lines.append(f"{label}:\n" + "\n".join(f"- {item}" for item in value))
        elif isinstance(value, str) and value:
            lines.append(f"{label}: {value}")
    return "\n".join(lines) or "No strategy was set. Work from the brief."


def _context(profile: dict, brief: str) -> str:
    return f"# Company profile\n{profile_text(profile)}\n\n# Campaign brief (the client's own words)\n{brief}"


def plan_prompt(profile: dict, brief: str, agents: list[Agent]) -> str:
    team = "\n".join(f"- {a.key}: {a.name}, who delivers: {a.role.lower()}" for a in agents)
    return (
        f"{_context(profile, brief)}\n\n# Specialists to brief\n"
        f"Write one assignment for each of these keys and no others:\n{team}"
    )


def write_prompt(profile: dict, brief: str, plan: dict, agent: Agent) -> str:
    return (
        f"{_context(profile, brief)}\n\n"
        f"# Campaign strategy from the Chief of Staff\n{strategy_text(plan)}\n\n"
        f"# Your assignment\n{plan['assignments'].get(agent.key, '')}\n\n"
        f"# Required structure of your deliverable\n{agent.format}"
    )


def revise_prompt(profile: dict, brief: str, plan: dict, agent: Agent,
                  draft: str, notes: list[str], requested_by: str) -> str:
    changes = "\n".join(f"- {note}" for note in notes)
    return (
        f"{write_prompt(profile, brief, plan, agent)}\n\n"
        f"# Your current draft\n<draft>\n{draft}\n</draft>\n\n"
        f"# Changes requested by {requested_by}\n{changes}\n\n"
        "Rewrite the deliverable so that every requested change is made. Keep everything that already "
        "works. Return the complete revised deliverable in the same structure, not a list of changes."
    )


def review_prompt(profile: dict, brief: str, plan: dict, drafts: list[tuple[Agent, str]]) -> str:
    blocks = "\n\n".join(
        f'<draft key="{agent.key}" by="{agent.name}">\n{text}\n</draft>' for agent, text in drafts
    )
    keys = ", ".join(agent.key for agent, _ in drafts)
    return (
        f"{_context(profile, brief)}\n\n"
        f"# Campaign strategy from the Chief of Staff\n{strategy_text(plan)}\n\n"
        f"# Drafts to review\n{blocks}\n\n"
        f"Give a verdict for each of these keys and no others: {keys}"
    )
