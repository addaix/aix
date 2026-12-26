"""Audio operations interface for AIX.

Provides text-to-speech (TTS) and speech-to-text (transcription) capabilities.

Examples:
    Text to speech:
    >>> from aix.audio import text_to_speech
    >>> audio = text_to_speech("Hello, world!")  # doctest: +SKIP
    >>> audio.save("hello.mp3")  # doctest: +SKIP

    Transcription:
    >>> from aix.audio import transcribe
    >>> text = transcribe("speech.mp3")  # doctest: +SKIP
    >>> print(text)  # doctest: +SKIP
    'Hello, this is a test recording.'
"""

from collections.abc import Iterable
from typing import BinaryIO, Optional, Union
from pathlib import Path
import inspect
import mimetypes
import os

from aix.calllog import logged as _logged
from aix._litellm import UNRESOLVED as _UNRESOLVED, litellm_attr as _litellm_attr

# LiteLLM is deferred: importing it fetches litellm's model-cost map over
# HTTPS, so `import aix` must not do it. See aix/_litellm.py for the rationale.
_litellm_transcription = _UNRESOLVED
_litellm_speech = _UNRESOLVED


def _transcription():
    """Resolve litellm's ``transcription``, importing litellm on first use.

    Returns ``None`` when litellm is unavailable, which call sites turn into an
    :class:`ImportError` carrying an install hint.
    """
    global _litellm_transcription
    if _litellm_transcription is _UNRESOLVED:
        _litellm_transcription = _litellm_attr("transcription")
    return _litellm_transcription


def _speech():
    """Resolve litellm's ``speech``, importing litellm on first use.

    Returns ``None`` when litellm is unavailable, which call sites turn into an
    :class:`ImportError` carrying an install hint.
    """
    global _litellm_speech
    if _litellm_speech is _UNRESOLVED:
        _litellm_speech = _litellm_attr("speech")
    return _litellm_speech


# Shipped-default constants, kept for backward compatibility. The *active*
# defaults are resolved from ``aix.config`` at call time (see aix/config.py).
from aix.credentials import (
    infer_provider as _infer_provider,
    resolve_api_key as _resolve_api_key,
    requires_credentials as _requires_credentials,
)
from aix.config import (
    get_config as _get_config,
    resolve_model as _resolve_model,
    AudioConfig as _AudioConfig,
)

DFLT_TTS_MODEL = _AudioConfig().tts_model
DFLT_TTS_VOICE = _AudioConfig().tts_voice  # alloy, echo, fable, onyx, nova, shimmer
DFLT_TTS_SPEED = _AudioConfig().tts_speed
DFLT_TRANSCRIPTION_MODEL = _AudioConfig().transcription_model


class GeneratedAudio:
    """Wrapper for generated audio.

    Provides convenient access to audio data and saving.

    Examples:
        >>> audio = GeneratedAudio(data=b'...', model="tts-1")  # doctest: +SKIP
        >>> audio.save("output.mp3")  # doctest: +SKIP
        >>> data = audio.as_bytes()  # doctest: +SKIP
    """

    def __init__(
        self,
        data: bytes,
        model: str = None,
        text: str = None,
        voice: str = None,
        format: str = "mp3",
    ) -> None:
        """Initialize generated audio.

        Args:
            data: Audio data as bytes
            model: Model used for generation
            text: Original text
            voice: Voice used
            format: Audio format (mp3, opus, aac, flac)
        """
        self.data = data
        self.model = model
        self.text = text
        self.voice = voice
        self.format = format

    def as_bytes(self) -> bytes:
        """Get audio as bytes.

        Returns:
            Audio data as bytes
        """
        return self.data

    def save(self, path: Union[str, Path]) -> None:
        """Save audio to file.

        Args:
            path: Output file path

        Examples:
            >>> audio.save("output.mp3")  # doctest: +SKIP
            >>> audio.save("speech.wav")  # doctest: +SKIP
        """
        path = Path(path)
        with open(path, "wb") as f:
            f.write(self.data)

    def play(self) -> None:
        """Play the audio.

        Requires a system audio player or library like pygame/pyaudio.

        Examples:
            >>> audio.play()  # doctest: +SKIP
        """
        # Try to play using system tools
        import subprocess
        import tempfile

        # Save to temporary file
        with tempfile.NamedTemporaryFile(suffix=f".{self.format}", delete=False) as f:
            temp_path = f.name
            f.write(self.data)

        try:
            # Try different players based on platform
            import sys

            if sys.platform == "darwin":  # macOS
                subprocess.run(["afplay", temp_path])
            elif sys.platform == "linux":
                subprocess.run(["aplay", temp_path])
            elif sys.platform == "win32":  # Windows
                import os

                os.startfile(temp_path)
        finally:
            # Clean up temp file
            import os

            try:
                os.unlink(temp_path)
            except:
                pass

    def __repr__(self) -> str:
        """String representation."""
        size_kb = len(self.data) / 1024
        return f"GeneratedAudio(format={self.format}, size={size_kb:.1f}KB, voice={self.voice})"


