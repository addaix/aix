"""What a stored vector depends on is in its key, and a paid batch is kept."""

import sys

import pytest

import aix
from aix.embeddings import (
    DFLT_MAX_CHARS,
    batched_embeddings,
    cached_embeddings,
    text_cache_key,
)


class _Backend:
    """Answers each text with a vector of ``dimensions`` times its length."""

    def __init__(self, fail_at=None):
        self.batches, self.fail_at = [], fail_at

    def __call__(self, *, input, dimensions=4, **kwargs):
        self.batches.append(list(input))
        if len(self.batches) == self.fail_at:
            raise RuntimeError("the provider went away")
        data = [{"embedding": [float(len(text))] * dimensions} for text in input]
        return type("Response", (), {"data": data})()


@pytest.fixture
def use(monkeypatch):
    def use(backend):
        # by the module: ``aix.embeddings`` is the function of that name
        monkeypatch.setattr(sys.modules["aix.embeddings"], "_litellm_embedding", backend)
        return backend

    return use


def test_the_length_asked_for_is_the_length_returned(use):
    use(_Backend())
    cache = {}
    for dimensions in (None, 2, 3, 2, None):
        options = {} if dimensions is None else {"dimensions": dimensions}
        (vec,) = cached_embeddings(["hi"], cache=cache, **options)
        assert len(vec) == (dimensions or 4)
    assert len(cache) == 3


def test_a_shorter_cap_is_another_vector_only_for_the_texts_it_cuts(use):
    backend = use(_Backend())
    cache = {}
    cached_embeddings(["short", "x" * 50], cache=cache)
    vecs = cached_embeddings(["short", "x" * 50], cache=cache, max_chars=10)
    assert [vec[0] for vec in vecs] == [5.0, 10.0]
    assert backend.batches[1:] == [["x" * 10]]


def test_the_keys_of_existing_stores_do_not_change():
    text, model = "hello", "text-embedding-3-small"
    key = "348c15e7aeae5262"
    assert text_cache_key(text, model) == key
    for options in (
        {"dimensions": None},
        {"timeout": 5, "api_key": "k", "aws_region_name": "x", "max_retries": 0},
        {"max_chars": 9},
    ):
        assert text_cache_key(text, model, options=options) == key


@pytest.mark.parametrize("cap", [None, 0, DFLT_MAX_CHARS + 1])
def test_a_long_text_sent_whole_has_its_own_key(cap):
    text = "x" * (DFLT_MAX_CHARS + 1)
    keys = {text_cache_key(text), text_cache_key(text, options={"max_chars": cap})}
    assert len(keys) == 2
    whole = text_cache_key(text, options={"max_chars": None})
    assert text_cache_key(text, options={"max_chars": cap}) == whole


@pytest.mark.parametrize(
    "option",
    ["input_type", "task_type", "task", "output_dtype", "api_base", "base_url", "new_one"],
)
def test_the_use_a_vector_is_made_for_counts(option):
    a, b = (text_cache_key("hi", options={option: v}) for v in ("query", "document"))
    assert len({a, b, text_cache_key("hi")}) == 3


@pytest.mark.parametrize("option", ["tenant_id", "client_id", "client_secret"])
def test_how_the_caller_signs_in_does_not_count(option):
    assert text_cache_key("hi", options={option: "x"}) == text_cache_key("hi")


def test_the_server_of_a_client_counts_and_the_client_does_not():
    import httpx
    from openai import AzureOpenAI, OpenAI

    def key(client):
        return text_cache_key("hi", options={"client": client})

    a, b = (OpenAI(api_key="k", base_url=f"http://{name}.test/v1") for name in "ab")
    assert len({key(a), key(b), text_cache_key("hi")}) == 3
    assert key(a) == key(OpenAI(api_key="other", base_url="http://a.test/v1/"))
    azure = AzureOpenAI(api_key="k", api_version="1", azure_endpoint="http://c.test")
    assert key(azure) not in {key(a), text_cache_key("hi")}
    default = OpenAI(api_key="k", base_url="https://api.openai.com/v1")
    without = text_cache_key("hi")
    assert key(default) == key(object()) == key(httpx.Client()) == without


def test_the_order_of_nested_options_does_not_count():
    a, b = ({"extra_body": {k: 1 for k in order}} for order in ("xy", "yx"))
    assert text_cache_key("hi", options=a) == text_cache_key("hi", options=b)


def test_an_option_that_json_cannot_write_still_has_a_key():
    a, b = ({"extra_body": {1: value, "x": 2}} for value in (1, 2))
    assert text_cache_key("hi", options=a) != text_cache_key("hi", options=b)


def test_an_answer_with_a_vector_missing_is_not_stored(use):
    def backend(*, input, **kwargs):
        return type("Response", (), {"data": [{"embedding": [1.0]}]})()

    use(backend)
    cache = {}
    with pytest.raises(ValueError, match="1 vectors for 2 texts"):
        cached_embeddings(["a", "bb"], cache=cache)
    assert cache == {}


def test_the_batches_before_a_failure_are_kept(use):
    use(_Backend(fail_at=3))
    cache, texts = {}, ["a", "bb", "ccc", "dddd", "eeeee"]
    with pytest.raises(RuntimeError):
        cached_embeddings(texts, cache=cache, batch_size=2)
    assert set(cache) == {text_cache_key(t) for t in texts[:4]}
    backend = use(_Backend())
    vecs = cached_embeddings(texts, cache=cache, batch_size=2)
    assert backend.batches == [["eeeee"]]
    assert [vec[0] for vec in vecs] == [1.0, 2.0, 3.0, 4.0, 5.0]


@pytest.mark.parametrize("call", ["batched", "cached"])
def test_the_configured_batch_size_is_used(use, call):
    backend = use(_Backend())

    def run(**kwargs):
        backend.batches.clear()
        if call == "batched":
            list(batched_embeddings("abcde", **kwargs))
        else:
            cached_embeddings("abcde", cache={}, **kwargs)
        return [len(batch) for batch in backend.batches]

    assert run() == [5]
    with aix.using(embedding_batch_size=2):
        assert run() == [2, 2, 1]
        assert run(batch_size=3) == [3, 2]
    with pytest.raises(ValueError, match="size must be"):
        run(batch_size=0)
