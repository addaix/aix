"""Tests for unified credential resolution (aix.credentials) and its wiring.

Covers the resolution layers, provider inference, the actionable
``MissingCredentialError``, the ``requires_credentials`` preflight decorator,
the ``check_keys`` doctor, and end-to-end ``api_key=`` injection into the
LiteLLM call from ``chat``.
"""

import sys
from unittest.mock import Mock, patch

import pytest

from aix.credentials import (
    PROVIDER_ENV_VARS,
    MissingCredentialError,
    check_keys,
    check_requirements,
    infer_provider,
    provider_env_vars,
    requires_credentials,
    resolve_api_key,
)

_aix_chat = sys.modules["aix.chat"]


@pytest.fixture
def no_keys(monkeypatch):
    """Clear every known provider env var and make the config store look empty."""
    for provider in PROVIDER_ENV_VARS:
        for env_name in provider_env_vars(provider):
            monkeypatch.delenv(env_name, raising=False)
    # Don't let a real local config store (or a project .env) leak a key in.
    monkeypatch.setattr("aix.credentials._lookup_store", lambda name: None)
    monkeypatch.setattr("aix.credentials._dotenv_loaded", True)


class TestProviderInference:
    def test_infer_from_model(self):
        assert infer_provider("gpt-4o") == "openai"
        assert infer_provider("claude-sonnet-4-20250514") == "anthropic"

    def test_provider_name_passthrough(self):
        assert infer_provider("openrouter") == "openrouter"

    def test_none(self):
        assert infer_provider(None) is None

    def test_env_var_aliases(self):
        # gemini accepts both GEMINI_ and GOOGLE_ names.
        assert provider_env_vars("gemini") == ["GEMINI_API_KEY", "GOOGLE_API_KEY"]
        assert provider_env_vars("totally-unknown") == []


