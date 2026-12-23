# Subagent extension for pi (worker, scout, reviewer, planner)

Delegate tasks to specialized subagents with isolated context windows.

## Features

- **Isolated context**: Each subagent runs in a separate `pi` process
- **Streaming output**: See tool calls and progress as they happen
- **Parallel streaming**: All parallel tasks stream updates simultaneously
- **Markdown rendering**: Final output rendered with proper formatting (expanded view)
- **Usage tracking**: Shows turns, tokens, cost, and context usage per agent
- **Abort support**: Ctrl+C propagates to kill subagent processes
- **Stop one agent**: `/stop-agent` ends a single subagent (with a picker when several run). The others go on, and the main agent gets the last message the stopped one had finished, marked as stopped by you. In a chain, the chain ends there

## Structure

```
subagent/
├── README.md            # This file
├── index.ts             # The extension (entry point)
├── agents.ts            # Agent discovery logic
├── confine.ts           # Limits what project-local agents may set (model, skills)
├── result.ts            # Exit codes and the {previous} placeholder
├── panel.ts             # One live row per running subagent, above the editor
├── agents/              # Sample agent definitions
│   ├── scout.md         # Fast recon, returns compressed context
│   ├── planner.md       # Creates implementation plans
│   ├── reviewer.md      # Code review
│   └── worker.md        # General-purpose (full capabilities)
└── prompts/             # Workflow presets (prompt templates)
    ├── implement.md     # scout -> planner -> worker
    ├── scout-and-plan.md    # scout -> planner (no implementation)
    └── implement-and-review.md  # worker -> reviewer -> worker
```

## Installation

From the repository root, symlink the files:

```bash
# Symlink the extension (must be in a subdirectory with index.ts)
mkdir -p ~/.pi/agent/extensions/subagent
ln -sf "$(pwd)/extensions/subagent/index.ts" ~/.pi/agent/extensions/subagent/index.ts
ln -sf "$(pwd)/extensions/subagent/agents.ts" ~/.pi/agent/extensions/subagent/agents.ts
ln -sf "$(pwd)/extensions/subagent/confine.ts" ~/.pi/agent/extensions/subagent/confine.ts
ln -sf "$(pwd)/extensions/subagent/result.ts" ~/.pi/agent/extensions/subagent/result.ts
ln -sf "$(pwd)/extensions/subagent/panel.ts" ~/.pi/agent/extensions/subagent/panel.ts

# Symlink agents
mkdir -p ~/.pi/agent/agents
for f in extensions/subagent/agents/*.md; do
  ln -sf "$(pwd)/$f" ~/.pi/agent/agents/$(basename "$f")
done

# Symlink workflow prompts
mkdir -p ~/.pi/agent/prompts
for f in extensions/subagent/prompts/*.md; do
  ln -sf "$(pwd)/$f" ~/.pi/agent/prompts/$(basename "$f")
done
```

## Security Model

This tool executes a separate `pi` subprocess with a delegated system prompt and tool/model configuration.

**Project-local agents** (`.pi/agents/*.md`) are repo-controlled prompts that can instruct the model to read files, run bash commands, etc.

**Default behavior:** Only loads **user-level agents** from `~/.pi/agent/agents`.

To enable project-local agents, pass `agentScope: "both"` (or `"project"`). Only do this for repositories you trust.

