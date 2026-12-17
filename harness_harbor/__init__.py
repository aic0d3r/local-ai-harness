"""Harbor integration for Local AI Harness (`--agent-import-path harness_harbor:LocalAiHarness`)."""

from .bundle import BUNDLE_FILES, EXTENSION_ENTRYPOINTS, REMOTE_ROOT, build_extension_flags, merge_agent_env

try:
    from .agent import LocalAiHarness, LocalAiHarnessMixin, ModelLimitsMixin
except ImportError:  # allow inspecting bundle helpers without `harbor` installed
    LocalAiHarness = None  # type: ignore[assignment]
    LocalAiHarnessMixin = None  # type: ignore[assignment]
    ModelLimitsMixin = None  # type: ignore[assignment]

__all__ = [
    "BUNDLE_FILES",
    "EXTENSION_ENTRYPOINTS",
    "REMOTE_ROOT",
    "build_extension_flags",
    "merge_agent_env",
    "LocalAiHarness",
    "LocalAiHarnessMixin",
    "ModelLimitsMixin",
]
