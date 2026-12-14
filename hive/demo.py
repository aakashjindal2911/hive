"""Demo mode: built-in sample content in place of AI calls.

Used by `python app.py --demo` to show the whole workflow without an API key or quota, and by
the tests. Every sample says it is a sample, so it cannot be mistaken for real output.
"""
from __future__ import annotations

import json
import re
import time

from .llm import Reply

MODEL = "demo"
NOTE = "> Demo mode: sample copy that shows how Hive works. It was not written by AI."

PIECES = {
    "content": f"""# Content plan

{NOTE}

## Content pillars
1. **Name the problem.** Show what the old way costs the audience each week.
2. **Show the product at work.** Short walkthroughs instead of feature lists.
3. **Make it easy to check.** Give readers something they can verify themselves.

## Four-week calendar
| Week | Piece | Format | Channel | Goal |
|---|---|---|---|---|
| 1 | Why the old way no longer works | Article | Blog | Awareness |
| 1 | Three signs you have outgrown it | Carousel | LinkedIn | Awareness |
| 2 | A walkthrough in five steps | Video | Website | Consideration |
| 2 | Questions buyers ask first | FAQ | Blog | Consideration |
| 3 | What a first week looks like | Email | Newsletter | Trial |
| 4 | Launch-day recap | Article | Blog | Conversion |

## Flagship article
### Why the old way no longer works
**Meta description:** A plain look at where teams lose time today, and what a better week looks like.

Every team has a task it tolerates. This article starts there, walks through what it costs, and ends on the campaign's call to action.
""",
    "social": f"""# Social media pack

{NOTE}

## LinkedIn
### Post 1
Most teams do not notice the hours they lose until someone counts them. We counted. See what we found, and what we built instead.

### Post 2
A good launch answers one question: what gets easier on Monday? Here is ours.

### Post 3
Five steps, start to finish. Watch the walkthrough and decide for yourself.

## X
1. The old way works until it doesn't. Here is the new one. #launch
2. Five steps. One walkthrough. Judge it yourself.
3. What gets easier on Monday? That is the whole pitch.
4. We built the thing we kept wishing existed.
5. Launch day. Come and see.

## Instagram
### Caption 1
What a better week looks like.
*Visual idea: a before-and-after calendar.*

### Caption 2
Five steps, start to finish.
*Visual idea: a five-frame carousel.*

### Caption 3
Launch day is here.
*Visual idea: the team behind the product.*

## Two-week schedule
| Day | Platform | Post |
|---|---|---|
| Mon, week 1 | LinkedIn | Post 1 |
| Wed, week 1 | X | Posts 1 and 2 |
| Fri, week 1 | Instagram | Caption 1 |
| Mon, week 2 | LinkedIn | Post 2 |
| Thu, week 2 | Instagram | Caption 2 |
""",
    "email": f"""# Email sequence

{NOTE}

## Email 1: Announcement
**Subject:** It is here
**Preview text:** The thing we kept wishing existed.
**Send:** Launch day, 9:00

Hi {{{{first_name}}}},

Today we are launching something we built because we needed it ourselves. It takes a job that used to eat an afternoon and finishes it while you get on with your day.

Take a look and tell us what you think.

## Email 2: How it works
**Subject:** Five steps, start to finish
**Preview text:** A short walkthrough.
**Send:** Day 3

Hi {{{{first_name}}}},

Here is the whole process in five steps, with nothing left out.

## Email 3: Questions buyers ask
**Subject:** The questions we hear most
**Preview text:** Straight answers.
**Send:** Day 6

Hi {{{{first_name}}}},

Before you decide, here are honest answers to what people ask us first.

## Email 4: Last call
**Subject:** Ready when you are
**Preview text:** One step to get started.
**Send:** Day 10

Hi {{{{first_name}}}},

If the timing is right, getting started takes one step.

## Subject line tests
- It is here
- We built the thing we kept wishing existed
- What gets easier on Monday

## Who gets what
- Existing customers get Email 1 and Email 4.
- New subscribers get the full sequence.
- Anyone who clicked the walkthrough skips Email 2.
""",
    "seo": f"""# SEO brief

{NOTE}

## Keyword strategy
| Keyword | Search intent | Where to use it |
|---|---|---|
| what is task automation | Informational | Flagship article |
| task automation for small teams | Commercial | Landing page H1 |
| best task automation tools | Commercial | Comparison article |
| how to choose a task automation tool | Informational | Buyer guide |
| task automation pricing | Transactional | Pricing page |

## Landing page
- **Title tag:** A better way to get it done
- **Meta description:** See how it works in five steps, and what gets easier from day one.
- **H1:** The work you tolerate, finished for you
- **H2 outline:** The problem, How it works, What you get, Questions, Get started

## Search content ideas
1. What it is and who needs it
2. Five signs you have outgrown the old way
3. A buyer's checklist
4. The first week, day by day
5. Common mistakes and how to avoid them

## On-page checklist
1. One H1 per page, containing the main keyword.
2. Descriptive link text between the article and the landing page.
3. Compress images and add alt text.
4. Keep title tags under 60 characters.
5. Add FAQ structured data to the questions page.
""",
}

