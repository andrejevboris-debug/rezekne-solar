from __future__ import annotations

import logging

import anthropic

from niche_radar.config import Secrets
from niche_radar.models import ExtractedItem

log = logging.getLogger(__name__)

# Raw text can include several comments; keep the LLM call cheap and focused.
MAX_INPUT_CHARS = 8000

SYSTEM_PROMPT = """\
You extract structured facts from a single Reddit post or GitHub issue in a \
technical/professional community (GIS, photogrammetry, BIM, point clouds). \
You ONLY extract what is explicitly stated or very strongly implied. You do \
NOT judge, score, rank, or editorialize. You do NOT invent a problem if the \
post is just an announcement, a resolved trivial question, a link dump, or \
off-topic chatter — mark those as not relevant.

Definitions:
- problem: the concrete technical difficulty or unmet need being described, \
in the author's own terms (paraphrased, not verbatim). Empty string if none.
- workaround: the current hacky/manual solution the author or a commenter is \
using to cope with the problem, if one is described (e.g. chained tools, \
manual steps, scripts). Empty string if no workaround is mentioned.
- desired_outcome: what the author explicitly says they wish existed or \
wanted to happen instead. Empty string if not stated.
- mentioned_software: names of specific software/libraries/tools/formats \
mentioned (e.g. "PDAL", "CloudCompare", "LAS", "IFC", "QGIS"). Empty list if none.

Set is_relevant to false (and leave the other fields empty) for posts that \
don't describe an actual problem/workaround/desired outcome — e.g. pure \
announcements, resolved one-line questions, memes, off-topic discussion.
"""

EXTRACTION_TOOL = {
    "name": "record_extraction",
    "description": "Record the structured extraction of one post/issue.",
    "input_schema": {
        "type": "object",
        "properties": {
            "is_relevant": {
                "type": "boolean",
                "description": "True if this post describes a concrete problem, workaround, or desired outcome.",
            },
            "problem": {"type": "string"},
            "workaround": {"type": "string"},
            "desired_outcome": {"type": "string"},
            "mentioned_software": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["is_relevant", "problem", "workaround", "desired_outcome", "mentioned_software"],
        "additionalProperties": False,
    },
    "strict": True,
}


class Extractor:
    def __init__(self, secrets: Secrets):
        if not secrets.anthropic_api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set in .env.")
        self.client = anthropic.Anthropic(api_key=secrets.anthropic_api_key)
        self.model = secrets.anthropic_model

    def extract(self, raw_post_id: str, raw_text: str) -> ExtractedItem:
        truncated = raw_text[:MAX_INPUT_CHARS]
        response = self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=[EXTRACTION_TOOL],
            tool_choice={"type": "tool", "name": "record_extraction"},
            messages=[{"role": "user", "content": truncated}],
        )

        tool_use = next((b for b in response.content if b.type == "tool_use"), None)
        if tool_use is None:
            log.warning("No tool_use block for %s (stop_reason=%s)", raw_post_id, response.stop_reason)
            return ExtractedItem(
                raw_post_id=raw_post_id,
                is_relevant=False,
                problem="",
                workaround="",
                desired_outcome="",
                mentioned_software=[],
            )

        data = tool_use.input
        return ExtractedItem(
            raw_post_id=raw_post_id,
            is_relevant=bool(data["is_relevant"]),
            problem=data["problem"],
            workaround=data["workaround"],
            desired_outcome=data["desired_outcome"],
            mentioned_software=data["mentioned_software"],
        )