class TranscriptionResult:
    """Result of audio transcription.

    Contains the transcribed text and optional metadata like segments and timestamps.

    Examples:
        >>> result = TranscriptionResult(text="Hello world")  # doctest: +SKIP
        >>> print(result.text)  # doctest: +SKIP
        'Hello world'
    """

    def __init__(
        self,
        text: str,
        language: str = None,
        duration: float = None,
        segments: list = None,
        model: str = None,
        words: list = None,
    ) -> None:
        """Initialize transcription result.

        Args:
            text: Transcribed text
            language: Detected language
            duration: Audio duration in seconds
            segments: List of transcript segments with timestamps
            model: Model used for transcription
            words: List of words with timestamps (``word``, ``start``, ``end``, in
                seconds), when they were asked for and the model gives them. The
                times of a word are missing or ``None`` when the model gives none
        """
        self.text = text
        self.language = language
        self.duration = duration
        self.segments = segments or []
        self.words = words or []
        self.model = model

    def __str__(self) -> str:
        """Get text representation."""
        return self.text

    def __repr__(self) -> str:
        """String representation."""
        return (
            f"TranscriptionResult(text='{self.text[:50]}...', language={self.language})"
        )


@_logged("text_to_speech", default_model=lambda: _get_config().audio.tts_model)
@_requires_credentials(lambda: _get_config().audio.tts_model)
def text_to_speech(
    text: str,
    *,
    model: str = None,
    voice: str = None,
    speed: float = None,
    response_format: str = "mp3",
    api_key: str = None,
    **kwargs,
) -> GeneratedAudio:
    """Convert text to speech audio.

    Args:
        text: Text to convert to speech
        model: TTS model to use (e.g., 'tts-1', 'tts-1-hd')
        voice: Voice to use ('alloy', 'echo', 'fable', 'onyx', 'nova', 'shimmer')
        speed: Playback speed (0.25 to 4.0)
        response_format: Audio format ('mp3', 'opus', 'aac', 'flac')
        **kwargs: Additional provider-specific parameters

    Returns:
        GeneratedAudio object

    Raises:
        ImportError: If LiteLLM is not installed

    Examples:
        >>> from aix.audio import text_to_speech
        >>> audio = text_to_speech("Hello, how are you?")  # doctest: +SKIP
        >>> audio.save("greeting.mp3")  # doctest: +SKIP

        >>> # Different voice and speed
        >>> audio = text_to_speech(
        ...     "This is a test.",
        ...     voice="nova",
        ...     speed=1.2
        ... )  # doctest: +SKIP

        >>> # High quality
        >>> audio = text_to_speech(
        ...     "Important announcement",
        ...     model="tts-1-hd",
        ...     voice="onyx"
        ... )  # doctest: +SKIP
    """
    speech = _speech()
    if speech is None:
        raise ImportError(
            "LiteLLM is required for text-to-speech. "
            "Install it with: pip install litellm"
        )

    # Apply defaults from the active config (explicit args still win)
    _audio_cfg = _get_config().audio
    model = _resolve_model(model or _audio_cfg.tts_model)
    voice = voice or _audio_cfg.tts_voice
    speed = speed if speed is not None else _audio_cfg.tts_speed

    # Build parameters
    params = {
        "model": model,
        "input": text,
        "voice": voice,
        "response_format": response_format,
        "speed": speed,
    }

    # Resolve and inject the API key (explicit arg > env/.env > config store).
    resolved_key = _resolve_api_key(model, api_key=api_key)
    if resolved_key is not None:
        params["api_key"] = resolved_key

    # Add additional kwargs
    params.update(kwargs)

    # Call LiteLLM
    response = speech(**params)

    # Response is audio data (bytes)
    if isinstance(response, bytes):
        audio_data = response
    else:
        # Some responses might be objects with content
        audio_data = getattr(response, "content", response)

    return GeneratedAudio(
        data=audio_data, model=model, text=text, voice=voice, format=response_format
    )


