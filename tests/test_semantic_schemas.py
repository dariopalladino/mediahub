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

Tests for the Pydantic schemas that validate structured AI output."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from mediactl.semantic.schemas import (
    EntityMention,
    KnowledgeAnalysis,
    parse_analysis,
    parse_relationship_proposals,
)


def test_full_analysis_parses():
    raw = {
        "title": "T",
        "description": "D",
        "summary": "S",
        "topics": ["a", "b"],
        "entities": [{"name": "E1", "type": "person"}, {"name": "E2"}],
        "dates": ["2026-12-06"],
        "locations": ["Rome"],
    }
    result = parse_analysis(raw)
    assert isinstance(result, KnowledgeAnalysis)
    assert result.title == "T"
    assert result.description == "D"
    assert result.summary == "S"
    assert result.topics == ["a", "b"]
    assert [e.name for e in result.entities] == ["E1", "E2"]
    assert isinstance(result.entities[0], EntityMention)
    assert result.entities[0].type == "person"
    assert result.entities[1].type is None
    assert result.dates == ["2026-12-06"]
    assert result.locations == ["Rome"]


def test_empty_analysis_is_valid():
    # Absence is legal: missing information stays absent, never fabricated.
    result = parse_analysis({})
    assert isinstance(result, KnowledgeAnalysis)
    assert result.title is None
    assert result.description is None
    assert result.summary is None
    assert result.topics == []
    assert result.entities == []
    assert result.dates == []
    assert result.locations == []


def test_bad_confidence_rejected():
    with pytest.raises(ValidationError):
        parse_relationship_proposals(
            [{"target_knowledge_id": "kn_1", "type": "related_to",
              "justification": "j", "confidence": 1.5}]
        )


def test_unknown_relationship_type_rejected():
    with pytest.raises(ValidationError):
        parse_relationship_proposals(
            [{"target_knowledge_id": "kn_1", "type": "friends_with",
              "justification": "j", "confidence": 0.9}]
        )


def test_empty_justification_rejected():
    with pytest.raises(ValidationError):
        parse_relationship_proposals(
            [{"target_knowledge_id": "kn_1", "type": "related_to",
              "justification": "", "confidence": 0.9}]
        )
