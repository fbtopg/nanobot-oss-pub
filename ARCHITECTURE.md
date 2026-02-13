# Nanobot System Architecture
## Complete Wiring Reference (for debugging & upgrading)

> Last updated: 2025-02-14 (Session 3 — final)
> Use this document when starting a new chat session with no prior context.
> Paste the relevant section to give the AI full context about the system.

---

## 1. Directory Structure
~/nanobot/nanobot/ # SOURCE CODE (Python package)
├── main.py # Entry point: python -m nanobot
├── agent/
│ ├── loop.py # ★ CORE: AgentLoop — dispatcher + message processing
│ ├── context.py # ContextBuilder + _get_identity() + truncate/compress
│ ├── memory.py # MemoryStore: MEMORY.md + HISTORY.md
│ ├── skills.py # SkillsLoader: reads SKILL.md files
│ ├── metacognition.py # MetaCognitionLoop — budget/time/progress monitoring
│ ├── router.py # CostAwareRouter — complexity → model selection
│ ├── validator.py # AdversarialValidator — iterative claim validation
│ ├── shared_memory.py # SharedWorkingMemory — CRDT (LWW) registers
│ ├── yield_protocol.py # YieldManager + AttentionManager — human escalation
│ ├── speculative.py # SpeculativeBrancher — parallel approach exploration
│ ├── subagent.py # SubagentManager — spawn/steer/cancel workers
│ ├── planner.py # Planner + PlanExecutor — DAG decomposition
│ ├── memoization.py # SemanticCache — avoid redundant LLM calls
│ └── tools/
│ ├── registry.py # ToolRegistry: register/execute/get_definitions
│ ├── base.py # Tool base class
│ ├── filesystem.py # ReadFileTool, WriteFileTool, EditFileTool, ListDirTool
│ ├── shell.py # ExecTool — subprocess execution
│ ├── web.py # WebSearchTool (Brave API), WebFetchTool
│ ├── message.py # MessageTool — send messages to user mid-task
│ ├── spawn.py # SpawnTool — spawn background workers
│ ├── cron.py # CronTool — schedule recurring tasks
│ ├── speculative_tool.py # SpeculativeTool
│ ├── validate_tool.py # ValidateTool
│ └── plan_tool.py # PlanTool
├── bus/
│ ├── queue.py # MessageBus: lane-aware async queue + release_session()
│ ├── events.py # InboundMessage, OutboundMessage, MessageMode, LaneType
│ └── wal.py # WriteAheadLog + CheckpointStore
├── channels/
│ ├── manager.py # ChannelManager + set_agent_loop() for /stop /workers
│ ├── base.py # BaseChannel abstract class
│ ├── telegram.py # TelegramChannel — /start /reset /stop /workers /help
│ └── ... # Stubs (discord, slack, etc.)
├── config/
│ ├── schema.py # Pydantic config: NanobotConfig, ExecToolConfig
│ └── loader.py # Load from env vars / config.toml
├── providers/
│ ├── base.py # LLMProvider, LLMResponse, ToolCall
│ ├── litellm_provider.py # LiteLLMProvider via litellm/openrouter
│ └── registry.py # Provider registry
├── session/
│ └── manager.py # SessionManager — per-chat JSON history
├── cron/
│ ├── service.py # CronService
│ └── types.py # CronJob types
├── heartbeat/
│ └── service.py # HeartbeatService
├── observability/
│ ├── health.py # HTTP /health + /status endpoints
│ ├── logging.py # Loguru config
│ └── status.py # Status reporting
├── skills/ # Built-in SKILL.md files
└── utils/
└── helpers.py

text

### Data & Runtime Directories
~/.nanobot/ # ★ RUNTIME DATA (canonical)
├── config.json # ★ MASTER CONFIG — model, channels, providers, API keys
├── workspace/ # ★ BOT WORKSPACE (config.workspace_path resolves here)
│ ├── IDENTITY.md # Bootstrap: extended tool guide and patterns
│ ├── AGENTS.md # Bootstrap: agent instructions (delegation-reinforcing)
│ ├── SOUL.md # Bootstrap: personality (delegation-reinforcing)
│ ├── USER.md # Bootstrap: user preferences
│ ├── ARCHITECTURE.md # This file
│ ├── memory/
│ │ ├── MEMORY.md # Long-term facts
│ │ └── HISTORY.md # Conversation summaries
│ ├── skills/ # Custom skills (override builtins)
│ └── projects/ # Bot-created project files
├── sessions_v2/ # Per-chat conversation history JSON
│ ├── telegram_1074065334.json
│ └── system_telegram_*.json
├── checkpoints/ # Processing state checkpoints
└── cron/jobs.json # Scheduled jobs

~/nanobot/ # SOURCE CODE (pip install -e .)
├── nanobot/ # Python package
├── IDENTITY.md # Copy (also in workspace)
├── ARCHITECTURE.md # Copy (also in workspace)
└── ...

text

**⚠️ CONFIG PRIORITY:** `~/.nanobot/config.json` is the **master config** and overrides
environment variables for model selection. Always edit config.json for model changes.

