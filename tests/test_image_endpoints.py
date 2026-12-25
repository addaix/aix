"""Edits and variations reach LiteLLM's own functions, with a request these accept."""

from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest

import aix
from aix.image import create_variation, edit_image, generate_image, generate_images

PNG = b"\x89PNG\r\n\x1a\n"


def _answer(n=1):
    data = [SimpleNamespace(url=f"https://x/{i}.png", b64_json=None) for i in range(n)]
    return SimpleNamespace(data=data)


@pytest.fixture
def backend(monkeypatch):
    """LiteLLM's image functions with their real signatures, and nothing behind them."""
    litellm = pytest.importorskip("litellm")
    fakes = {}
    for name in ("image_generation", "image_edit", "image_variation"):
        fakes[name] = create_autospec(getattr(litellm, name), return_value=_answer())
        monkeypatch.setattr(f"aix.image._litellm_{name}", fakes[name])
    return SimpleNamespace(**fakes)


@pytest.fixture
def png(tmp_path):
    path = tmp_path / "in.png"
    path.write_bytes(PNG)
    return path


def test_an_edit_is_an_edit(backend, png):
    edited = edit_image(png, "add a hat", mask_path=png, size="1024x1024")
    sent = backend.image_edit.call_args.kwargs
    assert (sent["image"], sent["mask"], sent["prompt"]) == (PNG, PNG, "add a hat")
    assert (sent["n"], sent["size"]) == (1, "1024x1024")
    assert edited.url == "https://x/0.png" and edited.prompt == "add a hat"
    assert not backend.image_generation.called


def test_a_variation_is_a_variation(backend, png):
    assert create_variation(png).url == "https://x/0.png"
    sent = backend.image_variation.call_args.kwargs
    assert sent["image"] == ("in.png", PNG)  # the name gives the upload its type
    assert not backend.image_generation.called


@pytest.mark.parametrize("answers, asked", [([1, 1, 1], [3, 2, 1]), ([3], [3])])
def test_variations_are_asked_for_until_there_are_n(backend, png, answers, asked):
    backend.image_variation.side_effect = [_answer(n) for n in answers]
    assert len(create_variation(png, n=3)) == 3
    calls = backend.image_variation.call_args_list
    assert [call.kwargs["n"] for call in calls] == asked


@pytest.mark.parametrize("then", [_answer(0), ValueError("quota")])
def test_variations_already_made_are_returned(backend, png, then):
    backend.image_variation.side_effect = [_answer(1), then]
    with pytest.warns(UserWarning, match="1 of 3 variations"):
        assert len(create_variation(png, n=3)) == 1


def test_no_variation_at_all_is_an_error(backend, png):
    backend.image_variation.side_effect = [_answer(0)]
    with pytest.raises(RuntimeError, match="no image"):
        create_variation(png)


# ----- the quality setting --------------------------------------------------- #

CALLS = {
    "generate_image": (lambda png, **kw: generate_image("a cat", **kw), "generation"),
    "generate_images": (lambda png, **kw: generate_images("a cat", **kw), "generation"),
    "edit_image": (lambda png, **kw: edit_image(png, "a hat", **kw), "edit"),
}


@pytest.mark.parametrize("name", CALLS)
def test_the_configured_quality_is_sent(backend, png, name):
    call, endpoint = CALLS[name]
    fake = getattr(backend, f"image_{endpoint}")
    call(png)
    assert "quality" not in fake.call_args.kwargs  # nothing is set: nothing is sent
    with aix.using(image_quality="low"):
        call(png)
        assert fake.call_args.kwargs["quality"] == "low"
        call(png, quality="high")
        assert fake.call_args.kwargs["quality"] == "high"
        call(png, quality="auto")
        assert fake.call_args.kwargs["quality"] == "auto"