@_logged(
    "transcribe",
    default_model=lambda: _get_config().audio.transcription_model,
    # a scribed engine bypasses litellm: record the model as given, else the engine
    model_of=lambda a: (a.get("model") or a["engine"]) if a.get("engine") else None,
)
def transcribe(
    audio: Union[str, Path, BinaryIO, bytes],
    *,
    engine: str = None,
    model: str = None,
    language: str = None,
    prompt: str = None,
    response_format: str = "text",
    temperature: float = None,
    timestamp_granularities: list[str] = None,
    api_key: str = None,
    **kwargs,
) -> Union[str, TranscriptionResult]:
    """Transcribe audio to text.

    By default this routes through LiteLLM (OpenAI-style transcription). Pass
    ``engine=`` to instead delegate to a ``scribed`` backend — one façade over
    many ASR engines (local Whisper / faster-whisper / vosk, or cloud Deepgram /
    AssemblyAI / Groq / ElevenLabs / Google …) with speaker diarization and
    SRT/VTT output. The return type is unchanged either way, so existing callers
    are unaffected.

    Args:
        audio: Audio file path, file object, or bytes.
        engine: Optional ``scribed`` backend id (e.g. ``"faster-whisper"``,
            ``"deepgram"``). When given, transcription is delegated to scribed
            (which resolves that engine's own credentials); the LiteLLM path is
            bypassed. Requires ``pip install 'aix[scribed]'``. See
            ``scribed.list_backends()``.
        model: Transcription model (e.g. ``'whisper-1'``); for a scribed engine,
            the engine-specific model (e.g. a Whisper size).
        language: Source language (ISO-639-1 code, e.g. ``'en'``, ``'es'``).
        prompt: Optional text to guide the model's style (LiteLLM path).
        response_format: ``'text'`` (default) → ``str``; ``'srt'``/``'vtt'`` →
            subtitle ``str`` (scribed path); else → :class:`TranscriptionResult`.
        temperature: Sampling temperature (LiteLLM path).
        timestamp_granularities: Timestamp types ('word', 'segment'). An ``engine``
            always gives segments, and is asked for words when 'word' is there.
        **kwargs: Additional parameters (forwarded to LiteLLM, or to the scribed
            backend — e.g. ``diarize=True``).

    Returns:
        ``str`` for ``response_format`` in {text, srt, vtt}, else a
        :class:`TranscriptionResult`.

    Examples:
        >>> from aix.audio import transcribe
        >>> text = transcribe("recording.mp3")  # doctest: +SKIP
        >>> # delegate to a scribed engine (local, free, diarized SRT):
        >>> srt = transcribe(
        ...     "meeting.wav", engine="faster-whisper", response_format="srt"
        ... )  # doctest: +SKIP
        >>> dg = transcribe(
        ...     "call.mp3", engine="deepgram", diarize=True,
        ...     response_format="verbose_json",
        ... )  # doctest: +SKIP
    """
    if engine is not None:
        if "word" in (timestamp_granularities or ()):
            kwargs.setdefault("word_timestamps", True)  # scribed's name for it
        return _transcribe_via_scribed(
            audio,
            engine=engine,
            model=model,
            language=language,
            response_format=response_format,
            **kwargs,
        )
    return _transcribe_litellm(
        audio,
        model=model,
        language=language,
        prompt=prompt,
        response_format=response_format,
        temperature=temperature,
        timestamp_granularities=timestamp_granularities,
        api_key=api_key,
        **kwargs,
    )


