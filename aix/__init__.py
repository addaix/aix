"""AIX: Artificial Intelligence eXtensions

A clean, pythonic facade for common AI operations that abstracts away
provider-specific details and complexities.

Quick Start:
    >>> from aix import chat, embeddings, prompt_func, models

    # Simple chat
    >>> response = chat("What is 2+2?")  # doctest: +SKIP
    'The answer is 4.'

    # Create prompt-based functions
    >>> translate = prompt_func("Translate to French: {text}")
    >>> translate(text="Hello world")  # doctest: +SKIP
    'Bonjour le monde'

    # Get embeddings
    >>> vecs = list(embeddings(["hello", "world"]))  # doctest: +SKIP
    >>> len(vecs)  # doctest: +SKIP
    2

    # Discover models
    >>> models.discover()  # doctest: +SKIP
    >>> list(models)[:5]  # doctest: +SKIP
    ['openai/gpt-4o', 'openai/gpt-4o-mini', ...]

Main Features:
    - chat(): Simple chat interface across providers
    - complete(): The whole response (all n choices, usage, finish reasons)
    - sample(): n answers to one prompt, concurrently or via provider-side n
    - supports(): ask whether a model honours a parameter (seed, n, response_schema...)
    - embeddings(): Vector embeddings for text
    - prompt_func(): Create functions from prompt templates
    - models: Model discovery and selection
    - generate_image(): Text-to-image generation
    - text_to_speech(), transcribe(): Audio operations
    - generate_video(): Text-to-video generation (provider-dependent)
    - Batch operations for efficiency
    - Clean, i2mint-style Mapping interfaces

Backends:
    - Uses LiteLLM for provider interactions
    - Supports OpenAI, Anthropic, Google, and 100+ models
    - OpenRouter integration for multi-provider access

For detailed documentation, see: https://github.com/thorwhalen/aix
"""

# Configuration (single source of truth for per-function defaults)
from aix import config
from aix.config import (
    AixConfig,
    get_config,
    set_config,
    configure,
    using,
    load_config,
    resolve_model,
)

# Credentials (unified, discoverable API-key resolution)
from aix.credentials import (
    resolve_api_key,
    check_requirements,
    check_keys,
    MissingCredentialError,
    PROVIDER_ENV_VARS,
)

# Core interfaces (new clean API)
from aix.chat import (
    chat,
    complete,
    Completion,
    Usage,
    ask,
    chat_with_history,
    ChatSession,
)
from aix.sampling import sample, Sample, Samples, SamplingError
from aix.tools import run_with_tools, python_tool, tool_schema, ToolRun, ToolCall
from aix.structured import ResponseSchema, SchemaValidationError
from aix.capabilities import supports, supported_params
from aix.embeddings import (
    embeddings,
    embed,
    cosine_similarity,
    find_most_similar,
    EmbeddingCache,
    batched_embeddings,
    cached_embeddings,
    iter_batches,
    text_cache_key,
    truncate_segment,
)
from aix.prompts import (
    ExtraFieldsWarning,
    prompt_func,
    prompt_to_text,
    prompt_to_json,
    PromptFuncs,
    common_funcs,
    constrained_answer,
    ConstraintViolation,
)
from aix.models import (
    models,
    ModelStore,
    discover_available_models,
    get_model_info,
    find_models,
)
from aix.batches import (
    batch_chat,
    batch_embeddings,
    batch_process,
    BatchProcessor,
    BatchError,
)
from aix.image import (
    generate_image,
    generate_images,
    edit_image,
    create_variation,
    GeneratedImage,
)
from aix.audio import (
    text_to_speech,
    transcribe,
    transcribe_with_timestamps,
    translate_audio,
    GeneratedAudio,
    TranscriptionResult,
)
from aix.video import (
    generate_video,
    animate_image as animate_image_to_video,
    extend_video,
    GeneratedVideo,
    get_available_providers as get_video_providers,
)
from aix.vision import (
    describe_image,
    to_image_content,
    compare_images,
    RubricVerdict,
    ImageComparison,
)

from aix.calllog import (
    CallRecord,
    call_logger,
    set_call_logger,
    jsonl_logger,
)

# Legacy interfaces (for backward compatibility)
from aix.gen_ai import chat_models, chat_funcs

# Version info
try:
    from importlib.metadata import PackageNotFoundError, version as _pkg_version

    __version__ = _pkg_version("aix")  # single source of truth: pyproject metadata
except PackageNotFoundError:  # source tree that is not installed
    __version__ = "0+unknown"

# Public API
__all__ = [
    # Configuration
    "config",
    "AixConfig",
    "get_config",
    "set_config",
    "configure",
    "using",
    "load_config",
    "resolve_model",
    # Opt-in call log
    "CallRecord",
    "call_logger",
    "set_call_logger",
    "jsonl_logger",
    # Credentials
    "resolve_api_key",
    "check_requirements",
    "check_keys",
    "MissingCredentialError",
    "PROVIDER_ENV_VARS",
    # Core chat
    "chat",
    "complete",
    "Completion",
    "Usage",
    "ask",
    "sample",
    "Sample",
    "Samples",
    "SamplingError",
    "ResponseSchema",
    # Tools (a model calling Python functions)
    "run_with_tools",
    "python_tool",
    "tool_schema",
    "ToolRun",
    "ToolCall",
    "SchemaValidationError",
    "supports",
    "supported_params",
    "chat_with_history",
    "ChatSession",
    # Embeddings
    "embeddings",
    "embed",
    "cosine_similarity",
    "find_most_similar",
    "EmbeddingCache",
    # Prompts
    "prompt_func",
    "ExtraFieldsWarning",
    "prompt_to_text",
    "prompt_to_json",
    "PromptFuncs",
    "common_funcs",
    "constrained_answer",
    "ConstraintViolation",
    # Models
    "models",
    "ModelStore",
    "discover_available_models",
    "get_model_info",
    "find_models",
    # Batches
    "batch_chat",
    "batch_embeddings",
    "batch_process",
    "BatchProcessor",
    "BatchError",
    # Image
    "generate_image",
    "generate_images",
    "edit_image",
    "create_variation",
    "GeneratedImage",
    # Audio
    "text_to_speech",
    "transcribe",
    "transcribe_with_timestamps",
    "translate_audio",
    "GeneratedAudio",
    "TranscriptionResult",
    # Video
    "generate_video",
    "animate_image_to_video",
    "extend_video",
    "GeneratedVideo",
    "get_video_providers",
    # Vision (image -> text)
    "describe_image",
    "to_image_content",
    "compare_images",
    "RubricVerdict",
    "ImageComparison",
    # Legacy
    "chat_models",
    "chat_funcs",
]
