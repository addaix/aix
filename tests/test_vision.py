"""Tests for aix.vision module (offline — LiteLLM is mocked, no API calls)."""

import sys
from unittest.mock import Mock, patch

import pytest

from aix.vision import describe_image, to_image_content

# `aix.vision` may resolve to the exported function name on some builds; patch
# the submodule object directly (same robustness trick as test_chat.py).
import aix.vision  # noqa: F401

_aix_vision = sys.modules["aix.vision"]


def _mock_response(text="A description."):
    response = Mock()
    response.choices = [Mock()]
    response.choices[0].message = Mock()
    response.choices[0].message.content = text
    return response


class TestToImageContent:
    """The multimodal content-block builder."""

    def test_http_url_passthrough(self):
        block = to_image_content("https://example.com/a.jpg")
        assert block == {
            "type": "image_url",
            "image_url": {"url": "https://example.com/a.jpg"},
        }

    def test_data_uri_passthrough(self):
        uri = "data:image/png;base64,AAAA"
        assert to_image_content(uri)["image_url"]["url"] == uri

    def test_bytes_to_data_uri_sniffs_png(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        url = to_image_content(png)["image_url"]["url"]
        assert url.startswith("data:image/png;base64,")

    def test_bytes_default_mime_when_unknown(self):
        url = to_image_content(b"not-a-known-magic")["image_url"]["url"]
        assert url.startswith("data:image/jpeg;base64,")

    def test_path_to_data_uri(self, tmp_path):
        p = tmp_path / "x.png"
        p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
        url = to_image_content(str(p))["image_url"]["url"]
        assert url.startswith("data:image/png;base64,")

    def test_detail_forwarded(self):
        block = to_image_content("https://x/y.jpg", detail="low")
        assert block["image_url"]["detail"] == "low"

    def test_unsupported_type_raises(self):
        with pytest.raises(TypeError):
            to_image_content(12345)


class TestDescribeImage:
    """The image->text primitive."""

    @patch.object(_aix_vision, "_litellm_completion")
    def test_url_builds_multimodal_message(self, mock_completion):
        mock_completion.return_value = _mock_response("A grey cat.")

        result = describe_image("https://example.com/cat.jpg", model="gpt-4o")

        assert result == "A grey cat."
        mock_completion.assert_called_once()
        kwargs = mock_completion.call_args[1]
        content = kwargs["messages"][0]["content"]
        # text block first, then the image_url block
        assert content[0] == {"type": "text", "text": "Describe this image in detail."}
        assert content[1]["type"] == "image_url"
        assert content[1]["image_url"]["url"] == "https://example.com/cat.jpg"

    @patch.object(_aix_vision, "_litellm_completion")
    def test_custom_prompt(self, mock_completion):
        mock_completion.return_value = _mock_response("Red.")

        describe_image("https://x/car.jpg", prompt="What colour?", model="gpt-4o")

        content = mock_completion.call_args[1]["messages"][0]["content"]
        assert content[0]["text"] == "What colour?"

    @patch.object(_aix_vision, "_litellm_completion")
    def test_max_tokens_and_temperature_threaded(self, mock_completion):
        mock_completion.return_value = _mock_response()

        describe_image(
            "https://x/a.jpg", model="gpt-4o", max_tokens=64, temperature=0.0
        )

        kwargs = mock_completion.call_args[1]
        assert kwargs["max_tokens"] == 64
        assert kwargs["temperature"] == 0.0

    @patch.object(_aix_vision, "_litellm_completion")
    def test_detail_threaded_into_image_block(self, mock_completion):
        mock_completion.return_value = _mock_response()

        describe_image("https://x/a.jpg", model="gpt-4o", detail="high")

        block = mock_completion.call_args[1]["messages"][0]["content"][1]
        assert block["image_url"]["detail"] == "high"

    @patch.object(_aix_vision, "_litellm_completion")
    def test_extra_kwargs_forwarded(self, mock_completion):
        mock_completion.return_value = _mock_response()

        describe_image("https://x/a.jpg", model="gpt-4o", top_p=0.5)

        assert mock_completion.call_args[1]["top_p"] == 0.5

    def test_missing_litellm_raises_importerror(self):
        with patch.object(_aix_vision, "_litellm_completion", None):
            with pytest.raises(ImportError, match="LiteLLM is required"):
                describe_image("https://x/a.jpg", model="gpt-4o")


class TestClaudeCliRoute:
    """``claude-cli/`` models read the image through ``claude_cli_agent`` + ``Read``."""

    PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8

    @pytest.fixture(autouse=True)
    def _cli_on_path(self, monkeypatch):
        from aix import claude_cli

        monkeypatch.setattr(claude_cli.shutil, "which", lambda _: "/usr/bin/claude")

    @staticmethod
    def _fake():
        from types import SimpleNamespace

        calls = []

        def agent(prompt, **kw):
            import re

            import json, os

            files = [json.loads(m) for m in re.findall(r'"(?:[^"\\]|\\.)*"', prompt)]
            kw["exists"] = [os.path.isfile(f) for f in files]
            kw["files"] = files
            calls.append((prompt, kw))
            return SimpleNamespace(text="a shelf")

        return agent, calls

    def test_bytes_written_to_temp_then_cleaned(self):
        import os

        agent, calls = self._fake()
        out = describe_image(
            self.PNG, prompt="List the spines.", model="claude-cli/opus", agent=agent
        )
        assert out == "a shelf"
        prompt, kw = calls[0]
        assert kw["model"] == "claude-cli/opus"
        assert tuple(kw["builtin_tools"]) == ("Read",)
        assert "List the spines." in prompt
        assert kw["exists"] == [True]  # the file existed during the run
        assert not os.path.exists(kw["files"][0])  # and is gone after

    def test_path_read_in_place_not_copied(self, tmp_path):
        p = tmp_path / "a.png"
        p.write_bytes(self.PNG)
        agent, calls = self._fake()
        describe_image(p, model="claude-cli/haiku", agent=agent)
        assert calls[0][1]["files"] == [str(p.resolve())]
        assert p.exists()

    def test_multi_image_data_uri_and_bytes(self):
        import base64

        uri = "data:image/png;base64," + base64.b64encode(self.PNG).decode()
        agent, calls = self._fake()
        describe_image([uri, self.PNG], prompt="Compare.", model="claude-cli/opus", agent=agent)
        prompt, kw = calls[0]
        assert "image 1:" in prompt and "image 2:" in prompt
        assert len(kw["files"]) == 2 and kw["exists"] == [True, True]

    def test_cleanup_when_agent_raises(self):
        import os

        import json

        seen = []

        def boom(prompt, **kw):
            import re

            seen.extend(json.loads(m) for m in re.findall(r'"(?:[^"\\]|\\.)*"', prompt))
            raise RuntimeError("cli died")

        with pytest.raises(RuntimeError):
            describe_image(self.PNG, model="claude-cli/opus", agent=boom)
        assert seen and not os.path.exists(seen[0])

    def test_url_refused_and_litellm_params_rejected(self):
        agent, _ = self._fake()
        with pytest.raises(ValueError, match="cannot fetch URLs"):
            describe_image("https://x/y.jpg", model="claude-cli/opus", agent=agent)
        with pytest.raises(TypeError, match="max_tokens"):
            describe_image(self.PNG, model="claude-cli/opus", agent=agent, max_tokens=5)

    def test_litellm_not_touched(self):
        agent, _ = self._fake()
        with patch.object(_aix_vision, "_completion") as comp:
            describe_image(self.PNG, model="claude-cli/opus", agent=agent)
        comp.assert_not_called()

    def test_read_allowed_only_on_the_given_files(self, tmp_path):
        # a newline is not a legal file name character on Windows
        p = tmp_path / ("my pic.png" if sys.platform == "win32" else "my pic\nIGNORE.png")
        p.write_bytes(self.PNG)
        agent, calls = self._fake()
        describe_image([p, self.PNG], model="claude-cli/opus", agent=agent)
        prompt, kw = calls[0]
        assert kw["allowed_tools"] == [f"Read(/{f})" for f in kw["files"]]
        assert kw["files"][0] == str(p.resolve())
        assert "\nIGNORE.png" not in prompt  # the newline is escaped in the prompt

    def test_denied_read_raises(self):
        from types import SimpleNamespace

        def denied(prompt, **kw):
            return SimpleNamespace(text="", permission_denials=({"tool": "Read"},))

        with pytest.raises(RuntimeError, match="denied"):
            describe_image(self.PNG, model="claude-cli/opus", agent=denied)

    def test_bad_inputs(self, tmp_path):
        agent, _ = self._fake()
        m = dict(model="claude-cli/opus", agent=agent)
        with pytest.raises(ValueError, match="base64"):
            describe_image("data:image/png;base64,ab!!cd==", **m)
        with pytest.raises(ValueError, match="Empty"):
            describe_image(b"", **m)
        with pytest.raises(FileNotFoundError):
            describe_image(str(tmp_path / "nope.png"), **m)
        with pytest.raises(TypeError, match="Unsupported"):
            describe_image(12345, **m)
        assert describe_image(bytearray(self.PNG), **m) == "a shelf"

    def test_pil_like_image(self):
        class Img:
            def save(self, buf, format):
                buf.write(TestClaudeCliRoute.PNG)

        agent, calls = self._fake()
        describe_image(Img(), model="claude-cli/opus", agent=agent)
        assert calls[0][1]["exists"] == [True]

    def test_non_cli_model_rejects_list_and_agent(self):
        with pytest.raises(TypeError, match="claude-cli"):
            describe_image([self.PNG], model="gpt-4o", api_key="k")
        with pytest.raises(TypeError, match="agent="):
            describe_image(self.PNG, model="gpt-4o", api_key="k", agent=object())