def _transcribe_via_scribed(
    audio,
    *,
    engine: str,
    model: str = None,
    language: str = None,
    response_format: str = "text",
    **kwargs,
) -> Union[str, TranscriptionResult]:
    """Delegate transcription to a ``scribed`` backend (the ``engine=`` path).

    Non-breaking bridge: returns the SAME types as :func:`transcribe` — a ``str``
    for ``response_format`` in {text, srt, vtt}, else a :class:`TranscriptionResult`
    built from scribed's ``Transcript`` (so aix's contract is preserved). scribed
    resolves the chosen engine's own credentials, so the LiteLLM credential
    preflight is intentionally bypassed here.
    """
    try:
        import scribed
    except ImportError as e:  # pragma: no cover - exercised only without the extra
        raise ImportError(
            "Transcription via engine=... requires the 'scribed' package. "
            "Install it with: pip install 'aix[scribed]'  (or: pip install scribed)"
        ) from e

    sc_kwargs = dict(kwargs)
    if language:
        sc_kwargs["language"] = language
    if model:
        sc_kwargs["model"] = model
    transcript = scribed.transcribe(audio, backend=engine, **sc_kwargs)

    if response_format == "text":
        return transcript.text
    if response_format == "srt":
        return transcript.srt
    if response_format == "vtt":
        return transcript.vtt
    segments = [
        {
            "start": s.start,
            "end": s.end,
            "text": s.text,
            "speaker": s.speaker,
            "confidence": s.confidence,
        }
        for s in transcript.segments
    ]
    words = [
        {
            "word": w.text,
            "start": w.start,
            "end": w.end,
            "speaker": w.speaker,
            "confidence": w.confidence,
        }
        for w in getattr(transcript, "words", ())
    ]
    return TranscriptionResult(
        text=transcript.text,
        language=transcript.language,
        duration=transcript.duration,
        segments=segments,
        model=f"scribed:{engine}",
        words=words,
    )


@_requires_credentials(lambda: _get_config().audio.transcription_model)
def _transcribe_litellm(
    audio: Union[str, Path, BinaryIO, bytes],
    *,
    model: str = None,
    language: str = None,
    prompt: str = None,
    response_format: str = "text",
    temperature: float = None,
    timestamp_granularities: list[str] = None,
    api_key: str = None,
    **kwargs,
) -> Union[str, TranscriptionResult]:
    """Transcribe audio to text.

    Args:
        audio: Audio file path, file object, or bytes
        model: Transcription model (e.g., 'whisper-1')
        language: Source language (ISO-639-1 code, e.g., 'en', 'es')
        prompt: Optional text to guide the model's style
        response_format: Format of response ('text', 'json', 'verbose_json', 'srt', 'vtt')
        temperature: Sampling temperature (0 to 1)
        timestamp_granularities: List of timestamp types ('word', 'segment')
        **kwargs: Additional provider-specific parameters

    Returns:
        If response_format='text': String with transcription
        Otherwise: TranscriptionResult object with metadata

    Raises:
        ImportError: If LiteLLM is not installed

    Examples:
        >>> from aix.audio import transcribe
        >>> text = transcribe("recording.mp3")  # doctest: +SKIP
        >>> print(text)  # doctest: +SKIP
        'This is the transcribed text.'

        >>> # With language hint
        >>> text = transcribe("spanish.mp3", language="es")  # doctest: +SKIP

        >>> # Get detailed results
        >>> result = transcribe(
        ...     "meeting.mp3",
        ...     response_format="verbose_json"
        ... )  # doctest: +SKIP
        >>> print(result.text)  # doctest: +SKIP
        >>> print(result.language)  # doctest: +SKIP
        >>> for segment in result.segments:  # doctest: +SKIP
        ...     print(f"{segment['start']}: {segment['text']}")
    """
    transcription = _transcription()
    if transcription is None:
        raise ImportError(
            "LiteLLM is required for transcription. "
            "Install it with: pip install litellm"
        )

    # Handle different audio input types
    if isinstance(audio, (str, Path)):
        # File path
        audio_path = Path(audio)
        with open(audio_path, "rb") as f:
            audio_data = f.read()
        filename = audio_path.name
    elif isinstance(audio, bytes):
        # Raw bytes
        audio_data = audio
        filename = "audio.mp3"  # Default filename
    else:
        # File-like object
        audio_data = audio.read()
        filename = getattr(audio, "name", "audio.mp3")

    # Apply defaults
    model = _resolve_model(model or _get_config().audio.transcription_model)

    # Build parameters
    params = {
        "model": model,
        "file": (filename, audio_data),
        "response_format": response_format,
    }

    if language:
        params["language"] = language
    if prompt:
        params["prompt"] = prompt
    if temperature is not None:
        params["temperature"] = temperature
    if timestamp_granularities:
        params["timestamp_granularities"] = timestamp_granularities

    # Resolve and inject the API key (explicit arg > env/.env > config store).
    resolved_key = _resolve_api_key(model, api_key=api_key)
    if resolved_key is not None:
        params["api_key"] = resolved_key

    # Add additional kwargs
    params.update(kwargs)

    # Call LiteLLM
    response = transcription(**params)

    # Parse response based on format
    if response_format == "text":
        # Simple text response
        if isinstance(response, str):
            return response
        else:
            return getattr(response, "text", str(response))
    else:
        # Structured response
        if isinstance(response, str):
            # Fallback if we got text anyway
            return TranscriptionResult(text=response, model=model)

        # Extract metadata
        text = getattr(response, "text", "")
        language = getattr(response, "language", None)
        duration = getattr(response, "duration", None)
        segments = getattr(response, "segments", None)

        return TranscriptionResult(
            text=text,
            language=language,
            duration=duration,
            segments=segments,
            model=model,
            words=getattr(response, "words", None),
        )


