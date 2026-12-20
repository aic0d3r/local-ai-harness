"""Harbor agent adapter for Local AI Harness.

Usage with Harbor:
    harbor run --agent-import-path harness_harbor:LocalAiHarness ...

Uploads the container-safe extension subset directly from this repo (tool-hardening, tool-trim,
syntax-guard, image-prune, harbor-mode) with zero host-only dependencies (no sidecar, NPU, or MCP),
and best-effort pre-installs `semble` + caches its 1.1 MB model2vec embedding table during install().
"""

from __future__ import annotations

import asyncio
import shlex
from pathlib import Path
from typing import Any

from harbor.agents.installed.pi import Pi
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .bundle import (
    BUNDLE_FILES,
    LOCK_DIR,
    PASSTHROUGH_ENV,
    REMOTE_LOCK,
    REMOTE_ROOT,
    build_extension_flags,
    lock_pi_version,
    merge_agent_env,
    semble_install_command,
    task_agent_timeout,
)


class LocalAiHarnessMixin:
    """Place before Harbor's Pi (or HLB's HFPi) in bases. Uploads the container-safe extensions
    and prepends `--extension` flags before any `--`."""

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        # Harbor never gives the agent its timeout; the task's environment/ dir sits next to task.toml.
        # shortcut: ignores a job's agent_timeout_multiplier/override, set HARNESS_TRIAL_TIMEOUT_S when those differ
        env_dir = getattr(environment, "environment_dir", None)
        self._harness_trial_timeout = task_agent_timeout(Path(env_dir).parent / "task.toml") if env_dir else None
        dirs = sorted({(REMOTE_ROOT / rel).parent.as_posix() for _, rel in BUNDLE_FILES})
        mkdir_cmd = "mkdir -p " + " ".join(shlex.quote(d) for d in dirs) + f" && chmod -R a+rX {shlex.quote(REMOTE_ROOT.as_posix())}"
        await self.exec_as_root(environment, command=mkdir_cmd)  # type: ignore[attr-defined]
        await asyncio.gather(
            *(
                self._upload_config_text(  # type: ignore[attr-defined]
                    environment,
                    content=src.read_text(encoding="utf-8"),
                    remote_path=(REMOTE_ROOT / rel).as_posix(),
                    filename=src.name,
                )
                for src, rel in BUNDLE_FILES
            )
        )
        await super().run(instruction, environment, context)  # type: ignore[misc]

    def build_cli_flags(self) -> str:
        rest = super().build_cli_flags()  # type: ignore[misc]
        return f"{build_extension_flags(REMOTE_ROOT)} {rest}".strip()

    def harness_env(self) -> dict[str, str]:
        overrides = {k: self._get_env(k) for k in PASSTHROUGH_ENV}  # type: ignore[attr-defined]
        return merge_agent_env(overrides, trial_timeout_s=getattr(self, "_harness_trial_timeout", None))

    async def exec_as_agent(
        self,
        environment: BaseEnvironment,
        command: str,
        env: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> Any:
        if "pi " in command and "--print" in command:
            env = {**(env or {}), **self.harness_env()}
            # Ensure user-installed `semble` (~/.local/bin) is visible to bash subshells.
            command = f'export PATH="$HOME/.local/bin:$PATH"; {command}'
        return await super().exec_as_agent(environment, command, env=env, **kwargs)  # type: ignore[misc]


class ModelLimitsMixin:
    """Applies HLB_CONTEXT_WINDOW / HLB_MAX_OUTPUT_TOKENS / HLB_INPUT_MODALITIES to Harbor's custom
    Pi models.json (mirrors oppi_harbor.ModelLimitsMixin so custom endpoints keep full context)."""

    def _build_custom_models_json(self, access: Any, model_id: str) -> dict[str, Any] | None:
        models_json = super()._build_custom_models_json(access, model_id)  # type: ignore[misc]
        for provider in (models_json or {}).get("providers", {}).values():
            for model in provider.get("models", []):
                model.setdefault("compat", {}).update({"supportsDeveloperRole": False})
                if window := self._get_env("HLB_CONTEXT_WINDOW"):  # type: ignore[attr-defined]
                    model["contextWindow"] = int(window)
                if max_out := self._get_env("HLB_MAX_OUTPUT_TOKENS"):  # type: ignore[attr-defined]
                    model["maxTokens"] = int(max_out)
                if modalities := self._get_env("HLB_INPUT_MODALITIES"):  # type: ignore[attr-defined]
                    model["input"] = modalities.split(",")
        return models_json


class LocalAiHarness(LocalAiHarnessMixin, ModelLimitsMixin, Pi):
    """Standalone Harbor agent: Pi + Local AI Harness container extensions + optional offline semble."""

    @staticmethod
    def name() -> str:
        return "local-ai-harness"

    async def _install_pi_from_lock(self, environment: BaseEnvironment) -> None:
        from harbor.agents.installed.node_install import nvm_node_install_snippet

        lock_dir = shlex.quote(REMOTE_LOCK.as_posix())
        await self.exec_as_root(environment, command=f"mkdir -p {lock_dir} && chmod a+rX {lock_dir}")
        await asyncio.gather(
            *(
                self._upload_config_text(
                    environment,
                    content=(LOCK_DIR / name).read_text(encoding="utf-8"),
                    remote_path=(REMOTE_LOCK / name).as_posix(),
                    filename=name,
                )
                for name in ("package.json", "package-lock.json")
            )
        )
        await self.ensure_system_dependencies(environment, ("curl",))
        await self.exec_as_agent(
            environment,
            command=(
                f"set -euo pipefail; {nvm_node_install_snippet()} && "
                'mkdir -p "$HOME/.local-ai-harness-pi" && '
                f'cp {lock_dir}/package.json {lock_dir}/package-lock.json "$HOME/.local-ai-harness-pi/" && '
                'cd "$HOME/.local-ai-harness-pi" && '
                "npm ci --ignore-scripts --no-audit --no-fund && "
                'ln -sf "$HOME/.local-ai-harness-pi/node_modules/.bin/pi" "$(dirname "$(command -v node)")/pi" && '
                "pi --version"
            ),
        )

    async def install(self, environment: BaseEnvironment) -> None:
        locked = lock_pi_version()
        if locked and getattr(self, "_version", None) == locked and not getattr(self, "mcp_servers", None):
            await self._install_pi_from_lock(environment)
        else:
            await super().install(environment)
        if self._get_env("HARNESS_HARBOR_NO_SEMBLE") != "1":  # type: ignore[attr-defined]
            force = self._get_env("HARNESS_HARBOR_FORCE_SEMBLE")  # type: ignore[attr-defined]
            env = {"HARNESS_HARBOR_FORCE_SEMBLE": force} if force else None
            await self.exec_as_agent(environment, command=semble_install_command(), env=env)