```bash
# Check current model
grep '"model"' ~/.nanobot/config.json

# Change model
sed -i 's|"model": ".*"|"model": "openrouter/anthropic/claude-3.5-sonnet"|' ~/.nanobot/config.json
⚠️ WORKSPACE PATH: The canonical runtime workspace is ~/.nanobot/workspace/.

bash
python3 -c "from nanobot.config.loader import load_config; print(load_config().workspace_path)"
# → /home/geonu/.nanobot/workspace
Bootstrap files (IDENTITY.md, AGENTS.md, SOUL.md, USER.md) must be in this directory.
ContextBuilder is initialized with this path. Files in ~/nanobot/ are NOT automatically read.

2. Boot Sequence
text
python -m nanobot
└─ cli/commands.py:gateway()
   ├─ config/loader.py → Load NanobotConfig (from ~/.nanobot/config.json)
   ├─ providers/litellm_provider → Create LLMProvider
   ├─ bus/queue.py → Create MessageBus
   ├─ session/manager.py → Create SessionManager
   ├─ agent/loop.py → Create AgentLoop(workspace=config.workspace_path)
   │  ├─ ContextBuilder(workspace)  ← reads from ~/.nanobot/workspace/
   │  ├─ _register_default_tools() → 10 base tools
   │  └─ _init_subsystems()
   │     ├─ _init_checkpoints()
   │     ├─ _init_yield_protocol()
   │     ├─ _init_metacognition()
   │     ├─ _init_shared_memory()
   │     ├─ _init_router()
   │     ├─ _init_subagent_manager()
   │     ├─ _init_brancher()
   │     ├─ _init_validator()
   │     ├─ _init_planner()
   │     ├─ _init_plan_executor()
   │     ├─ _init_cache()
   │     ├─ _wire_subsystems() → Cross-references including router→subagent
   │     └─ _register_subsystem_tools() → 3 more tools (13 total)
   ├─ channels/manager.py → ChannelManager(config, bus, session_manager)
   ├─ channels.set_agent_loop(agent) → ★ Wires /stop /workers access
   ├─ cron/service.py → Start cron
   ├─ heartbeat/service.py → Start heartbeat
   └─ health.py → HTTP /health on 18791
Tools (13): read_file, write_file, edit_file, list_dir, exec,
web_search, web_fetch, message, spawn, cron,
speculative_branch, validate, plan

Critical Invariants
bash
# Must be exactly 1:
grep -n "async def run(self)" ~/nanobot/nanobot/agent/loop.py

# Must exist in finally block:
grep -n "release_session" ~/nanobot/nanobot/agent/loop.py

# Must exist after tool execution:
grep -n "Spawn detected" ~/nanobot/nanobot/agent/loop.py

# Must exist:
grep -n "set_agent_loop" ~/nanobot/nanobot/cli/commands.py
3. Delegation Architecture (Manager/Worker Pattern)
Main Agent = Fast Dispatcher
Uses dispatcher model (claude-3.5-sonnet — set in config.json)
NEVER calls router
Reads request → spawn() workers → STOP immediately
Guaranteed dispatch message: "On it! Dispatched a worker. I'll report back when done. ⏳"
1 iteration per delegated message
Stays free for more user messages
Workers = Background Sub-agents
Background asyncio.Tasks via SubagentManager
USE CostAwareRouter to pick model by task complexity
Have 7 tools: read_file, write_file, edit_file, list_dir, exec, web_search, web_fetch
Do NOT have: message, spawn, cron, speculative_branch, validate, plan
Max 8 concurrent (SubagentManager.MAX_CONCURRENT)
Max 15 iterations each
Send progress to user every 3 tool calls via _send_progress()
Report which model was used in completion announcement
Results → system message on bus → _process_system_message() → LLM summarizes → user
Spawn Break (loop.py) — ★ CRITICAL
After tool execution, if "spawn" in tools_used:

python
if "spawn" in tools_used:
    spawn_count = sum(1 for t in tools_used if t == "spawn")
    plural = "workers" if spawn_count > 1 else "a worker"
    final_content = response.content or f"On it! Dispatched {plural}. I'll report back when done. ⏳"
    if not final_content or not final_content.strip():
        final_content = f"On it! Dispatched {plural}. I'll report back when done. ⏳"
    logger.info("🚀 Spawn detected — breaking loop (dispatcher done)")
    break
This prevents the dispatcher from continuing to do work after delegating.
Also guarantees the user always sees a dispatch confirmation message.

Worker Flow
text
SubagentManager.spawn(task) → asyncio.create_task(_run_subagent())
  ├─ Creates own ToolRegistry (7 tools)
  ├─ Router picks model: self.router.route(task, OutputVisibility.INTERNAL)
  ├─ Runs up to 15 iterations
  ├─ Every 3 tool calls → _send_progress() → OutboundMessage → user sees live update
  │   └─ "📝 Worker [abc123] — Build REST API — Step 6: exec (iteration 2/15)"
  ├─ On completion → _announce_result(model=worker_model)
  │   └─ InboundMessage(channel="system", chat_id="telegram:CHATID")
  │   └─ Includes "(model: claude-opus-4.5)" in status text
  └─ Bus picks up system message → _process_system_message() → user sees result
Progress Reporting (subagent.py)
Workers send live progress to the user every 3 tool calls via _send_progress():

python
# Tool emoji mapping
write_file → 📝, edit_file → ✏️, read_file → 📖, list_dir → 📂
exec → ⚙️, web_search → 🔍, web_fetch → 🌐, other → 🔧

# Message format
"{emoji} Worker [{task_id}] — {label}\nStep {tool_num}: {tool_name} (iteration {iter}/{max})"
Progress is best-effort (errors silently caught, won't crash worker).
Published via bus.publish_outbound() → delivered directly to Telegram.

Cancellation
/stop → TelegramChannel._on_stop() → subagent_mgr.cancel_all()
/workers → TelegramChannel._on_workers() → subagent_mgr.get_running()
Access path: channel._agent_loop.subagent_mgr (wired by set_agent_loop)
4. Model Routing (Workers Only)
Models
text
Dispatcher:  claude-3.5-sonnet         — config.json (reliable tool calling, cheap enough)
Router tiers (workers only):
  fast:      claude-3-haiku            — max SIMPLE,   \$0.25/1k tokens
  balanced:  kimi-k2.5, claude-sonnet-4 — max MODERATE, \$3.00/1k tokens
  capable:   claude-opus-4.5           — max EXPERT,   \$15.00/1k tokens
Classification (_classify)
text
TRIVIAL:  len < 10 or greeting (hi, hello, thanks...)
SIMPLE:   "list", "show", "what is", "explain" (score >= 1)
MODERATE: default (no strong signals)
COMPLEX:  score >= 2 from keywords below, or len > 500
EXPERT:   "security audit", "system design", "formal verification" (score >= 3)
Complex Keywords (weight)
text
(2) implement, build, create, refactor, migrate, deploy
(2) write.*app|api|server|service|system|tool|script|module
(2) debug.*complex, compare.*approach, multi-step
(2) create.*system, multiple tasks/steps/things
(1) analyze, trade-off, workflow, test, auth, database, endpoint
(+2) length > 500 chars
(+1) length > 200 chars
Test router locally
bash
cd ~/nanobot && .venv/bin/python3 << 'TESTEOF'
from nanobot.agent.router import CostAwareRouter, OutputVisibility, _default_tiers
router = CostAwareRouter()
router.tiers = _default_tiers()
tests = ["hi", "list files", "build a REST API with auth and tests",
         "perform a security audit and formal verification"]
for t in tests:
    r = router.route(t, OutputVisibility.INTERNAL)
    print(f"{r.complexity.name:10} → {r.model.split('/')[-1]:25} | {t[:60]}")
TESTEOF
Budget-Aware Downgrade
When metacognition reports low remaining budget:

< 30% remaining → cap at MODERATE
< 10% remaining → cap at SIMPLE
Internal Visibility Downgrade (Softened)
Workers use OutputVisibility.INTERNAL. Downgrade only applies to EXPERT level:

EXPERT → COMPLEX (downgrades one tier)
COMPLEX → stays COMPLEX → opus ✅
MODERATE → stays MODERATE → kimi ✅
SIMPLE → stays SIMPLE → haiku ✅
python
# router.py line 190 — only downgrades above COMPLEX
if visibility == OutputVisibility.INTERNAL and complexity > TaskComplexity.COMPLEX:
    effective_complexity = TaskComplexity(complexity - 1)
Previous bug: was > TaskComplexity.SIMPLE which downgraded everything, causing all
workers to use kimi (same as dispatcher). Fixed 2025-02-14.

5. System Prompt Architecture
Assembly Order (context.py:build_system_prompt)
text
1. _get_identity()           ← ★ DELEGATION RULES (hardcoded in method, highest priority)
2. _load_bootstrap_files()   ← IDENTITY.md, AGENTS.md, SOUL.md, USER.md from workspace
3. Memory context            ← MEMORY.md contents
4. Always-on skills          ← Skills with always=true in frontmatter
5. Skills summary            ← XML list of available skills
_get_identity() — The Core Prompt
Located in context.py. HARDCODED in the method (not in a file). Contains:

"You are a MANAGER, not a worker"
"⚡ CRITICAL OPERATING RULE: DELEGATE FIRST"
For ANY task > 2 tool calls → spawn → message → STOP
CORRECT vs WRONG behavior examples with concrete scenarios
Anti-hallucination rules:
"Delegating means calling the spawn() TOOL in your tool_calls"
"Writing text like 'worker dispatched' without calling spawn() is NOT delegating"
"If your response has zero tool_calls, you have NOT delegated anything"
"You MUST respond with tool_calls (spawn + message), NEVER just describe what you would do"
When NOT to spawn (greetings, quick reads, chat)
Workspace paths, memory file locations
Bootstrap Files (all must reinforce delegation)
text
~/.nanobot/workspace/AGENTS.md  — "Delegate heavy work, spawn for anything non-trivial"
~/.nanobot/workspace/SOUL.md    — "Manager that delegates, fast to respond"
~/.nanobot/workspace/USER.md    — "User wants delegation, hates waiting for long tool chains"
~/.nanobot/workspace/IDENTITY.md — Extended tool guide and patterns
⚠️ Bootstrap files must NOT contradict delegation. A previous version of AGENTS.md
said "Use tools proactively — do it, don't describe" which caused the bot to always
work inline. All bootstrap files were rewritten to reinforce delegation.

Bootstrap File List
python
BOOTSTRAP_FILES = ["AGENTS.md", "SOUL.md", "USER.md", "TOOLS.md", "IDENTITY.md"]
# Only files that exist in workspace are loaded
6. Session Lane Concurrency (bus/queue.py)
Lane Types
text
system:     priority 0, max_concurrent=4  — worker results, cron
session:*   priority 10, max_concurrent=1 — user messages (per-chat serialization)
background: priority 20, max_concurrent=2 — low-priority work
Flow
text
consume_inbound():
  1. Check system lane (priority 0)
  2. Check session lanes (priority 10) — ONLY if session NOT in _active_sessions
  3. Check background lane (priority 20)
  Returns message + adds session to _active_sessions (LOCKS)

release_session(session_key, wal_id):
  Removes from _active_sessions (UNLOCKS)
  Cleans up empty lanes
  Wakes consumer via _notify.set()
Critical: release_session in finally block
python
# In AgentLoop.run():
while self._running:
    try:
        msg = await asyncio.wait_for(self.bus.consume_inbound(), timeout=1.0)
        session_key = msg.session_key
        try:
            response = await self._process_message(msg)
            ...
        except Exception:
            ...
        finally:
            self.bus.release_session(session_key, msg.metadata.get("_wal_id", ""))
    except asyncio.TimeoutError:
        continue
Without this, the session lane locks forever after first message.

Steer/Interrupt
steer: inject message into active session (pop_steer)
interrupt: flag active session for cancellation (pop_interrupt)
7. Message Flow (Delegation Happy Path)
text
User: "Build me a REST API"
  │
  ▼
TelegramChannel._on_message() → InboundMessage(session lane)
  │
  ▼
MessageBus.publish_inbound() → session lane, _active_sessions.add()
  │
  ▼
AgentLoop.run() → consume_inbound()
  │
  ▼
_process_message()
  ├─ SessionManager.get_or_create()
  ├─ ContextBuilder.build_messages()
  │
  ├─ Iteration 1:
  │   ├─ 🤖 LLM call (dispatcher model — claude-3.5-sonnet)
  │   ├─ LLM returns tool_calls: [spawn(...)]
  │   ├─ 🔧 spawn(task="Build REST API...") → worker starts in background
  │   ├─ 🚀 "spawn" in tools_used → guaranteed message + BREAK
  │
  ├─ final_content = "On it! Dispatched a worker. I'll report back when done. ⏳"
  │
  ▼
finally: bus.release_session() ← UNLOCKS lane
  │
  ▼ User is FREE to send more messages

... Meanwhile in background ...

SubagentManager._run_subagent()
  ├─ 🔀 Router picks model by complexity
  ├─ Worker does real work (write_file, exec, etc.)
  ├─ Every 3 tool calls → _send_progress() → user sees live update
  │   └─ "📝 Worker [abc] — Step 6: write_file (iteration 2/15)"
  ├─ On completion → _announce_result(model=worker_model)
  │   └─ InboundMessage(channel="system") → system lane (priority 0)
  │   └─ Status includes "(model: claude-opus-4.5)"
  │
  ▼
AgentLoop.run() picks up system message
  │
  ▼
_process_system_message()
  ├─ Parse origin: "telegram:1074065334"
  ├─ LLM summarizes worker result
  │
  ▼
OutboundMessage → user sees "Here's what was built: ... (model: claude-opus-4.5)"
8. Context Window Management
truncate_tool_output() — context.py
python
MAX_TOOL_OUTPUT_CHARS = 4000
# Keeps head + tail, truncates middle
compress_history() — context.py
python
MAX_CONTEXT_MESSAGES = 40
# If > 41 messages, summarizes older ones
Memory Consolidation — loop.py
python
# When session > memory_window (100) messages:
# - LLM summarizes → HISTORY.md
# - Facts extracted → MEMORY.md
# - Session trimmed
Interleaved CoT
After each tool execution, "Reflect on results" appended — UNLESS spawn was used
(then loop breaks immediately).

9. Subsystem Wiring
Constructor Signatures (gotchas marked)
python
MetaCognitionLoop(token_limit=100000)          # NOT token_budget
CostAwareRouter()
SpeculativeBrancher(provider, model, workspace) # workspace REQUIRED
AdversarialValidator(provider, model)
Planner(provider, model)
PlanExecutor(provider, model, execute_fn)       # callback NOT agent ref
CheckpointStore(checkpoint_dir)                 # REQUIRED
SharedWorkingMemory()
YieldManager()
AttentionManager()
SemanticCache()
SubagentManager(provider, workspace, bus, model, brave_api_key, exec_config)
# .router wired later, .cancel_all() and .cancel_one() for /stop
Cross-Wiring (_wire_subsystems)
python
metacognition.yield_manager     = yield_manager
router.metacognition            = metacognition        # Budget-aware downgrade
shared_memory.yield_manager     = yield_manager
yield_manager.attention_manager = attention_manager
subagent_mgr.shared_memory      = shared_memory
subagent_mgr.router             = router               # ★ Workers use router
# In cli/commands.py:
channels.set_agent_loop(agent)                          # ★ /stop /workers access
10. Telegram Commands
Command	Handler	What it does
/start	_on_start	Welcome message
/reset	_on_reset	Clear conversation history
/stop	_on_stop	Cancel all running workers via cancel_all()
/workers	_on_workers	List running workers via get_running()
/help	_on_help	Show available commands
Access chain: channel._agent_loop.subagent_mgr (wired by set_agent_loop)

11. Configuration
Config File (MASTER — takes priority over env vars for model)
bash
~/.nanobot/config.json    # ★ Master config — model, channels, providers, API keys
Key fields:

json
{
  "agents": {
    "defaults": {
      "model": "openrouter/anthropic/claude-3.5-sonnet",
      "maxTokens": 128000,
      "temperature": 0.7,
      "maxToolIterations": 50,
      "memoryWindow": 100
    }
  }
}
Environment Variables (systemd override)
bash
# Set via: sudo systemctl edit nanobot
NANOBOT_TELEGRAM_TOKEN=...                          # Telegram bot token
OPENROUTER_API_KEY=...                              # LLM provider key
BRAVE_API_KEY=...                                   # Web search
NANOBOT_MODEL=openrouter/anthropic/claude-3.5-sonnet # ⚠️ Overridden by config.json
⚠️ config.json agents.defaults.model takes priority over NANOBOT_MODEL env var.
Always edit config.json for model changes:

bash
sed -i 's|"model": ".*"|"model": "openrouter/anthropic/claude-3.5-sonnet"|' ~/.nanobot/config.json
Key Defaults
text
Dispatcher model:        claude-3.5-sonnet (from config.json)
max_tool_iterations:     50 (from config.json)
memory_window:           100 (from config.json)
MAX_TOOL_OUTPUT_CHARS:   4000
MAX_CONTEXT_MESSAGES:    40
subagent MAX_CONCURRENT: 8
subagent max_iterations: 15
progress interval:       every 3 tool calls
health port:             18791 (/health minimal, /status full)
Service Management
bash
sudo systemctl start nanobot
sudo systemctl stop nanobot
sudo systemctl restart nanobot
sudo systemctl status nanobot
sudo journalctl -u nanobot -f                          # Live logs
sudo journalctl -u nanobot --since "5 min ago" --no-pager
Health Endpoints
bash
curl -s localhost:18791/health    # Minimal: {"status":"healthy","uptime":"..."}
curl -s localhost:18791/status    # Full: subsystems, tools, lanes, channels, memory
12. Wiring Diagram
text
                         ┌──────────────┐
    Telegram ──────────► │  MessageBus  │ ◄─── (future: Discord, Slack...)
     /start /reset       │  bus/queue   │
     /stop /workers      │              │
     /help               │  Lanes:      │
                         │  system(0)   │ ← worker results (highest priority)
                         │  session(10) │ ← user messages (serialized per-chat)
                         │  background  │ ← low-priority
                         └──────┬───────┘
                                │ consume_inbound()
                         ┌──────▼───────┐
                         │  AgentLoop   │
                         │  DISPATCHER  │ ← claude-3.5-sonnet (from config.json)
                         │              │
                         │  spawn() →   │──── break loop immediately
                         │  "On it! ⏳" │──── guaranteed dispatch message
                         │  done in 1   │
                         │  iteration   │
                         └──────┬───────┘
                                │ finally: release_session() ← CRITICAL
                                │
              ┌─────────────────┼──────────────────┐
              │                 │                   │
     ┌────────▼──────┐  ┌──────▼────────┐   ┌─────▼───────┐
     │ SubagentMgr   │  │ Metacognition │   │ YieldManager│
     │               │  │ token/time/   │──►│ escalates   │
     │ Workers (≤8)  │  │ cost monitor  │   │ to human    │
     │               │  └───────────────┘   └─────────────┘
     │ Uses ROUTER:  │
     │ haiku←simple  │
     │ kimi←moderate │
     │ opus←complex+ │  ← COMPLEX now goes to opus (fixed)
     │               │
     │ 7 tools only  │
     │ (no message,  │
     │  spawn, cron) │
     │               │
     │ Progress →    │  ← every 3 tool calls → OutboundMessage → user
     │ Reports model │  ← "(model: claude-opus-4.5)" in results
     │ Results →     │
     │ system lane → │
     │ summarize →   │
     │ user          │
     │               │
     │ /stop cancels │
     │ /workers lists│
     └───────────────┘

     Tools (13 — dispatcher):
     read_file  write_file  edit_file  list_dir
     exec       web_search  web_fetch  message
     spawn      cron
     speculative_branch  validate  plan

     Tools (7 — workers):
     read_file  write_file  edit_file  list_dir
     exec       web_search  web_fetch
13. Log Lines Reference
Boot
text
💾 Checkpoint store loaded
🤚 Yield protocol loaded
🧠 Metacognition loaded
📝 Shared working memory loaded
🔀 Cost-aware router loaded
🤖 Sub-agent manager loaded
🔀 Speculative brancher loaded
🛡️ Adversarial validator loaded
📋 Planner loaded / Plan executor loaded
💾 Semantic cache loaded
Wired router → subagent manager
📦 Total tools registered: 13 — [...]
Agent loop started
Telegram bot @tuxthe_bot connected
Delegation Flow (what you WANT to see)
text
📩 Picked up: telegram:123 — Build me a REST API...
🔄 Iteration 1/50
🤖 Calling openrouter/anthropic/claude-3.5-sonnet (N msgs, ~X chars)
📨 LLM responded in X.Xs — has_tools: true
🔧 Tool call: spawn({"task": "..."})
   Spawned subagent [abc123]: task label
🚀 Spawn detected — breaking loop (dispatcher done)
📤 Response sent to telegram:123
Worker Processing (background)
text
🔀 Worker router: COMPLEX → openrouter/anthropic/claude-opus-4.5 (reason)
Subagent [abc123] executing: write_file ...
Subagent [abc123] executing: write_file ...
Subagent [abc123] executing: exec ...
  → 📝 Worker [abc123] — Build REST API — Step 3: exec (iteration 1/15)  ← progress to user
Subagent [abc123] executing: write_file ...
Subagent [abc123] executing: write_file ...
Subagent [abc123] executing: exec ...
  → ⚙️ Worker [abc123] — Build REST API — Step 6: exec (iteration 2/15)  ← progress to user
Subagent [abc123] completed successfully
Subagent [abc123] announced result to telegram:123 (model: claude-opus-4.5)
Processing system message from subagent
📤 Response sent to telegram:123                    ← user gets summary with model info
What you DON'T want to see
text
🔄 Iteration 1/50
📨 LLM responded — has_tools: False                 ← dispatcher answered in text only!
✅ Done after 1 iterations, 0 tool calls            ← should have spawned instead
or:

text
🔧 Tool call: write_file(...)    ← dispatcher doing work itself!
🔧 Tool call: write_file(...)    ← should have spawned instead
Live Monitoring Commands
bash
# Full flow monitoring
sudo journalctl -u nanobot -f | grep -E "🔧|spawn|🚀|Subagent|📤|🤖|🔀|Worker router|has_tools|Picked up|Iteration|completed|announce|system message"

# Quick check
sudo journalctl -u nanobot -f | grep -E "🔧|🚀|📤|🤖|🔀"

# Everything (verbose)
sudo journalctl -u nanobot -f

# Everything minus noise
sudo journalctl -u nanobot -f | grep -v "DEBUG.*heartbeat\|DEBUG.*health\|DEBUG.*cron"
Warnings
text
⚠️ unavailable: ...           → subsystem init failed
⚠️ Wiring issue: ...          → cross-reference failed
🧠 Metacognition: ESCALATE    → yielding to human
HTML parse failed, falling back → Telegram formatting issue (harmless)
ConnectError: name resolution  → DNS issue (see Section 16)
14. Common Debugging
Problem	Diagnosis	Fix
Bot stops after 1 message	Session lane locked	grep "release_session" loop.py — must be in finally
Bot does work inline (no spawn)	Delegation rules issue	Check _get_identity() has MANAGER/DELEGATE + anti-hallucination rules. Check bootstrap files. Wipe sessions.
Bot writes "dispatched" text without calling spawn()	Model hallucinating delegation	Anti-hallucination rules in _get_identity(). Switch to reliable tool-calling model (sonnet).
Bot spawns but keeps going	Spawn break missing	grep "Spawn detected" loop.py — must break after spawn
No dispatch message to user	final_content empty after spawn	Spawn break guarantees message (see section 3)
Workers use wrong model	Router not wired or downgrade too aggressive	grep "subagent_mgr.router" loop.py. Check router downgrade (should be > COMPLEX, not > SIMPLE)
Workers always use kimi	Router keywords too conservative	Check _COMPLEX_KEYWORDS weights. "build" should be weight 2, not 1. Test with router script.
Worker completes but no report	DNS failure or _announce_result crash	Check journalctl for ConnectError. Check _announce_result exception handling.
No progress updates	_send_progress not wired or tool_counter missing	grep "tool_counter" subagent.py. grep "_send_progress" subagent.py.
/stop says unavailable	Agent not wired to channels	grep "set_agent_loop" commands.py
Subsystem false in /health	Constructor mismatch	python3 -c "import inspect; from nanobot.agent.X import Y; print(inspect.signature(Y.init))"
Duplicate run()	Shadows real one	grep -c "async def run" loop.py — must be 1
Crash loop on start	Check traceback	sudo journalctl -u nanobot --since "1 min ago" | grep Traceback
40+ messages on fresh chat	Stale sessions or bloated memory/skills	rm -f ~/.nanobot/sessions_v2/*.json. Trim MEMORY.md.
Model not changing	config.json overrides env var	Edit ~/.nanobot/config.json, not just env var
Bootstrap files contradict	Old files say "do it yourself"	Rewrite AGENTS.md/SOUL.md to reinforce delegation
DNS failures (WSL2)	WSL2 auto-generated resolv.conf	See Section 16
15. File Edit Reference
Task	File(s)	Notes
Change dispatcher model	~/.nanobot/config.json	★ agents.defaults.model
Change delegation behavior	agent/context.py:_get_identity()	★ Hardcoded, most impactful
Change bootstrap personality	~/.nanobot/workspace/{AGENTS,SOUL,USER}.md	Must reinforce delegation
Add bootstrap file	~/.nanobot/workspace/X.md	Auto-loaded if in BOOTSTRAP_FILES list
Spawn break behavior	agent/loop.py (after tool execution)	"spawn" in tools_used → break
Spawn dispatch message	agent/loop.py (spawn break block)	Guaranteed "On it!" message
Add new tool	agent/tools/new.py + loop.py:_register_default_tools()	Extend Tool
Add subsystem tool	agent/tools/new.py + loop.py:_register_subsystem_tools()	try/except
Change router tiers	agent/router.py:_default_tiers()	Models + costs
Change router keywords	agent/router.py:_COMPLEX_KEYWORDS etc.	Weighted scoring
Change router downgrade	agent/router.py line ~190	Currently > COMPLEX only
Give workers a tool	agent/subagent.py:_run_subagent()	Add to worker ToolRegistry
Worker pool cap	agent/subagent.py:MAX_CONCURRENT	Default 8
Worker iterations	agent/subagent.py:max_iterations	Default 15
Worker model reporting	agent/subagent.py:_announce_result()	Includes model name
Worker progress interval	agent/subagent.py:_run_subagent()	tool_counter % 3
Worker progress format	agent/subagent.py:_send_progress()	Emoji + step info
Cancel workers	agent/subagent.py:cancel_all() / cancel_one()	Called by /stop
Wire /stop to channels	channels/manager.py:set_agent_loop()	Called in cli/commands.py
Add Telegram command	channels/telegram.py	BOT_COMMANDS + handler + method
Adjust yield thresholds	agent/metacognition.py	Budget remaining %
Adjust token budget	loop.py:_init_metacognition()	token_limit=
Adjust tool output limit	agent/context.py	MAX_TOOL_OUTPUT_CHARS
Adjust history compression	agent/context.py	MAX_CONTEXT_MESSAGES
Add new channel	channels/new.py + channels/manager.py	Extend BaseChannel
Session persistence	~/.nanobot/sessions_v2/	JSON files
Memory consolidation	loop.py:_consolidate_memory()	LLM-based
16. WSL2-Specific Fixes
DNS Resolution
WSL2 auto-generates /etc/resolv.conf which can cause intermittent DNS failures
(especially with Tailscale). Fix:

bash
# /etc/wsl.conf
[boot]
systemd=true

[network]
generateResolvConf = false
bash
# /etc/resolv.conf (manually created)
nameserver 8.8.8.8
nameserver 1.1.1.1
After editing, restart WSL from PowerShell: wsl --shutdown

Systemd Required
Nanobot runs as a systemd service. WSL2 must have systemd=true in /etc/wsl.conf.
Without it, systemctl commands fail with "System has not been booted with systemd".

17. Session Cleanup Commands
bash
# Wipe conversations (bot forgets all chats)
rm -f ~/.nanobot/sessions_v2/*.json

# Wipe checkpoints
rm -f ~/.nanobot/checkpoints/*.json

# Wipe long-term memory
rm -f ~/.nanobot/workspace/memory/MEMORY.md
rm -f ~/.nanobot/workspace/memory/HISTORY.md

# Wipe shared memory + cache
rm -f ~/.nanobot/workspace/memory/shared_memory.json
rm -f ~/.nanobot/workspace/memory/semantic_cache.json

# Full nuclear wipe
rm -rf ~/.nanobot/sessions_v2/* ~/.nanobot/checkpoints/*
rm -f ~/.nanobot/workspace/memory/*.md ~/.nanobot/workspace/memory/*.json

# Always restart after wiping
sudo systemctl restart nanobot
18. Quick Health Check
bash
curl -s localhost:18791/health | python3 -c "
import sys, json; h = json.load(sys.stdin)
print(f'Status: {h.get(\"status\")} | Uptime: {h.get(\"uptime\")}')
"

# Full status
curl -s localhost:18791/status
Full Diagnostic
bash
# Is it running?
sudo systemctl status nanobot | head -5

# Subsystems OK?
curl -s localhost:18791/status | grep -A 20 "Subsystems"

# Critical checks
echo "=== Critical ==="
count=$(grep -c "async def run(self)" ~/nanobot/nanobot/agent/loop.py)
[ "$count" -eq 1 ] && echo "✅ 1 run()" || echo "❌ $count run()!"
grep -q "release_session" ~/nanobot/nanobot/agent/loop.py && echo "✅ release_session" || echo "❌ MISSING"
grep -q "Spawn detected" ~/nanobot/nanobot/agent/loop.py && echo "✅ spawn break" || echo "❌ MISSING"
grep -q "MANAGER" ~/nanobot/nanobot/agent/context.py && echo "✅ delegation rules" || echo "❌ MISSING"
grep -q "TOOL CALLS ARE REQUIRED" ~/nanobot/nanobot/agent/context.py && echo "✅ anti-hallucination" || echo "❌ MISSING"
grep -q "subagent_mgr.router" ~/nanobot/nanobot/agent/loop.py && echo "✅ router→workers" || echo "❌ MISSING"
grep -q "set_agent_loop" ~/nanobot/nanobot/cli/commands.py && echo "✅ /stop wired" || echo "❌ MISSING"
grep -q "cancel_all" ~/nanobot/nanobot/agent/subagent.py && echo "✅ cancel_all" || echo "❌ MISSING"
grep -q "short_model" ~/nanobot/nanobot/agent/subagent.py && echo "✅ model reporting" || echo "❌ MISSING"
grep -q "_send_progress" ~/nanobot/nanobot/agent/subagent.py && echo "✅ progress reporting" || echo "❌ MISSING"
grep -q "tool_counter" ~/nanobot/nanobot/agent/subagent.py && echo "✅ tool counter" || echo "❌ MISSING"
grep -q "TaskComplexity.COMPLEX" ~/nanobot/nanobot/agent/router.py && echo "✅ router downgrade fix" || echo "❌ MISSING"

# Model check
echo "=== Model ==="
grep '"model"' ~/.nanobot/config.json
19. Upgrade Patterns
Adding a new subsystem
text
1. Create agent/new_subsystem.py
2. Add _init_new_subsystem() to loop.py (try/except)
3. Wire in _wire_subsystems() if needed
4. Add to subsystem_status property
5. If tool: create agent/tools/new_tool.py + register
Adding a Telegram command
text
1. Add BotCommand("cmd", "description") to BOT_COMMANDS list
2. Add self._app.add_handler(CommandHandler("cmd", self._on_cmd))
3. Add async def _on_cmd(self, update, context) method
Modifying loop.py safely
text
⚠️ Most critical file. Rules:
1. ALWAYS backup: cp loop.py loop.py.bak
2. ALWAYS verify: python -c "from nanobot.agent.loop import AgentLoop; print('OK')"
3. NEVER regex inject into function calls
4. Use exact string matching (content.replace)
5. After editing verify:
   - grep -c "async def run(self)" → exactly 1
   - grep "release_session" → in finally block
   - grep "Spawn detected" → after tool execution
20. Known Gaps
⚠️ bus.subscribe() not implemented for shared memory (progress goes direct to Telegram instead)
⚠️ _wire_subsystems() duplicated ~3x in loop.py (harmless but messy)
⚠️ SemanticCache initialized but not checked before LLM calls
⚠️ max_iterations is 50 from config.json (schema default is 20)
⚠️ Health /health is minimal — use /status for full info
⚠️ _process_system_message gives LLM tools — can cause extra tool calls during summary instead of just formatting (should be tool-free)
⚠️ config.json overrides env vars for model — not obvious, caused confusion
⚠️ context.build_messages may produce many messages even on fresh sessions due to bootstrap files + memory + skills XML
21. Feature Manifest
Layer 0: Infrastructure
✅ Lane-aware message queue (system/background/session)
✅ Session serialization + release_session (finally block)
✅ WAL crash recovery
✅ Checkpoint store
✅ Multi-transport (Telegram + stubs)
✅ WSL2 DNS fix (static resolv.conf)
Layer 1: Agent Core
✅ Dispatcher pattern (spawn + break + guaranteed message)
✅ Anti-hallucination rules (tool calls required, not text)
✅ Sub-agent spawning with cancel_all/cancel_one
✅ Sub-agent pool cap (8)
✅ Sub-agent steer injection
✅ Sub-agent progress streaming (every 3 tool calls → Telegram)
✅ Worker model reporting in completion announcements
✅ CRDT shared memory
✅ Telegram commands: /stop /workers /reset /help
Layer 2: Planning
✅ Task decomposition (DAG)
✅ Dependency-aware scheduler
✅ Parallel execution + dynamic replanning
Layer 3: Metacognition
✅ Progress monitor + resource accountant
✅ Strategy selector (continue/pivot/escalate/abort)
✅ Auto-yield on stuck/budget
Advanced Patterns
✅ Cost-aware routing (workers use router, dispatcher uses config model)
✅ Router downgrade fix (only EXPERT downgrades, COMPLEX stays COMPLEX → opus)
✅ Expanded router keywords (build, create, refactor, deploy, etc.)
✅ Speculative branching, adversarial validation
✅ Semantic memoization (initialized, not actively checked)
Yield Protocol
✅ Decision required, low confidence, budget exceeded, stuck detection
✅ Attention priority levels (P0-P3)
22. Changes Log
2025-02-14 Session 3
Router downgrade fix — Changed > TaskComplexity.SIMPLE to > TaskComplexity.COMPLEX in router.py. COMPLEX tasks now correctly route to opus instead of falling back to kimi.
Spawn break added — loop.py now breaks immediately after spawn tool call, preventing dispatcher from continuing work.
Guaranteed dispatch message — Spawn break ensures user always sees "On it! Dispatched a worker. ⏳" even if LLM returns empty content.
Anti-hallucination rules — Added to _get_identity() in context.py. Explicitly states tool_calls are required, text descriptions are not delegation.
Worker model reporting — _announce_result() now includes short model name (e.g. "model: claude-opus-4.5") in completion status.
Dispatcher model changed — From kimi-k2.5 to claude-3.5-sonnet in config.json. kimi was unreliable at tool calling.
Config priority documented — config.json overrides env vars for model selection.
WSL2 DNS fixed — Static resolv.conf (8.8.8.8, 1.1.1.1) instead of Tailscale auto-generated DNS.
Brave API key configured — Set in systemd override for web_search tool.
Memory trimmed — MEMORY.md and HISTORY.md cleaned of stale project details.
Worker progress reporting — Workers now send live progress to Telegram every 3 tool calls via _send_progress(). Shows emoji + tool name + step count + iteration. Best-effort (won't crash worker).
Router keywords expanded — Added "build"(2), "create"(2), "refactor"(2), "migrate"(2), "deploy"(2), "write.*app/api/..."(2), "test"(1), "auth"(1), "database"(1), "endpoint"(1). "build a REST API with auth" now correctly classifies as COMPLEX → opus.