def transcribe_with_timestamps(
    audio: Union[str, Path, BinaryIO, bytes],
    *,
    granularity: str = "segment",
    model: str = None,
    **kwargs,
) -> TranscriptionResult:
    """Transcribe audio with detailed timestamps.

    Args:
        audio: Audio file path, file object, or bytes
        granularity: Timestamp granularity ('word' or 'segment')
        model: Transcription model
        **kwargs: Additional parameters for transcribe()

    Returns:
        TranscriptionResult with detailed ``segments``, or with ``words`` when
        ``granularity="word"``

    Examples:
        >>> from aix.audio import transcribe_with_timestamps
        >>> result = transcribe_with_timestamps("lecture.mp3")  # doctest: +SKIP
        >>> for segment in result.segments:  # doctest: +SKIP
        ...     start = segment['start']
        ...     end = segment['end']
        ...     text = segment['text']
        ...     print(f"[{start:.2f}-{end:.2f}] {text}")
        >>> result = transcribe_with_timestamps(
        ...     "lecture.mp3", granularity="word"
        ... )  # doctest: +SKIP
        >>> for word in result.words:  # doctest: +SKIP
        ...     print(f"[{word['start']:.2f}-{word['end']:.2f}] {word['word']}")
    """
    return transcribe(
        audio,
        model=model,
        response_format="verbose_json",
        timestamp_granularities=[granularity],
        **kwargs,
    )


#: Arguments that set up the client, by their LiteLLM name and the ``openai`` client's own.
#: Of two names for one option, the later wins.
_CLIENT_OPTIONS = {
    "api_key": "api_key",
    "base_url": "base_url",
    "api_base": "base_url",
    "organization": "organization",
    "project": "project",
    "max_retries": "max_retries",
    "num_retries": "max_retries",
}


def _litellm_secret(name: str) -> Optional[str]:
    """A setting as LiteLLM reads it: from its secret manager, or the environment."""
    try:
        from litellm.secret_managers.main import get_secret_str
    except ImportError:
        return os.environ.get(name)
    return get_secret_str(name)


def _openai_server() -> str:
    """The server LiteLLM sends an OpenAI request to when the call names none, so that a
    translation goes where a transcription does.

    Raises ``ValueError`` when that is a LiteLLM proxy: it speaks for many providers, and
    the key to give it is another one, so the call has to name both.
    """
    import litellm

    # an older LiteLLM lacks the class, or this method of it
    proxy = getattr(litellm, "LiteLLMProxyChatConfig", None)
    uses_proxy = getattr(proxy, "should_use_litellm_proxy_by_default", None)
    if uses_proxy is not None and uses_proxy():
        raise ValueError(
            "translate_audio does not use the LiteLLM proxy by itself. Pass its address "
            "and key as api_base= and api_key=."
        )
    return (
        getattr(litellm, "api_base", None)
        or _litellm_secret("OPENAI_BASE_URL")
        or _litellm_secret("OPENAI_API_BASE")
        or "https://api.openai.com/v1"
    )