The tool asks for confirmation every time before running project-local agents. Project trust does not skip it: pi counts a repo whose only `.pi` content is `agents/` as trusted without ever asking. The model cannot switch the question off, and with no one to ask (print mode, a nested run) project agents are refused. A project agent also cannot choose its own `model:` (it runs on the session's), and its `skills:` are limited to bare names under `~/.pi/agent/skills`: an absolute, `~/` or `../` path is ignored.

**Limits.** A child is a leaf: the `subagent` tool is not registered inside a subagent (`PI_SUBAGENT=1`), so delegation cannot recurse. A child that runs longer than 30 minutes is stopped (`PI_SUBAGENT_TIMEOUT_S`, `0` = no limit); stopping, by abort or timeout, ends the child's whole process group, and its stderr is capped at 64 KB. If a subagent used a network tool (web fetch, MCP search, `curl`...), what it fetched comes back as its answer, so the taint gate treats the parent as tainted from then on, exactly as if the parent had fetched it. In a chain that applies at once: every later step, which reads that answer as `{previous}`, starts tainted.

## Usage

### Single agent
```
Use scout to find all authentication code
```

### Parallel execution
```
Run 2 scouts in parallel: one to find models, one to find providers
```

### Chained workflow
```
Use a chain: first have scout find the read tool, then have planner suggest improvements
```

### Workflow prompts
```
/implement add Redis caching to the session store
/scout-and-plan refactor auth to support OAuth
/implement-and-review add input validation to API endpoints
```

## Tool Modes

| Mode | Parameter | Description |
|------|-----------|-------------|
| Single | `{ agent, task }` | One agent, one task |
| Parallel | `{ tasks: [...] }` | Multiple agents run concurrently (max 8; how many at once: see Limitations) |
| Chain | `{ chain: [...] }` | Sequential with `{previous}` placeholder |

## Output Display

**Collapsed view** (default):
- Status icon (✓/✗/⏳) and agent name
- Last 5-10 items (tool calls and text)
- Usage stats: `3 turns ↑input ↓output RcacheRead WcacheWrite $cost ctx:contextTokens model`

**Expanded view** (Ctrl+O):
- Full task text
- All tool calls with formatted arguments
- Final output rendered as Markdown
- Per-task usage (for chain/parallel)

**Parallel mode streaming**:
- Shows all tasks with live status (⏳ running, ✓ done, ✗ failed)
- Updates as each task makes progress
- Shows "2/3 done, 1 running" status
- Returns each completed task's final output to the parent model, capped at 50 KB per task
- Returns failure diagnostics from stderr/error messages when a child exits before producing output

**Tool call formatting** (mimics built-in tools):
- `$ command` for bash
- `read ~/path:1-10` for read
- `grep /pattern/ in ~/path` for grep
- etc.

## Agent Definitions

Agents are Markdown files with YAML frontmatter:

```markdown
---
name: my-agent
description: What this agent does
tools: read, grep, find, ls
model: claude-haiku-4-5
skills: ui-ux-work
---

System prompt for the agent goes here.
```

When `model` is omitted, the subagent inherits the dispatching session's active model and thinking level.

`skills` is opt-in per agent and accepts a skill name (resolved under `<agentDir>/skills`), a
`~/` or absolute path, or a comma-separated list. Subagents still run with `--no-skills`, so
discovery never costs anything. For each declared skill the dispatcher appends the SKILL.md
body to the subagent's system prompt *and* passes `--skill <path>`: pi's `--skill` alone only
registers the skill in `<available_skills>` (name, description, path) and leaves the body to be
read, which needs the subagent to cooperate. Inlining makes it unconditional; the registration
stays so relative paths inside the skill (`reference/...`) resolve. A missing skill is skipped,
not fatal. Leave `skills` off unless the agent's job needs it: the measured ~1.4s-per-dispatch
skill scan is why subagents run with `--no-skills` in the first place.

**Locations:**
- `~/.pi/agent/agents/*.md` - User-level (always loaded)
- `.pi/agents/*.md` - Project-level (only with `agentScope: "project"` or `"both"`)

Project agents override user agents with the same name when `agentScope: "both"`.

## Sample Agents

| Agent | Purpose | Model | Tools |
|-------|---------|-------|-------|
| `scout` | Fast codebase recon | (inherits) | read, grep, find, ls, bash, mcp__semble__search |
| `planner` | Implementation plans | (inherits) | read, grep, find, ls |
| `reviewer` | Code review | (inherits) | read, grep, find, ls, bash, mcp__semble__search |
| `worker` | General-purpose | (inherits) | (all default) |

## Workflow Prompts

| Prompt | Flow |
|--------|------|
| `/implement <query>` | scout → planner → worker |
| `/scout-and-plan <query>` | scout → planner |
| `/implement-and-review <query>` | worker → reviewer → worker |

## Error Handling

- **Exit code != 0**: Tool returns error with stderr/output
- **stopReason "error"**: LLM error propagated with error message
- **stopReason "aborted"**: User abort (Ctrl+C) kills subprocess, throws error
- **stopReason "length"**: The reply hit the output token limit: reported as failed, with the partial text passed back
- **Chain mode**: Stops at first failing step, reports which step failed

## Limitations

- Output truncated to last 10 items in collapsed view (expand to see all)
- Parallel model-visible output is capped at 50 KB per task; full results remain in tool details
- Agents are discovered fresh on each invocation (allows editing mid-session)
- Parallel mode takes up to 8 tasks. How many run at once comes from `./harness config` -> parallel; on `auto` it is the stream count `./harness tune` measured minus one, so the main session keeps its slot and prompt cache. With no probe it is 4
