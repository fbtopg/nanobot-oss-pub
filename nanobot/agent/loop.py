"""
Agent Loop — Phase 4: Collaboration
Implements: All tools, sub-agents, shared memory, metacognition,
            cost-aware routing, adversarial validation, speculative branching,
            yield protocol, attention management.
Aligned with SYSTEM_MANIFEST.md
"""
import asyncio
import json
import time
import pathlib
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field
from loguru import logger
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.agent.tools.base import Tool
from nanobot.providers.base import LLMResponse, ToolCallRequest
from nanobot.bus.events import InboundMessage, OutboundMessage
from nanobot.bus.queue import MessageBus


class SessionStore:
    """File-based session persistence — survives restarts."""

    def __init__(self, base_dir: str):
        self.base_dir = pathlib.Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _session_path(self, session_key: str) -> pathlib.Path:
        safe_key = session_key.replace(":", "_").replace("/", "_")
        return self.base_dir / f"{safe_key}.json"

    def load(self, session_key: str, window: int = 100) -> List[Dict[str, Any]]:
        path = self._session_path(session_key)
        if not path.exists():
            return []
        try:
            with open(path, "r") as f:
                history = json.load(f)
            return history[-window:]
        except Exception as e:
            logger.warning(f"Failed to load session {session_key}: {e}")
            return []

    def save(self, session_key: str, history: List[Dict[str, Any]]):
        path = self._session_path(session_key)
        try:
            with open(path, "w") as f:
                json.dump(history, f, indent=2, default=str)
        except Exception as e:
            logger.warning(f"Failed to save session {session_key}: {e}")

    def clear(self, session_key: str):
        path = self._session_path(session_key)
        if path.exists():
            path.unlink()


