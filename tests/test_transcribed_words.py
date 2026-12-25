"""Word timestamps that were asked for are in the result."""

import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import create_autospec

import pytest

from aix.audio import TranscriptionResult, transcribe_with_timestamps

WORDS = [
    {"word": "hello", "start": 0.0, "end": 0.5},
    {"word": "there", "start": 0.5, "end": 1.2},
]
SEGMENTS = [{"id": 0, "start": 0.0, "end": 1.2, "text": "hello there"}]


@pytest.fixture
def answer(monkeypatch):
    """LiteLLM's ``transcription`` (its signature and its reply type), offline."""
    litellm = pytest.importorskip("litellm")
    from litellm.types.utils import TranscriptionResponse

    def answer(**fields):
        reply = TranscriptionResponse(text="hello there")
        for name, value in fields.items():
            setattr(reply, name, value)
        fake = create_autospec(litellm.transcription, return_value=reply)
        monkeypatch.setattr("aix.audio._litellm_transcription", fake)
        return fake

    return answer


def test_words_are_returned(answer):
    fake = answer(words=WORDS)
    result = transcribe_with_timestamps(b"audio", granularity="word")
    assert fake.call_args.kwargs["timestamp_granularities"] == ["word"]
    assert (result.words, result.segments) == (WORDS, [])


@pytest.mark.parametrize("fields", [{}, {"words": None}])
def test_a_reply_without_words_gives_an_empty_list(answer, fields):
    answer(segments=SEGMENTS, **fields)
    result = transcribe_with_timestamps(b"audio")
    assert (result.words, result.segments) == ([], SEGMENTS)


def test_an_engine_s_words_are_returned_in_the_same_form(monkeypatch):
    words = [
        SimpleNamespace(
            text=w["word"], start=w["start"], end=w["end"], speaker="A", confidence=0.9
        )
        for w in WORDS
    ]

    def transcribe(audio, *, word_timestamps=False, **kwargs):
        return SimpleNamespace(
            text="hello there",
            language="en",
            duration=1.2,
            segments=[],
            words=words if word_timestamps else [],
        )

    scribed = ModuleType("scribed")
    scribed.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "scribed", scribed)
    result = transcribe_with_timestamps("a.wav", granularity="word", engine="openai")
    assert result.words == [{**w, "speaker": "A", "confidence": 0.9} for w in WORDS]
    assert transcribe_with_timestamps("a.wav", engine="openai").words == []


def test_a_result_made_by_position_is_unchanged():
    result = TranscriptionResult("hi", "en", 1.0, SEGMENTS, "a-model")
    assert (result.model, result.words) == ("a-model", [])