def _openai_translation(*, model: str, client=None, **params):
    """Send a request to OpenAI's translation endpoint (``/audio/translations``).

    Only for OpenAI models, and servers with OpenAI's API (``model="openai/<name>"`` with
    ``api_base=``): a transcription elsewhere would come back in the original language.
    """
    provider = "openai" if model.startswith("openai/") else _infer_provider(model)
    if provider != "openai":
        raise ValueError(
            f"translate_audio knows no translation endpoint for {model!r} "
            f"(provider: {provider}): only OpenAI's. Use an OpenAI model such as "
            "'whisper-1', or 'openai/<name>' with api_base= and api_key= for a server "
            "with OpenAI's API."
        )
    if client is not None:
        ignored = [
            f"{name}="
            for name in _CLIENT_OPTIONS
            if name != "api_key" and params.get(name) not in (None, "")
        ]
        if ignored:
            raise ValueError(
                f"Give {', '.join(ignored)} to your own client: with client=, "
                "translate_audio uses it as it is."
            )
    options = {
        ours: value
        for name, ours in _CLIENT_OPTIONS.items()
        if (value := params.pop(name, None)) not in (None, "")
    }
    if client is None:
        try:
            from openai import OpenAI
        except ImportError as e:
            raise ImportError(
                "The openai package is required for audio translation. "
                "Install it with: pip install openai"
            ) from e
        if "base_url" not in options:
            options["base_url"] = _openai_server()
        client = OpenAI(**options)
    params = {name: value for name, value in params.items() if value is not None}
    response = client.audio.translations.create(
        model=model.removeprefix("openai/"), **params
    )
    if inspect.iscoroutine(response):
        response.close()  # nothing was sent yet
        raise TypeError(
            "translate_audio needs a client that is not async, such as openai.OpenAI()."
        )
    return response


@_logged(
    "translate_audio", default_model=lambda: _get_config().audio.transcription_model
)
@_requires_credentials(lambda: _get_config().audio.transcription_model)
def translate_audio(
    audio: Union[str, Path, BinaryIO, bytes],
    *,
    model: str = None,
    prompt: str = None,
    api_key: str = None,
    **kwargs,
) -> str:
    """Translate audio from any language to English.

    The request goes to OpenAI's translation endpoint, the only one known here. A model of
    another provider raises ``ValueError``, rather than give a text in the original language.
    Errors of the request are those of the ``openai`` package.

    Args:
        audio: Audio file path, file object, or bytes
        model: Translation model (typically 'whisper-1')
        prompt: Optional text (in English) to guide translation
        api_key: The provider's key (default: resolved as everywhere in aix)
        **kwargs: Additional parameters of the request (``response_format``,
            ``temperature``, ``timeout``...) or of the client (``api_base`` for another
            server with OpenAI's API, ``max_retries``), or a whole ``client`` with its
            own settings, that is not async

    Returns:
        Translated text in English

    Examples:
        >>> from aix.audio import translate_audio
        >>> english_text = translate_audio("spanish_audio.mp3")  # doctest: +SKIP
        >>> print(english_text)  # doctest: +SKIP
        'This is the English translation.'
    """
    transcription = _transcription()
    if transcription is None:
        raise ImportError(
            "LiteLLM is required for audio translation. "
            "Install it with: pip install litellm"
        )

    # Handle different audio input types (same as transcribe)
    if isinstance(audio, (str, Path)):
        audio_path = Path(audio)
        with open(audio_path, "rb") as f:
            audio_data = f.read()
        filename = audio_path.name
    elif isinstance(audio, bytes):
        audio_data = audio
        filename = "audio.mp3"
    else:
        audio_data = audio.read()
        filename = getattr(audio, "name", "audio.mp3")

    model = _resolve_model(model or _get_config().audio.transcription_model)

    # Use translation endpoint
    params = {
        "model": model,
        "file": (filename, audio_data),
    }

    if prompt:
        params["prompt"] = prompt

    # Resolve and inject the API key (explicit arg > env/.env > config store).
    resolved_key = _resolve_api_key(model, api_key=api_key)
    if resolved_key is not None:
        params["api_key"] = resolved_key

    params.update(kwargs)

    try:  # LiteLLM may come to have a translation function of its own
        from litellm import translation as _litellm_translation
    except (ImportError, AttributeError):
        response = _openai_translation(**params)
    else:
        response = _litellm_translation(**params)

    if isinstance(response, str):
        return response
    else:
        return getattr(response, "text", str(response))