REVIEW = {
    "summary": "Demo mode: this sample review approves three pieces and sends the social pack back "
               "once, so you can see how revisions work.",
    "deliverables": {
        "content": {"verdict": "approve", "notes": []},
        "social": {"verdict": "revise", "notes": [
            "End every LinkedIn post with the campaign's call to action.",
            "Use the product name instead of 'the thing' in X post 4.",
        ]},
        "email": {"verdict": "approve", "notes": []},
        "seo": {"verdict": "approve", "notes": []},
    },
}


FILLER = {"a", "an", "the", "of", "for", "to", "and", "that", "with", "in", "on", "our"}


def _plan(prompt: str) -> dict:
    match = re.search(r"# Campaign brief[^\n]*\n(.*?)\n\n# Specialists", prompt, re.S)
    brief = " ".join((match.group(1) if match else "").split())
    words = re.split(r"[,.;:!?]", brief)[0].split()[:6]
    while words and words[-1].lower() in FILLER:
        words.pop()
    return {
        "title": "Demo: " + " ".join(words),
        "product": "Sample Product",
        "summary": "Demo mode: this strategy is sample text, not an AI reading of your brief.",
        "audience": "Busy teams who tolerate a slow, manual way of working.",
        "positioning": "The job they put up with, finished for them.",
        "core_message": "What used to take an afternoon now finishes while you get on with your day.",
        "key_messages": ["It works in five clear steps.", "It is easy to check for yourself.",
                         "Getting started takes one step."],
        "call_to_action": "See how it works",
        "tone": "Plain, confident and specific.",
        "assumptions": ["Demo mode is on, so no AI model read this brief."],
        "assignments": {key: "Produce the sample piece for the demo." for key in PIECES},
    }


class DemoLLM:
    """Stands in for the AI client: same interface, canned replies, typed out at a readable pace."""

    def __init__(self, delay: float = 0.1):
        self.delay = delay

    def chat(self, system: str, user: str, *, label: str = "call", on_text=None, **_) -> Reply:
        key, _, action = label.partition(":")
        if key == "plan":
            time.sleep(self.delay * 12)
            return Reply(json.dumps(_plan(user)), MODEL)
        if key == "review":
            time.sleep(self.delay * 12)
            return Reply(json.dumps(REVIEW), MODEL)
        text = PIECES[key]
        if action == "revise":
            time.sleep(self.delay * 15)
            return Reply(text.replace(NOTE, NOTE + "\n>\n> This version was revised after feedback."), MODEL)
        for end in range(60, len(text), 60):
            time.sleep(self.delay)
            if on_text:
                on_text(text[:end])
        return Reply(text, MODEL)

    def status(self) -> dict:
        return {"key": "demo", "free_tier": None, "daily": None, "models": []}

    def forget_status(self) -> None:
        pass
