#!/usr/bin/env python3
"""Verify harness_harbor bundle manifest, CLI flags, env merging, Harbor mixin behavior, and make_config."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness_harbor import bundle, make_config  # noqa: E402


def test_bundle_files_exist_and_entrypoints_covered() -> None:
    rels = {rel for _, rel in bundle.BUNDLE_FILES}
    for src, rel in bundle.BUNDLE_FILES:
        assert src.is_file(), f"missing bundle file: {src}"
        assert not rel.startswith("/"), f"remote path must be relative: {rel}"
    for ep in bundle.EXTENSION_ENTRYPOINTS:
        assert ep in rels, f"entrypoint missing from BUNDLE_FILES: {ep}"


def test_flags_and_env_merging() -> None:
    flags = bundle.build_extension_flags(PurePosixPath("/tmp/local-ai-harness"))
    for ep in bundle.EXTENSION_ENTRYPOINTS:
        assert f"--extension /tmp/local-ai-harness/{ep}" in flags

    env = bundle.merge_agent_env({"HARNESS_BASH_TIMEOUT": "120"}, trial_timeout_s=900)
    assert env["HARNESS_BASH_TIMEOUT"] == "120"
    assert env["HARNESS_TRIAL_TIMEOUT_S"] == "900"
    assert env["TOOL_TRIM_MAX_CHARS"] == "12000"
    assert env["TOOL_TRIM_MAX_READ_CHARS"] == "20000"
    assert env["TOOL_TRIM_NO_SERENA_NUDGE"] == "1"
    assert bundle.lock_pi_version() == "1.2.0"
    assert "-lt 100" in bundle.semble_install_command()

    env_override = bundle.merge_agent_env({"HARNESS_TRIAL_TIMEOUT_S": "600"}, trial_timeout_s=900)
    assert env_override["HARNESS_TRIAL_TIMEOUT_S"] == "600"

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        toml = Path(tmp) / "task.toml"
        toml.write_text('[verifier]\ntimeout_sec = 60.0\n[agent]\ntimeout_sec = 1800.0\n')
        assert bundle.task_agent_timeout(toml) == 1800.0
        toml.write_text("[agent]\n")
        assert bundle.task_agent_timeout(toml) is None
        toml.write_text("not = = toml")
        assert bundle.task_agent_timeout(toml) is None
        assert bundle.task_agent_timeout(Path(tmp) / "missing.toml") is None


def test_mixin_with_mocked_harbor() -> None:
    # Install minimal stub `harbor` modules so agent.py can be imported without the harbor package.
    class FakePi:
        def __init__(self) -> None:
            self._env: dict[str, str] = {"HLB_CONTEXT_WINDOW": "131072", "HLB_MAX_OUTPUT_TOKENS": "8192"}
            self.uploaded: list[str] = []
            self.root_cmds: list[str] = []
            self.agent_calls: list[tuple[str, dict | None]] = []

        def _get_env(self, k: str) -> str | None:
            return self._env.get(k)

        async def exec_as_root(self, env, command: str) -> None:
            self.root_cmds.append(command)

        async def _upload_config_text(self, env, content: str, remote_path: str, filename: str) -> None:
            assert content
            self.uploaded.append(remote_path)

        async def exec_as_agent(self, environment, command: str, env=None, **kwargs):
            self.agent_calls.append((command, env))

        async def run(self, instruction: str, env, ctx) -> None:
            await self.exec_as_agent(env, f"pi --print {self.build_cli_flags()} -- {instruction}")

        async def install(self, env) -> None:
            pass

        async def ensure_system_dependencies(self, env, deps) -> None:
            self.root_cmds.append("deps:" + ",".join(deps))

        def build_cli_flags(self) -> str:
            return "--model openai/test"

        def _build_custom_models_json(self, access, model_id: str):
            return {"providers": {"openai": {"models": [{"id": model_id}]}}}

    mod_harbor = types.ModuleType("harbor")
    mod_agents = types.ModuleType("harbor.agents")
    mod_installed = types.ModuleType("harbor.agents.installed")
    mod_pi = types.ModuleType("harbor.agents.installed.pi")
    mod_pi.Pi = FakePi  # type: ignore[attr-defined]
    mod_node = types.ModuleType("harbor.agents.installed.node_install")
    mod_node.nvm_node_install_snippet = lambda: "echo nvm"  # type: ignore[attr-defined]
    mod_envs = types.ModuleType("harbor.environments")
    mod_env_base = types.ModuleType("harbor.environments.base")
    mod_env_base.BaseEnvironment = object  # type: ignore[attr-defined]
    mod_models = types.ModuleType("harbor.models")
    mod_models_agent = types.ModuleType("harbor.models.agent")
    mod_ctx = types.ModuleType("harbor.models.agent.context")
    mod_ctx.AgentContext = object  # type: ignore[attr-defined]

    stubs = {
        "harbor": mod_harbor,
        "harbor.agents": mod_agents,
        "harbor.agents.installed": mod_installed,
        "harbor.agents.installed.pi": mod_pi,
        "harbor.agents.installed.node_install": mod_node,
        "harbor.environments": mod_envs,
        "harbor.environments.base": mod_env_base,
        "harbor.models": mod_models,
        "harbor.models.agent": mod_models_agent,
        "harbor.models.agent.context": mod_ctx,
    }
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        sys.modules.pop("harness_harbor.agent", None)
        agent_mod = importlib.import_module("harness_harbor.agent")
        a = agent_mod.LocalAiHarness()
        assert a.name() == "local-ai-harness"
        # Matching locked Pi version uses fast npm ci lockfile path
        a._version = bundle.lock_pi_version()
        asyncio.run(a.install(object()))
        assert any("npm ci --ignore-scripts --no-audit --no-fund" in cmd for cmd, _ in a.agent_calls)
        assert any("semble" in cmd for cmd, _ in a.agent_calls)
        assert any(p.endswith("/package-lock.json") for p in a.uploaded)
        a.uploaded.clear()
        import tempfile

        # real Harbor sets no timeout on the agent: it must come from <task>/task.toml next to environment/
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "task.toml").write_text("[agent]\ntimeout_sec = 1200.0\n")
            asyncio.run(a.run("fix bug", types.SimpleNamespace(environment_dir=Path(tmp) / "environment"), object()))
        assert len(a.uploaded) == len(bundle.BUNDLE_FILES)
        pi_call = [c for c in a.agent_calls if "pi --print" in c[0]][0]
        assert "--extension /tmp/local-ai-harness/harbor-mode/index.ts" in pi_call[0]
        assert pi_call[1]["HARNESS_TRIAL_TIMEOUT_S"] == "1200"
        assert pi_call[1]["TOOL_TRIM_NO_SERENA_NUDGE"] == "1"
        mj = a._build_custom_models_json(None, "m")
        assert mj["providers"]["openai"]["models"][0]["contextWindow"] == 131072
        assert mj["providers"]["openai"]["models"][0]["maxTokens"] == 8192
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def test_make_config() -> None:
    ns = types.SimpleNamespace(
        tasks_dir="/data/tasks",
        tasks="a,b",
        agents="pi,local-ai-harness",
        base_url="http://host.docker.internal:18753/v1",
        api_key="local",
        model="Qwen4",
        pi_version="1.10.0",
        context=131072,
        max_tokens=16384,
        modalities="text",
        attempts=2,
        concurrent=4,
        timeout_multiplier=1.0,
        trial_timeout=None,
        jobs_dir="jobs",
        finish_gate=False,
        host_network=False,
        out="unused.json",
    )
    cfg = make_config.build_config(ns)
    assert len(cfg["agents"]) == 2
    assert cfg["agents"][1]["import_path"] == "harness_harbor:LocalAiHarness"
    assert "HARNESS_TRIAL_TIMEOUT_S" not in cfg["agents"][1]["env"]  # read per task by the agent
    ns.trial_timeout = 900
    assert make_config.build_config(ns)["agents"][1]["env"]["HARNESS_TRIAL_TIMEOUT_S"] == "900"
    assert "HARNESS_FINISH_GATE" not in cfg["agents"][1]["env"]
    assert cfg["agents"][0]["kwargs"]["context_window"] == 131072  # plain pi gets the window too
    assert cfg["environment"] == {"type": "docker"}
    assert cfg["datasets"][0]["task_names"] == ["a", "b"]

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        ns.finish_gate, ns.host_network, ns.out = True, True, f"{tmp}/ab.json"
        cfg = make_config.build_config(ns)
        assert cfg["agents"][1]["env"]["HARNESS_FINISH_GATE"] == "1"
        assert "HARNESS_FINISH_GATE" not in cfg["agents"][0]["env"]
        overlay = Path(cfg["environment"]["extra_docker_compose"][0])
        assert "network_mode: host" in overlay.read_text()


if __name__ == "__main__":
    test_bundle_files_exist_and_entrypoints_covered()
    test_flags_and_env_merging()
    test_mixin_with_mocked_harbor()
    test_make_config()
    print("ok")