class TestResolveApiKey:
    def test_explicit_arg_wins(self, no_keys):
        assert resolve_api_key("gpt-4o", api_key="sk-explicit") == "sk-explicit"

    def test_env_var(self, no_keys, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-from-env")
        assert resolve_api_key("gpt-4o") == "sk-from-env"

    def test_store_fallback(self, no_keys, monkeypatch):
        monkeypatch.setattr(
            "aix.credentials._lookup_store",
            lambda name: "sk-from-store" if name == "OPENAI_API_KEY" else None,
        )
        assert resolve_api_key("gpt-4o") == "sk-from-store"

    def test_env_beats_store(self, no_keys, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-from-env")
        monkeypatch.setattr("aix.credentials._lookup_store", lambda name: "sk-store")
        assert resolve_api_key("gpt-4o") == "sk-from-env"

    def test_missing_returns_none(self, no_keys):
        assert resolve_api_key("gpt-4o") is None


class TestCheckRequirements:
    def test_passes_with_key(self, no_keys, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
        assert check_requirements("gpt-4o") is True

    def test_raises_when_missing(self, no_keys):
        with pytest.raises(MissingCredentialError) as exc:
            check_requirements("gpt-4o")
        msg = str(exc.value)
        # Names which key, how to set it, and where to get one.
        assert "OPENAI_API_KEY" in msg
        assert "export" in msg
        assert "platform.openai.com" in msg

    def test_error_never_leaks_value(self, no_keys):
        err = MissingCredentialError("gpt-4o")
        assert "sk-" not in str(err)


class TestRequiresCredentialsDecorator:
    def test_runs_when_key_present(self, no_keys, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-x")

        @requires_credentials(lambda: "gpt-4o")
        def f(*, model=None, api_key=None):
            return "ran"

        assert f() == "ran"

    def test_raises_when_missing(self, no_keys):
        @requires_credentials(lambda: "gpt-4o")
        def f(*, model=None, api_key=None):
            return "ran"

        with pytest.raises(MissingCredentialError):
            f()

    def test_explicit_api_key_satisfies_preflight(self, no_keys):
        @requires_credentials(lambda: "gpt-4o")
        def f(*, model=None, api_key=None):
            return "ran"

        assert f(api_key="sk-explicit") == "ran"


class TestCheckKeys:
    def test_reports_availability_without_values(self, no_keys, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
        report = check_keys(["openai", "anthropic"])
        assert report["openai"]["available"] is True
        assert report["openai"]["source"] == "env"
        assert report["anthropic"]["available"] is False
        # No key value anywhere in the report.
        assert "sk-secret" not in repr(report)


class TestChatKeyInjection:
    """End-to-end: chat injects the resolved api_key into the LiteLLM call."""

    @patch.object(_aix_chat, "_litellm_completion")
    def test_explicit_api_key_injected(self, mock_completion, no_keys):
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message = Mock()
        mock_response.choices[0].message.content = "ok"
        mock_completion.return_value = mock_response

        _aix_chat.chat("hi", model="gpt-4o", api_key="sk-explicit")

        call_kwargs = mock_completion.call_args[1]
        assert call_kwargs["api_key"] == "sk-explicit"

    @patch.object(_aix_chat, "_litellm_completion")
    def test_env_api_key_injected(self, mock_completion, no_keys, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-from-env")
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message = Mock()
        mock_response.choices[0].message.content = "ok"
        mock_completion.return_value = mock_response

        _aix_chat.chat("hi", model="gpt-4o")

        assert mock_completion.call_args[1]["api_key"] == "sk-from-env"

    @patch.object(_aix_chat, "_litellm_completion")
    def test_missing_key_raises_before_litellm(self, mock_completion, no_keys):
        with pytest.raises(MissingCredentialError):
            _aix_chat.chat("hi", model="gpt-4o")
        mock_completion.assert_not_called()


def test_preflight_resolves_aliases(no_keys, monkeypatch):
    """`chat(model="best")` must check the aliased model's provider, not "best"."""
    import aix
    from aix.credentials import MissingCredentialError, requires_credentials

    @requires_credentials(lambda: "gpt-4o-mini")
    def f(*, model=None, api_key=None):
        return model

    with aix.using(aliases={"seer": "anthropic/claude-x"}):
        with pytest.raises(MissingCredentialError):
            f(model="seer")  # no anthropic key: the alias's provider is checked
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        assert f(model="seer") == "seer"  # the wrapped call still sees the alias


class TestKeylessLocalModels:
    """Local providers (Ollama) need no API key (#80)."""

    @pytest.mark.parametrize("model", ["ollama/mistral:7b", "ollama_chat/llama3"])
    def test_check_requirements_demands_no_key(self, model, no_keys):
        assert check_requirements(model) is True

    def test_remote_models_still_demand_a_key(self, no_keys):
        with pytest.raises(MissingCredentialError):
            check_requirements("openrouter")

    @patch.object(_aix_chat, "_litellm_completion")
    def test_chat_runs_without_a_key(self, mock_completion, no_keys):
        resp = Mock()
        resp.choices = [Mock()]
        resp.choices[0].message = Mock()
        resp.choices[0].message.content = "hi"
        mock_completion.return_value = resp
        assert _aix_chat.chat("hi", model="ollama/mistral:7b") == "hi"
        assert "api_key" not in mock_completion.call_args[1]


class TestCheckRequirementsResolvesAliases:
    """The preflight checks the model actually called, not the alias (#104)."""

    def test_alias_to_a_keyed_model(self, no_keys, monkeypatch):
        import aix

        with aix.using(aliases={"seer": "gpt-4o"}):
            with pytest.raises(MissingCredentialError):
                check_requirements("seer")
            monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
            assert check_requirements("seer") is True

    def test_alias_to_a_keyless_model(self, no_keys):
        import aix

        with aix.using(aliases={"local": "ollama/mistral"}):
            assert check_requirements("local") is True

    def test_claude_cli_needs_the_cli_not_a_key(self, no_keys, monkeypatch):
        import aix.claude_cli

        monkeypatch.setattr(aix.claude_cli.shutil, "which", lambda name: "/bin/claude")
        assert check_requirements("claude-cli/haiku") is True
        monkeypatch.setattr(aix.claude_cli.shutil, "which", lambda name: None)
        with pytest.raises(RuntimeError, match="Claude Code CLI"):
            check_requirements("claude-cli/haiku")


class TestProvidersOutsideTheKeyTable:
    """A provider AIX has no key names for is LiteLLM's to check."""

    @pytest.mark.parametrize(
        "model",
        [
            "azure/my-deployment",
            "bedrock/anthropic.claude-3-haiku-20240307-v1:0",
            "deepgram/nova-2",
            "fireworks_ai/some-model",
        ],
    )
    def test_check_requirements_lets_the_model_through(self, model, no_keys):
        assert check_requirements(model) is True

    @patch.object(_aix_chat, "_litellm_completion")
    def test_chat_leaves_the_key_to_litellm(self, mock_completion, no_keys):
        resp = Mock()
        resp.choices = [Mock()]
        resp.choices[0].message = Mock()
        resp.choices[0].message.content = "hi"
        mock_completion.return_value = resp
        assert _aix_chat.chat("hi", model="azure/my-deployment") == "hi"
        assert "api_key" not in mock_completion.call_args[1]

    def test_an_unknown_model_still_raises(self, no_keys):
        with pytest.raises(MissingCredentialError, match="could not be determined"):
            check_requirements("no-such-model")


@pytest.mark.parametrize("name", ["COHERE_API_KEY", "CO_API_KEY"])
@pytest.mark.parametrize("model", ["cohere/command-r", "cohere_chat/command-r"])
def test_cohere_keys_are_found_for_embedding_and_chat_models(
    model, name, no_keys, monkeypatch
):
    monkeypatch.delenv("COHERE_API_KEY", raising=False)
    monkeypatch.delenv("CO_API_KEY", raising=False)
    with pytest.raises(MissingCredentialError, match="COHERE_API_KEY"):
        check_requirements(model)
    monkeypatch.setenv(name, "made-up-key")
    assert resolve_api_key(model) == "made-up-key"
    assert check_requirements(model) is True
