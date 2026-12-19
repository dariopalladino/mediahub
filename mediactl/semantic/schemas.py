"""
    Local-first media indexing and deduplication CLI.
    Copyright (C) 2026  Dario Palladino

    This program is free software: you can redistribute it and/or modify
    it under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
    GNU General Public License for more details.

    You should have received a copy of the GNU General Public License
    along with this program.  If not, see <http://www.gnu.org/licenses/>.

Pydantic schemas for structured AI output.

These validate the JSON payloads returned by an LLM provider (via litellm)
before anything is persisted. Missing information stays absent — every field
of :class:`KnowledgeAnalysis` defaults to None/empty, so a partial or empty
payload is legal and never fabricated. Schema-invalid output raises
``pydantic.ValidationError``, which the pipeline (Task 6) uses to mark the
asset failed rather than silently accepting bad data.

The relationship-type ``Literal`` is derived from the single source of truth
in :mod:`mediactl.semantic.models` (``RELATIONSHIP_TYPE_VALUES``); the members
are written out explicitly because ``Literal`` needs static members.
"""
from __future__ import annotations

import json
import re
from typing import Literal, get_args

from pydantic import BaseModel, Field

from mediactl.semantic.models import RELATIONSHIP_TYPE_VALUES

# The 8 relationship types, written out explicitly (Literal needs static
# members). Kept in sync with RELATIONSHIP_TYPE_VALUES by the assertion below.
RelationshipType = Literal[
    "related_to",
    "same_topic",
    "same_event",
    "same_entity",
    "references",
    "derived_from",
    "semantic_similarity",
    "part_of",
]

# Guard against drift between the Literal and the source-of-truth tuple.
assert set(get_args(RelationshipType)) == set(RELATIONSHIP_TYPE_VALUES), (
    "RelationshipType Literal drifted from RELATIONSHIP_TYPE_VALUES"
)


class EntityMention(BaseModel):
    """A single entity mentioned in the content."""

    name: str
    type: str | None = None


class KnowledgeAnalysis(BaseModel):
    """Structured analysis of a single asset's content.

    All fields are optional and default to None/empty: absence of information
    is legal and must never be fabricated.
    """

    title: str | None = None
    description: str | None = None
    summary: str | None = None
    topics: list[str] = Field(default_factory=list)
    entities: list[EntityMention] = Field(default_factory=list)
    # ISO date strings.
    dates: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)


class RelationshipProposal(BaseModel):
    """A proposed directed relationship to another knowledge record."""

    target_knowledge_id: str
    type: RelationshipType
    justification: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)


def extract_json_payload(raw: str) -> object:
    """Extract a JSON value from provider text, including fenced or chatty output."""
    text = raw.strip()
    if not text:
        raise json.JSONDecodeError("empty response", text, 0)

    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.IGNORECASE | re.DOTALL)
    candidates = [fenced.group(1).strip()] if fenced else [text]

    if fenced is None:
        for index, character in enumerate(text):
            if character in "[{":
                candidates.append(text[index:])

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            decoder = json.JSONDecoder()
            try:
                value, _ = decoder.raw_decode(candidate)
                return value
            except json.JSONDecodeError:
                continue

    raise json.JSONDecodeError("no valid JSON payload found", text, 0)


def parse_analysis(raw: dict) -> KnowledgeAnalysis:
    """Validate a raw provider payload into a :class:`KnowledgeAnalysis`.

    Raises ``pydantic.ValidationError`` on bad types.
    """
    return KnowledgeAnalysis.model_validate(raw)


def parse_relationship_proposals(raw: list[dict]) -> list[RelationshipProposal]:
    """Validate a raw provider payload into relationship proposals.

    Raises ``pydantic.ValidationError`` on bad types or out-of-range values.
    """
    return [RelationshipProposal.model_validate(item) for item in raw]