class AgentLoop:
    def __init__(
        self,
        bus: MessageBus,
        provider: Any,
        workspace: str,
        model: str = None,
        max_iterations: int = 10,
        memory_window: int = 20,
        brave_api_key: str = None,
        exec_config: Any = None,
        restrict_to_workspace: bool = True,
        cron_service: Any = None,
        session_manager: Any = None,
        **kwargs,
    ):
        self.bus = bus
        self.provider = provider
        self.workspace = workspace
        self.model = model
        self.max_iterations = max_iterations
        self.memory_window = memory_window
        self.brave_api_key = brave_api_key
        self.exec_config = exec_config
        self.restrict_to_workspace = restrict_to_workspace
        self.cron_service = cron_service
        self.session_manager = session_manager
        self.tools = ToolRegistry()
        self._running = False
        self._processing = False
        self._history: List[Dict[str, Any]] = []
        self._system_prompt = self._build_system_prompt()
        sessions_dir = str(pathlib.Path(workspace).parent / "sessions_v2")
        self.sessions = SessionStore(sessions_dir)
        self._meta = self._init_metacognition()
        self._shared_memory = self._init_shared_memory()
        self._router = self._init_router()
        self._yield_protocol = self._init_yield_protocol()
        self._subagent_manager = self._init_subagent_manager()
        self._brancher = self._init_brancher()
        self._validator = self._init_validator()
        self._queue_mode = "collect"
        self._pending_steer: Optional[str] = None
        self._tasks_completed = 0
        self._tasks_failed = 0
        self._total_tokens = 0
        self._tool_calls = 0
        self._human_yields = 0
        self._register_all_tools()

    def _init_metacognition(self):
        try:
            from nanobot.agent.metacognition import MetaCognitionLoop
            monitor = MetaCognitionLoop(token_limit=500000, time_limit_seconds=300.0)
            logger.info("🧠 Metacognition loaded")
            return monitor
        except Exception as e:
            logger.debug(f"Metacognition not available: {e}")
            return None

    def _init_shared_memory(self):
        try:
            from nanobot.agent.shared_memory import SharedWorkingMemory
            persist_path = pathlib.Path(self.workspace) / "memory" / "shared_memory.json"
            mem = SharedWorkingMemory(persist_path=persist_path)
            logger.info("📝 Shared working memory loaded")
            return mem
        except Exception as e:
            logger.debug(f"Shared memory not available: {e}")
            return None

    def _init_router(self):
        try:
            from nanobot.agent.router import CostAwareRouter
            router = CostAwareRouter()
            logger.info("🔀 Cost-aware router loaded")
            return router
        except Exception as e:
            logger.debug(f"Router not available: {e}")
            return None

    def _init_yield_protocol(self):
        try:
            from nanobot.agent.yield_protocol import YieldManager, AttentionManager
            ym = YieldManager()
            am = AttentionManager()
            logger.info("🤚 Yield protocol loaded")
            return {"yield_manager": ym, "attention_manager": am}
        except Exception as e:
            logger.debug(f"Yield protocol not available: {e}")
            return None

    def _init_subagent_manager(self):
        try:
            from nanobot.agent.subagent import SubagentManager
            mgr = SubagentManager(
                provider=self.provider,
                workspace=pathlib.Path(self.workspace),
                bus=self.bus,
                model=self.model,
                brave_api_key=self.brave_api_key,
                exec_config=self.exec_config,
                restrict_to_workspace=self.restrict_to_workspace,
            )
            logger.info("🤖 Sub-agent manager loaded")
            return mgr
        except Exception as e:
            logger.debug(f"Sub-agent manager not available: {e}")
            return None

    def _init_brancher(self):
        try:
            from nanobot.agent.speculative import SpeculativeBrancher
            brancher = SpeculativeBrancher(
                provider=self.provider,
                model=self.model,
                workspace=pathlib.Path(self.workspace),
            )
            logger.info("🔀 Speculative brancher loaded")
            return brancher
        except Exception as e:
            logger.debug(f"Speculative brancher not available: {e}")
            return None

    def _init_validator(self):
        try:
            from nanobot.agent.validator import AdversarialValidator
            validator = AdversarialValidator(provider=self.provider, model=self.model)
            logger.info("🛡️ Adversarial validator loaded")
            return validator
        except Exception as e:
            logger.debug(f"Adversarial validator not available: {e}")
            return None

    def _build_system_prompt(self) -> str:
        parts = []
        for filename in ["SOUL.md", "AGENTS.md"]:
            path = pathlib.Path(self.workspace) / filename
            if path.exists():
                parts.append(path.read_text().strip())
        user_path = pathlib.Path(self.workspace) / "USER.md"
        if user_path.exists():
            parts.append(f"## User Context\n{user_path.read_text().strip()}")
        memory_path = pathlib.Path(self.workspace) / "memory" / "MEMORY.md"
        if memory_path.exists():
            parts.append(f"## Persistent Memory\n{memory_path.read_text().strip()}")
        parts.append("""
## Operational Capabilities
You are a persistent agent with tools. You can:
- Read, write, and edit files in the workspace
- Execute shell commands safely
- Search the web and fetch pages
- Spawn sub-agents for background tasks
- Schedule recurring tasks via cron
- Compare options via speculative branching
- Validate code/plans via adversarial review
- Remember information across conversations
- Yield to the human when uncertain

Use tools proactively. Be concise but thorough.
For comparisons, use speculative_branch.
Before finalizing complex logic, use validate.
""")
        if parts:
            system = "\n\n---\n\n".join(parts)
            logger.info(f"System prompt loaded ({len(system)} chars)")
            return system
        return "You are a helpful AI assistant."

    def _register_all_tools(self) -> None:
        workspace_path = pathlib.Path(self.workspace)
        try:
            from nanobot.agent.tools.filesystem import ReadFileTool, WriteFileTool, EditFileTool, ListDirTool
            allowed_dir = workspace_path if self.restrict_to_workspace else None
            self.tools.register(ReadFileTool(allowed_dir=allowed_dir))
            self.tools.register(WriteFileTool(allowed_dir=allowed_dir))
            self.tools.register(EditFileTool(allowed_dir=allowed_dir))
            self.tools.register(ListDirTool(allowed_dir=allowed_dir))
            logger.info("📁 Filesystem tools registered")
        except Exception as e:
            logger.warning(f"Could not register filesystem tools: {e}")
        try:
            from nanobot.agent.tools.shell import ExecTool
            exec_timeout = 60
            if self.exec_config and hasattr(self.exec_config, 'timeout'):
                exec_timeout = self.exec_config.timeout
            self.tools.register(ExecTool(
                timeout=exec_timeout,
                working_dir=str(workspace_path),
                restrict_to_workspace=self.restrict_to_workspace,
            ))
            logger.info("🖥️ Shell exec tool registered")
        except Exception as e:
            logger.warning(f"Could not register exec tool: {e}")
        try:
            from nanobot.agent.tools.web import WebFetchTool, WebSearchTool
            self.tools.register(WebFetchTool())
            if self.brave_api_key:
                self.tools.register(WebSearchTool(api_key=self.brave_api_key))
                logger.info("🌐 Web search + fetch tools registered")
            else:
                logger.info("🌐 Web fetch tool registered (no search API key)")
        except Exception as e:
            logger.warning(f"Could not register web tools: {e}")
        try:
            if self.cron_service:
                from nanobot.agent.tools.cron import CronTool
                self.tools.register(CronTool(self.cron_service))
                logger.info("⏰ Cron tool registered")
        except Exception as e:
            logger.warning(f"Could not register cron tool: {e}")
        try:
            from nanobot.agent.tools.message import MessageTool
            self.tools.register(MessageTool(self.bus))
            logger.info("💬 Message tool registered")
        except Exception as e:
            logger.warning(f"Could not register message tool: {e}")
        try:
            if self._subagent_manager:
                from nanobot.agent.tools.spawn import SpawnTool
                self.tools.register(SpawnTool(self._subagent_manager))
                logger.info("🤖 Spawn tool registered")
        except Exception as e:
            logger.warning(f"Could not register spawn tool: {e}")
        try:
            if self._brancher:
                from nanobot.agent.tools.speculative_tool import SpeculativeTool
                self.tools.register(SpeculativeTool(self._brancher))
                logger.info("🔀 Speculative branching tool registered")
        except Exception as e:
            logger.warning(f"Could not register speculative tool: {e}")
        try:
            if self._validator:
                from nanobot.agent.tools.validate_tool import ValidateTool
                self.tools.register(ValidateTool(self._validator))
                logger.info("🛡️ Adversarial validation tool registered")
        except Exception as e:
            logger.warning(f"Could not register validation tool: {e}")
        logger.info(f"📦 Total tools registered: {len(self.tools)} — {self.tools.tool_names}")

    def _get_tool_definitions(self) -> Optional[List[Dict[str, Any]]]:
        try:
            defs = self.tools.get_definitions()
            return defs if defs else None
        except Exception as e:
            logger.debug(f"No tools available: {e}")
            return None

    def _should_yield(self, iteration: int, error_count: int) -> bool:
        if self._pending_steer:
            return True
        if iteration >= self.max_iterations:
            logger.warning(f"Hit max iterations ({self.max_iterations})")
            return True
        if error_count >= 3:
            logger.warning(f"Too many consecutive errors ({error_count})")
            return True
        if self._meta:
            try:
                ok, strategy, reason = self._meta.should_continue()
                if not ok:
                    logger.warning(f"🧠 Metacognition: {strategy} — {reason}")
                    return True
            except Exception:
                pass
        return False

    def _select_model(self, message: str) -> str:
        if self._router:
            try:
                decision = self._router.route(message)
                if decision and decision.model:
                    logger.info(f"🔀 Router → {decision.model} ({decision.reason})")
                    return decision.model
            except Exception as e:
                logger.debug(f"Router failed: {e}")
        logger.info(f"🔀 Using default → {self.model}")
        return self.model

    async def process_direct(self, *args, **kwargs) -> str:
        raw_msg = args[0] if args else kwargs.get("message", "Ping")
        session_key = kwargs.get("session_key", "cli:default")
        channel = kwargs.get("channel", "cli")
        logger.info(f"📩 [{session_key}] Received: {raw_msg}")
        self._processing = True
        start_time = time.time()
        self._set_tool_context(channel, session_key)
        history = self.sessions.load(session_key, self.memory_window)
        if not history or history[0].get("role") != "system":
            history.insert(0, {"role": "system", "content": self._system_prompt})
        history.append({"role": "user", "content": raw_msg})
        if len(history) > self.memory_window + 1:
            history = [history[0]] + history[-(self.memory_window):]
        model = self._select_model(raw_msg)
        if self._meta:
            try:
                self._meta.start_task()
            except Exception:
                pass
        iteration = 0
        error_count = 0
        while not self._should_yield(iteration, error_count):
            iteration += 1
            logger.debug(f"[{session_key}] Iteration {iteration}/{self.max_iterations}")
            try:
                tool_defs = self._get_tool_definitions()
                response: LLMResponse = await self.provider.chat(
                    messages=history, tools=tool_defs, model=model,
                )
                if response.finish_reason == "error":
                    error_count += 1
                    logger.error(f"Provider error: {response.content}")
                    await asyncio.sleep(1)
                    continue
                tokens_used = response.usage.get("total_tokens", 0)
                self._total_tokens += tokens_used
                if response.usage:
                    logger.debug(f"Tokens: {response.usage}")
                if self._meta:
                    try:
                        self._meta.on_iteration(
                            approach=f"iteration_{iteration}",
                            output=response.content or "",
                            usage={"tokens": tokens_used},
                        )
                    except Exception:
                        pass
                if response.reasoning_content:
                    logger.debug(f"🧠 Reasoning: {response.reasoning_content[:200]}...")
                if self._pending_steer:
                    steer_msg = self._pending_steer
                    self._pending_steer = None
                    history.append({"role": "user", "content": f"[STEER] {steer_msg}"})
                    continue
                if response.has_tool_calls:
                    assistant_msg = {
                        "role": "assistant",
                        "content": response.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments)
                                        if isinstance(tc.arguments, dict)
                                        else tc.arguments,
                                },
                            }
                            for tc in response.tool_calls
                        ],
                    }
                    history.append(assistant_msg)
                    for tc in response.tool_calls:
                        logger.info(f"🔧 [{session_key}] Tool: {tc.name}({json.dumps(tc.arguments)[:100]}...)")
                        tool_result = await self._execute_tool(tc)
                        history.append({
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": tool_result,
                        })
                        self._tool_calls += 1
                        if self._shared_memory:
                            try:
                                self._shared_memory.write(
                                    key=f"tool:{tc.name}:{tc.id}",
                                    value=tool_result[:500],
                                    entry_type="result",
                                    author="main_agent",
                                )
                            except Exception:
                                pass
                    error_count = 0
                    continue
                else:
                    answer = response.content or "(empty response)"
                    history.append({"role": "assistant", "content": answer})
                    self.sessions.save(session_key, history)
                    elapsed = time.time() - start_time
                    self._tasks_completed += 1
                    logger.info(f"✅ [{session_key}] Done in {elapsed:.2f}s, {iteration} iters, {tokens_used} tokens")
                    self._processing = False
                    return answer
            except Exception as e:
                error_count += 1
                logger.error(f"LLM call failed (attempt {error_count}): {e}")
                await asyncio.sleep(1)
        self._human_yields += 1
        self._tasks_failed += 1
        yield_msg = self._build_yield_message(iteration, error_count, history)
        history.append({"role": "assistant", "content": yield_msg})
        self.sessions.save(session_key, history)
        self._processing = False
        return yield_msg

    def _build_yield_message(self, iteration: int, error_count: int, history: list) -> str:
        if self._yield_protocol:
            try:
                ym = self._yield_protocol["yield_manager"]
                from nanobot.agent.yield_protocol import YieldReason, NotificationPriority
                yield_id = ym.create_yield(
                    reason=YieldReason.STUCK,
                    decision_needed=f"Agent stopped after {iteration} iterations. How should I proceed?",
                    options=[
                        {"option": "Continue with different approach", "tradeoff": "May take more tokens/time"},
                        {"option": "Provide more specific guidance", "tradeoff": "Requires your input"},
                        {"option": "Abort task", "tradeoff": "Work so far is saved in session"},
                    ],
                    recommendation="Provide more specific guidance",
                    work_completed=f"Completed {iteration} iterations, {self._tool_calls} tool calls",
                )
                formatted = ym.format_yield_message(yield_id)
                if formatted:
                    return formatted
            except Exception as e:
                logger.debug(f"Yield protocol failed: {e}")
        return (
            f"⚠️ I've reached my processing limit "
            f"({self.max_iterations} iterations or repeated errors).\n\n"
            f"This is a 'Yield to Human' moment — I need your guidance to continue."
        )

    def _set_tool_context(self, channel: str, session_key: str):
        chat_id = session_key.split(":")[-1] if ":" in session_key else session_key
        for name in self.tools.tool_names:
            tool = self.tools.get(name)
            if hasattr(tool, 'set_context'):
                try:
                    tool.set_context(channel=channel, chat_id=chat_id)
                except Exception:
                    pass

    async def _execute_tool(self, tool_call: ToolCallRequest) -> str:
        try:
            args = tool_call.arguments
            if isinstance(args, str):
                args = json.loads(args)
            result = await self.tools.execute(tool_call.name, args)
            return str(result)
        except Exception as e:
            logger.error(f"Tool '{tool_call.name}' failed: {e}")
            return f"Tool '{tool_call.name}' failed: {e}"

    def steer(self, message: str):
        self._pending_steer = message
        logger.info(f"🔄 Steer: {message[:50]}...")

    def interrupt(self):
        self._processing = False
        self._pending_steer = None
        logger.info("⛔ Interrupt")

    async def run(self) -> None:
        self._running = True
        logger.info("✅ Agent loop running")
        logger.info(
            f"📦 Tools: {self.tools.tool_names} | "
            f"🧠 Meta: {'✓' if self._meta else '✗'} | "
            f"🔀 Router: {'✓' if self._router else '✗'} | "
            f"🤖 SubAgents: {'✓' if self._subagent_manager else '✗'} | "
            f"📝 SharedMem: {'✓' if self._shared_memory else '✗'} | "
            f"🤚 Yield: {'✓' if self._yield_protocol else '✗'} | "
            f"🔀 Brancher: {'✓' if self._brancher else '✗'} | "
            f"🛡️ Validator: {'✓' if self._validator else '✗'}"
        )
        while self._running:
            try:
                msg = await self.bus.consume_inbound()
                if msg:
                    logger.info(f"📩 Bus message from {msg.channel}:{msg.chat_id}")
                    response = await self.process_direct(
                        msg.content,
                        session_key=msg.session_key,
                        channel=msg.channel,
                    )
                    await self.bus.publish_outbound(OutboundMessage(
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        content=response,
                    ))
            except asyncio.CancelledError:
                logger.info("🛑 Shutting down — draining queue...")
                await self._drain_queue()
                break
            except Exception as e:
                logger.error(f"Agent loop error: {e}")
                await asyncio.sleep(1)
        logger.info(
            f"Agent stopped | ✅ {self._tasks_completed} done, "
            f"❌ {self._tasks_failed} failed, 🔧 {self._tool_calls} tools, "
            f"🤚 {self._human_yields} yields, 💬 {self._total_tokens} tokens"
        )

    async def _drain_queue(self) -> None:
        drained = 0
        while self.bus.inbound_size > 0:
            try:
                msg = await asyncio.wait_for(self.bus.consume_inbound(), timeout=5.0)
                if msg:
                    response = await self.process_direct(
                        msg.content, session_key=msg.session_key, channel=msg.channel,
                    )
                    await self.bus.publish_outbound(OutboundMessage(
                        channel=msg.channel, chat_id=msg.chat_id, content=response,
                    ))
                    drained += 1
            except (asyncio.TimeoutError, Exception):
                break
        if drained:
            logger.info(f"🧹 Drained {drained} messages before shutdown")

    async def start(self) -> None:
        self._running = True
        logger.info("✅ Agent loop started")

    def stop(self) -> None:
        self._running = False
        logger.info("Agent loop stopping")
