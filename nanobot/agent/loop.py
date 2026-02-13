"""Agent loop: the core processing engine."""

import asyncio
import json
from pathlib import Path
from typing import Any

from loguru import logger

from nanobot.bus.events import InboundMessage, OutboundMessage
from nanobot.bus.queue import MessageBus
from nanobot.providers.base import LLMProvider
from nanobot.agent.context import ContextBuilder
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.agent.tools.filesystem import ReadFileTool, WriteFileTool, EditFileTool, ListDirTool
from nanobot.agent.tools.shell import ExecTool
from nanobot.agent.tools.web import WebSearchTool, WebFetchTool
from nanobot.agent.tools.message import MessageTool
from nanobot.agent.tools.spawn import SpawnTool
from nanobot.agent.tools.cron import CronTool
from nanobot.agent.memory import MemoryStore
from nanobot.agent.subagent import SubagentManager
from nanobot.session.manager import SessionManager
from nanobot.agent.context import truncate_tool_output, compress_history
from nanobot.agent.metacognition import MetaCognitionLoop, Strategy
from nanobot.agent.router import CostAwareRouter, TaskComplexity
from nanobot.agent.validator import AdversarialValidator
from nanobot.agent.shared_memory import SharedWorkingMemory, EntryType
from nanobot.agent.yield_protocol import YieldManager, AttentionManager, YieldReason, NotificationPriority
from nanobot.agent.speculative import SpeculativeBrancher
from nanobot.agent.planner import Planner, PlanExecutor
from nanobot.agent.memoization import SemanticCache
from nanobot.bus.wal import CheckpointStore


class AgentLoop:
    """
    The agent loop is the core processing engine.
    
    It:
    1. Receives messages from the bus
    2. Builds context with history, memory, skills
    3. Calls the LLM
    4. Executes tool calls
    5. Sends responses back
    """
    
    def __init__(
        self,
        bus: MessageBus,
        provider: LLMProvider,
        workspace: Path,
        model: str | None = None,
        max_iterations: int = 20,
        memory_window: int = 50,
        brave_api_key: str | None = None,
        exec_config: "ExecToolConfig | None" = None,
        cron_service: "CronService | None" = None,
        restrict_to_workspace: bool = False,
        session_manager: SessionManager | None = None,
    ):
        from nanobot.config.schema import ExecToolConfig
        from nanobot.cron.service import CronService
        self.bus = bus
        self.provider = provider
        self.workspace = workspace
        self.model = model or provider.get_default_model()
        self.max_iterations = max_iterations
        self.memory_window = memory_window
        self.brave_api_key = brave_api_key
        self.exec_config = exec_config or ExecToolConfig()
        self.cron_service = cron_service
        self.restrict_to_workspace = restrict_to_workspace
        
        self.context = ContextBuilder(workspace)
        self.sessions = session_manager or SessionManager(workspace)
        self.tools = ToolRegistry()
        self.subagents = SubagentManager(
            provider=provider,
            workspace=workspace,
            bus=bus,
            model=self.model,
            brave_api_key=brave_api_key,
            exec_config=self.exec_config,
            restrict_to_workspace=restrict_to_workspace,
        )
        
        self._running = False
        self._register_default_tools()
        self._init_subsystems()
    
    def _register_default_tools(self) -> None:
        """Register the default set of tools."""
        # File tools (restrict to workspace if configured)
        allowed_dir = self.workspace if self.restrict_to_workspace else None
        self.tools.register(ReadFileTool(allowed_dir=allowed_dir))
        self.tools.register(WriteFileTool(allowed_dir=allowed_dir))
        self.tools.register(EditFileTool(allowed_dir=allowed_dir))
        self.tools.register(ListDirTool(allowed_dir=allowed_dir))
        
        # Shell tool
        self.tools.register(ExecTool(
            working_dir=str(self.workspace),
            timeout=self.exec_config.timeout,
            restrict_to_workspace=self.restrict_to_workspace,
        ))
        
        # Web tools
        self.tools.register(WebSearchTool(api_key=self.brave_api_key))
        self.tools.register(WebFetchTool())
        
        # Message tool
        message_tool = MessageTool(send_callback=self.bus.publish_outbound)
        self.tools.register(message_tool)
        
        # Spawn tool (for subagents)
        spawn_tool = SpawnTool(manager=self.subagents)
        self.tools.register(spawn_tool)
        
        # Cron tool (for scheduling)
        if self.cron_service:
            self.tools.register(CronTool(self.cron_service))
    

    @property
    def subsystem_status(self) -> dict:
        """Report subsystem status for health endpoint."""
        return {
            "metacognition": getattr(self, 'metacognition', None) is not None,
            "shared_memory": getattr(self, 'shared_memory', None) is not None,
            "router": getattr(self, 'router', None) is not None,
            "yield_protocol": getattr(self, 'yield_manager', None) is not None,
            "subagent_manager": getattr(self, 'subagent_mgr', None) is not None,
            "brancher": getattr(self, 'brancher', None) is not None,
            "validator": getattr(self, 'validator', None) is not None,
            "planner": getattr(self, 'planner', None) is not None,
            "cache": getattr(self, 'cache', None) is not None,
            "plan_executor": getattr(self, 'plan_executor', None) is not None,
        }

    # ── Subsystem Initialization ──────────────────────────

    def _init_subsystems(self):
        """Initialize all Layer 1-3 subsystems."""
        self._init_checkpoints()
        self._init_yield_protocol()
        self._init_metacognition()
        self._init_shared_memory()
        self._init_router()
        self._init_subagent_manager()
        self._init_brancher()
        self._init_validator()
        self._init_planner()
        self._init_plan_executor()
        self._init_cache()
        self._wire_subsystems()
        self._register_subsystem_tools()

    def _init_checkpoints(self):
        try:
            self.checkpoints = CheckpointStore(checkpoint_dir=self.workspace / ".checkpoints")
            logger.info("💾 Checkpoint store loaded")
        except Exception as e:
            logger.warning(f"Checkpoint store unavailable: {e}")
            self.checkpoints = None

    def _init_metacognition(self):
        try:
            self.metacognition = MetaCognitionLoop(
                token_limit=2_000_000,
                time_limit_seconds=300.0,
                cost_limit_usd=1.0,
                yield_manager=getattr(self, 'yield_manager', None),
            )
            logger.info("🧠 Metacognition loaded")
        except Exception as e:
            logger.warning(f"Metacognition unavailable: {e}")
            self.metacognition = None

    def _init_shared_memory(self):
        try:
            self.shared_memory = SharedWorkingMemory()
            logger.info("📝 Shared working memory loaded")
        except Exception as e:
            logger.warning(f"Shared memory unavailable: {e}")
            self.shared_memory = None

    def _init_router(self):
        try:
            self.router = CostAwareRouter()
            logger.info("🔀 Cost-aware router loaded")
        except Exception as e:
            logger.warning(f"Router unavailable: {e}")
            self.router = None

    def _init_yield_protocol(self):
        try:
            self.yield_manager = YieldManager()
            self.attention_manager = AttentionManager()
            logger.info("🤚 Yield protocol loaded")
        except Exception as e:
            logger.warning(f"Yield protocol unavailable: {e}")
            self.yield_manager = None
            self.attention_manager = None

    def _init_subagent_manager(self):
        try:
            self.subagent_mgr = SubagentManager(
                provider=self.provider,
                workspace=self.workspace,
                bus=self.bus,
                model=self.model,
                brave_api_key=self.brave_api_key,
                exec_config=self.exec_config,
                restrict_to_workspace=self.restrict_to_workspace,
            )
            logger.info("🤖 Sub-agent manager loaded")
        except Exception as e:
            logger.warning(f"Sub-agent manager unavailable: {e}")
            self.subagent_mgr = None

    def _init_brancher(self):
        try:
            self.brancher = SpeculativeBrancher(provider=self.provider, model=self.model, workspace=self.workspace)
            logger.info("🔀 Speculative brancher loaded")
        except Exception as e:
            logger.warning(f"Brancher unavailable: {e}")
            self.brancher = None

    def _init_validator(self):
        try:
            self.validator = AdversarialValidator(provider=self.provider, model=self.model)
            logger.info("🛡️ Adversarial validator loaded")
        except Exception as e:
            logger.warning(f"Validator unavailable: {e}")
            self.validator = None

    def _init_planner(self):
        try:
            self.planner = Planner(provider=self.provider, model=self.model)
            logger.info("📋 Planner loaded")
        except Exception as e:
            logger.warning(f"Planner unavailable: {e}")
            self.planner = None

    def _init_plan_executor(self):
        try:
            async def _execute_step(node_id: str, task: str, context: str) -> str:
                return await self.process_direct(content=task, session_key=f"plan:{node_id}")

            self.plan_executor = PlanExecutor(
                provider=self.provider,
                model=self.model,
                execute_fn=_execute_step,
                yield_manager=getattr(self, 'yield_manager', None),
                shared_memory=getattr(self, 'shared_memory', None),
            )
            logger.info("📋 Plan executor loaded")
        except Exception as e:
            logger.warning(f"Plan executor unavailable: {e}")
            self.plan_executor = None

    def _init_cache(self):
        try:
            self.cache = SemanticCache()
            logger.info("💾 Semantic cache loaded")
        except Exception as e:
            logger.warning(f"Cache unavailable: {e}")
            self.cache = None

    def _wire_subsystems(self):
        """Connect subsystems that need references to each other."""
        try:
            if self.metacognition and self.yield_manager:
                self.metacognition.yield_manager = self.yield_manager
            if self.router and self.metacognition:
                self.router.metacognition = self.metacognition
            if self.router and hasattr(self, 'subagent_mgr') and self.subagent_mgr:
                self.subagent_mgr.router = self.router
                logger.debug("Wired router → subagent manager")
            if self.router and hasattr(self, 'subagent_mgr') and self.subagent_mgr:
                self.subagent_mgr.router = self.router
                logger.debug("Wired router → subagent manager")
            if self.shared_memory and self.yield_manager:
                self.shared_memory.yield_manager = self.yield_manager
            if self.yield_manager and self.attention_manager:
                self.yield_manager.attention_manager = self.attention_manager
            if getattr(self, 'subagent_mgr', None) and self.shared_memory:
                self.subagent_mgr.shared_memory = self.shared_memory

            # Subscribe to sub-agent progress
            if getattr(self, 'subagent_mgr', None):
                async def _on_progress(event):
                    if self.shared_memory:
                        self.shared_memory.write(
                            key=f"subagent:{event.get('agent_id', 'unknown')}:progress",
                            value=event.get('progress', ''),
                            entry_type=EntryType.TEXT,
                            author="subagent",
                        )
                self.bus.subscribe("subagent.progress", _on_progress)
                logger.info("📡 Sub-agent progress subscription active")

            logger.info("🔗 Subsystems wired together")
        except Exception as e:
            logger.warning(f"Wiring issue: {e}")

    def _register_subsystem_tools(self):
        """Register tools for Layer 2-3 features."""
        if getattr(self, 'brancher', None):
            try:
                from nanobot.agent.tools.speculative_tool import SpeculativeTool
                self.tools.register(SpeculativeTool(brancher=self.brancher))
                logger.info("🔀 Speculative branching tool registered")
            except Exception as e:
                logger.warning(f"Speculative tool registration failed: {e}")

        if getattr(self, 'validator', None):
            try:
                from nanobot.agent.tools.validate_tool import ValidateTool
                self.tools.register(ValidateTool(validator=self.validator))
                logger.info("🛡️ Adversarial validation tool registered")
            except Exception as e:
                logger.warning(f"Validate tool registration failed: {e}")

        if getattr(self, 'planner', None) and getattr(self, 'plan_executor', None):
            try:
                from nanobot.agent.tools.plan_tool import PlanTool
                self.tools.register(PlanTool(
                    planner=self.planner,
                    executor=self.plan_executor,
                    provider=self.provider,
                    model=self.model,
                ))
                logger.info("📋 Plan tool registered")
            except Exception as e:
                logger.warning(f"Plan tool registration failed: {e}")

        names = [t.name for t in self.tools._tools.values()] if hasattr(self.tools, '_tools') else []
        if not names:
            names = list(self.tools.tools.keys()) if hasattr(self.tools, 'tools') else []
        logger.info(f"📦 Total tools registered: {len(names)} — {names}")


    @property
    def subsystem_status(self) -> dict:
        """Report subsystem status for health endpoint."""
        return {
            "metacognition": getattr(self, 'metacognition', None) is not None,
            "shared_memory": getattr(self, 'shared_memory', None) is not None,
            "router": getattr(self, 'router', None) is not None,
            "yield_protocol": getattr(self, 'yield_manager', None) is not None,
            "subagent_manager": getattr(self, 'subagent_mgr', None) is not None,
            "brancher": getattr(self, 'brancher', None) is not None,
            "validator": getattr(self, 'validator', None) is not None,
            "planner": getattr(self, 'planner', None) is not None,
            "cache": getattr(self, 'cache', None) is not None,
            "plan_executor": getattr(self, 'plan_executor', None) is not None,
        }

    # ── Subsystem Initialization ──────────────────────────

    def _init_subsystems(self):
        """Initialize all Layer 1-3 subsystems."""
        self._init_checkpoints()
        self._init_yield_protocol()
        self._init_metacognition()
        self._init_shared_memory()
        self._init_router()
        self._init_subagent_manager()
        self._init_brancher()
        self._init_validator()
        self._init_planner()
        self._init_plan_executor()
        self._init_cache()
        self._wire_subsystems()
        self._register_subsystem_tools()

    def _init_checkpoints(self):
        try:
            self.checkpoints = CheckpointStore(checkpoint_dir=self.workspace / ".checkpoints")
            logger.info("💾 Checkpoint store loaded")
        except Exception as e:
            logger.warning(f"Checkpoint store unavailable: {e}")
            self.checkpoints = None

    def _init_metacognition(self):
        try:
            self.metacognition = MetaCognitionLoop(
                token_limit=2_000_000,
                time_limit_seconds=300.0,
                cost_limit_usd=1.0,
                yield_manager=getattr(self, 'yield_manager', None),
            )
            logger.info("🧠 Metacognition loaded")
        except Exception as e:
            logger.warning(f"Metacognition unavailable: {e}")
            self.metacognition = None

    def _init_shared_memory(self):
        try:
            self.shared_memory = SharedWorkingMemory()
            logger.info("📝 Shared working memory loaded")
        except Exception as e:
            logger.warning(f"Shared memory unavailable: {e}")
            self.shared_memory = None

    def _init_router(self):
        try:
            self.router = CostAwareRouter()
            logger.info("🔀 Cost-aware router loaded")
        except Exception as e:
            logger.warning(f"Router unavailable: {e}")
            self.router = None

    def _init_yield_protocol(self):
        try:
            self.yield_manager = YieldManager()
            self.attention_manager = AttentionManager()
            logger.info("🤚 Yield protocol loaded")
        except Exception as e:
            logger.warning(f"Yield protocol unavailable: {e}")
            self.yield_manager = None
            self.attention_manager = None

    def _init_subagent_manager(self):
        try:
            self.subagent_mgr = SubagentManager(
                provider=self.provider,
                workspace=self.workspace,
                bus=self.bus,
                model=self.model,
                brave_api_key=self.brave_api_key,
                exec_config=self.exec_config,
                restrict_to_workspace=self.restrict_to_workspace,
            )
            logger.info("🤖 Sub-agent manager loaded")
        except Exception as e:
            logger.warning(f"Sub-agent manager unavailable: {e}")
            self.subagent_mgr = None

    def _init_brancher(self):
        try:
            self.brancher = SpeculativeBrancher(provider=self.provider, model=self.model, workspace=self.workspace)
            logger.info("🔀 Speculative brancher loaded")
        except Exception as e:
            logger.warning(f"Brancher unavailable: {e}")
            self.brancher = None

    def _init_validator(self):
        try:
            self.validator = AdversarialValidator(provider=self.provider, model=self.model)
            logger.info("🛡️ Adversarial validator loaded")
        except Exception as e:
            logger.warning(f"Validator unavailable: {e}")
            self.validator = None

    def _init_planner(self):
        try:
            self.planner = Planner(provider=self.provider, model=self.model)
            logger.info("📋 Planner loaded")
        except Exception as e:
            logger.warning(f"Planner unavailable: {e}")
            self.planner = None

    def _init_plan_executor(self):
        try:
            async def _execute_step(node_id: str, task: str, context: str) -> str:
                return await self.process_direct(content=task, session_key=f"plan:{node_id}")

            self.plan_executor = PlanExecutor(
                provider=self.provider,
                model=self.model,
                execute_fn=_execute_step,
                yield_manager=getattr(self, 'yield_manager', None),
                shared_memory=getattr(self, 'shared_memory', None),
            )
            logger.info("📋 Plan executor loaded")
        except Exception as e:
            logger.warning(f"Plan executor unavailable: {e}")
            self.plan_executor = None

    def _init_cache(self):
        try:
            self.cache = SemanticCache()
            logger.info("💾 Semantic cache loaded")
        except Exception as e:
            logger.warning(f"Cache unavailable: {e}")
            self.cache = None

    def _wire_subsystems(self):
        """Connect subsystems that need references to each other."""
        try:
            if self.metacognition and self.yield_manager:
                self.metacognition.yield_manager = self.yield_manager
            if self.router and self.metacognition:
                self.router.metacognition = self.metacognition
            if self.router and hasattr(self, 'subagent_mgr') and self.subagent_mgr:
                self.subagent_mgr.router = self.router
                logger.debug("Wired router → subagent manager")
            if self.router and hasattr(self, 'subagent_mgr') and self.subagent_mgr:
                self.subagent_mgr.router = self.router
                logger.debug("Wired router → subagent manager")
            if self.shared_memory and self.yield_manager:
                self.shared_memory.yield_manager = self.yield_manager
            if self.yield_manager and self.attention_manager:
                self.yield_manager.attention_manager = self.attention_manager
            if getattr(self, 'subagent_mgr', None) and self.shared_memory:
                self.subagent_mgr.shared_memory = self.shared_memory

            # Subscribe to sub-agent progress
            if getattr(self, 'subagent_mgr', None):
                async def _on_progress(event):
                    if self.shared_memory:
                        self.shared_memory.write(
                            key=f"subagent:{event.get('agent_id', 'unknown')}:progress",
                            value=event.get('progress', ''),
                            entry_type=EntryType.TEXT,
                            author="subagent",
                        )
                self.bus.subscribe("subagent.progress", _on_progress)
                logger.info("📡 Sub-agent progress subscription active")

            logger.info("🔗 Subsystems wired together")
        except Exception as e:
            logger.warning(f"Wiring issue: {e}")

    def _register_subsystem_tools(self):
        """Register tools for Layer 2-3 features."""
        if getattr(self, 'brancher', None):
            try:
                from nanobot.agent.tools.speculative_tool import SpeculativeTool
                self.tools.register(SpeculativeTool(brancher=self.brancher))
                logger.info("🔀 Speculative branching tool registered")
            except Exception as e:
                logger.warning(f"Speculative tool registration failed: {e}")

        if getattr(self, 'validator', None):
            try:
                from nanobot.agent.tools.validate_tool import ValidateTool
                self.tools.register(ValidateTool(validator=self.validator))
                logger.info("🛡️ Adversarial validation tool registered")
            except Exception as e:
                logger.warning(f"Validate tool registration failed: {e}")

        if getattr(self, 'planner', None) and getattr(self, 'plan_executor', None):
            try:
                from nanobot.agent.tools.plan_tool import PlanTool
                self.tools.register(PlanTool(
                    planner=self.planner,
                    executor=self.plan_executor,
                    provider=self.provider,
                    model=self.model,
                ))
                logger.info("📋 Plan tool registered")
            except Exception as e:
                logger.warning(f"Plan tool registration failed: {e}")

        names = [t.name for t in self.tools._tools.values()] if hasattr(self.tools, '_tools') else []
        if not names:
            names = list(self.tools.tools.keys()) if hasattr(self.tools, 'tools') else []
        logger.info(f"📦 Total tools registered: {len(names)} — {names}")

    async def run(self) -> None:
        """Run the agent loop, processing messages from the bus."""
        self._running = True
        logger.info("Agent loop started")

        while self._running:
            try:
                # Wait for next message
                msg = await asyncio.wait_for(
                    self.bus.consume_inbound(),
                    timeout=1.0
                )

                # Process it
                session_key = msg.session_key
                try:
                    logger.info(f"\U0001f4e9 Picked up: {msg.channel}:{msg.chat_id} \u2014 {(msg.content or '')[:80]}")
                    response = await self._process_message(msg)
                    if response:
                        await self.bus.publish_outbound(response)
                        logger.info(f"\U0001f4e4 Response sent to {response.channel}:{response.chat_id}")
                except Exception as e:
                    logger.error(f"Error processing message: {e}")
                    await self.bus.publish_outbound(OutboundMessage(
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        content=f"Sorry, I encountered an error: {str(e)}"
                    ))
                finally:
                    # CRITICAL: Release session lane so next message can be processed
                    wal_id = msg.metadata.get("_wal_id", "")
                    self.bus.release_session(session_key, wal_id)
            except asyncio.TimeoutError:
                continue

    def stop(self) -> None:
        """Stop the agent loop."""
        self._running = False
        logger.info("Agent loop stopping")

    @property
    def subsystem_status(self) -> dict:
        """Report subsystem status for health endpoint."""
        return {
            "metacognition": getattr(self, 'metacognition', None) is not None,
            "shared_memory": getattr(self, 'shared_memory', None) is not None,
            "router": getattr(self, 'router', None) is not None,
            "yield_protocol": getattr(self, 'yield_manager', None) is not None,
            "subagent_manager": getattr(self, 'subagent_mgr', None) is not None,
            "brancher": getattr(self, 'brancher', None) is not None,
            "validator": getattr(self, 'validator', None) is not None,
            "planner": getattr(self, 'planner', None) is not None,
            "cache": getattr(self, 'cache', None) is not None,
            "plan_executor": getattr(self, 'plan_executor', None) is not None,
        }

    # ── Subsystem Initialization ──────────────────────────

    def _init_subsystems(self):
        """Initialize all Layer 1-3 subsystems."""
        self._init_checkpoints()
        self._init_yield_protocol()
        self._init_metacognition()
        self._init_shared_memory()
        self._init_router()
        self._init_subagent_manager()
        self._init_brancher()
        self._init_validator()
        self._init_planner()
        self._init_plan_executor()
        self._init_cache()
        self._wire_subsystems()
        self._register_subsystem_tools()

    def _init_checkpoints(self):
        try:
            self.checkpoints = CheckpointStore(checkpoint_dir=self.workspace / ".checkpoints")
            logger.info("💾 Checkpoint store loaded")
        except Exception as e:
            logger.warning(f"Checkpoint store unavailable: {e}")
            self.checkpoints = None

    def _init_metacognition(self):
        try:
            self.metacognition = MetaCognitionLoop(
                token_limit=2_000_000,
                time_limit_seconds=300.0,
                cost_limit_usd=1.0,
                yield_manager=getattr(self, 'yield_manager', None),
            )
            logger.info("🧠 Metacognition loaded")
        except Exception as e:
            logger.warning(f"Metacognition unavailable: {e}")
            self.metacognition = None

    def _init_shared_memory(self):
        try:
            self.shared_memory = SharedWorkingMemory()
            logger.info("📝 Shared working memory loaded")
        except Exception as e:
            logger.warning(f"Shared memory unavailable: {e}")
            self.shared_memory = None

    def _init_router(self):
        try:
            self.router = CostAwareRouter()
            logger.info("🔀 Cost-aware router loaded")
        except Exception as e:
            logger.warning(f"Router unavailable: {e}")
            self.router = None

    def _init_yield_protocol(self):
        try:
            self.yield_manager = YieldManager()
            self.attention_manager = AttentionManager()
            logger.info("🤚 Yield protocol loaded")
        except Exception as e:
            logger.warning(f"Yield protocol unavailable: {e}")
            self.yield_manager = None
            self.attention_manager = None

    def _init_subagent_manager(self):
        try:
            self.subagent_mgr = SubagentManager(
                provider=self.provider,
                workspace=self.workspace,
                bus=self.bus,
                model=self.model,
                brave_api_key=self.brave_api_key,
                exec_config=self.exec_config,
                restrict_to_workspace=self.restrict_to_workspace,
            )
            logger.info("🤖 Sub-agent manager loaded")
        except Exception as e:
            logger.warning(f"Sub-agent manager unavailable: {e}")
            self.subagent_mgr = None

    def _init_brancher(self):
        try:
            self.brancher = SpeculativeBrancher(provider=self.provider, model=self.model, workspace=self.workspace)
            logger.info("🔀 Speculative brancher loaded")
        except Exception as e:
            logger.warning(f"Brancher unavailable: {e}")
            self.brancher = None

    def _init_validator(self):
        try:
            self.validator = AdversarialValidator(provider=self.provider, model=self.model)
            logger.info("🛡️ Adversarial validator loaded")
        except Exception as e:
            logger.warning(f"Validator unavailable: {e}")
            self.validator = None

    def _init_planner(self):
        try:
            self.planner = Planner(provider=self.provider, model=self.model)
            logger.info("📋 Planner loaded")
        except Exception as e:
            logger.warning(f"Planner unavailable: {e}")
            self.planner = None

    def _init_plan_executor(self):
        try:
            async def _execute_step(node_id: str, task: str, context: str) -> str:
                return await self.process_direct(content=task, session_key=f"plan:{node_id}")

            self.plan_executor = PlanExecutor(
                provider=self.provider,
                model=self.model,
                execute_fn=_execute_step,
                yield_manager=getattr(self, 'yield_manager', None),
                shared_memory=getattr(self, 'shared_memory', None),
            )
            logger.info("📋 Plan executor loaded")
        except Exception as e:
            logger.warning(f"Plan executor unavailable: {e}")
            self.plan_executor = None

    def _init_cache(self):
        try:
            self.cache = SemanticCache()
            logger.info("💾 Semantic cache loaded")
        except Exception as e:
            logger.warning(f"Cache unavailable: {e}")
            self.cache = None

    def _wire_subsystems(self):
        """Connect subsystems that need references to each other."""
        try:
            if self.metacognition and self.yield_manager:
                self.metacognition.yield_manager = self.yield_manager
            if self.router and self.metacognition:
                self.router.metacognition = self.metacognition
            if self.router and hasattr(self, 'subagent_mgr') and self.subagent_mgr:
                self.subagent_mgr.router = self.router
                logger.debug("Wired router → subagent manager")
            if self.router and hasattr(self, 'subagent_mgr') and self.subagent_mgr:
                self.subagent_mgr.router = self.router
                logger.debug("Wired router → subagent manager")
            if self.shared_memory and self.yield_manager:
                self.shared_memory.yield_manager = self.yield_manager
            if self.yield_manager and self.attention_manager:
                self.yield_manager.attention_manager = self.attention_manager
            if getattr(self, 'subagent_mgr', None) and self.shared_memory:
                self.subagent_mgr.shared_memory = self.shared_memory

            # Subscribe to sub-agent progress
            if getattr(self, 'subagent_mgr', None):
                async def _on_progress(event):
                    if self.shared_memory:
                        self.shared_memory.write(
                            key=f"subagent:{event.get('agent_id', 'unknown')}:progress",
                            value=event.get('progress', ''),
                            entry_type=EntryType.TEXT,
                            author="subagent",
                        )
                self.bus.subscribe("subagent.progress", _on_progress)
                logger.info("📡 Sub-agent progress subscription active")

            logger.info("🔗 Subsystems wired together")
        except Exception as e:
            logger.warning(f"Wiring issue: {e}")

    def _register_subsystem_tools(self):
        """Register tools for Layer 2-3 features."""
        if getattr(self, 'brancher', None):
            try:
                from nanobot.agent.tools.speculative_tool import SpeculativeTool
                self.tools.register(SpeculativeTool(brancher=self.brancher))
                logger.info("🔀 Speculative branching tool registered")
            except Exception as e:
                logger.warning(f"Speculative tool registration failed: {e}")

        if getattr(self, 'validator', None):
            try:
                from nanobot.agent.tools.validate_tool import ValidateTool
                self.tools.register(ValidateTool(validator=self.validator))
                logger.info("🛡️ Adversarial validation tool registered")
            except Exception as e:
                logger.warning(f"Validate tool registration failed: {e}")

        if getattr(self, 'planner', None) and getattr(self, 'plan_executor', None):
            try:
                from nanobot.agent.tools.plan_tool import PlanTool
                self.tools.register(PlanTool(
                    planner=self.planner,
                    executor=self.plan_executor,
                    provider=self.provider,
                    model=self.model,
                ))
                logger.info("📋 Plan tool registered")
            except Exception as e:
                logger.warning(f"Plan tool registration failed: {e}")

        names = [t.name for t in self.tools._tools.values()] if hasattr(self.tools, '_tools') else []
        if not names:
            names = list(self.tools.tools.keys()) if hasattr(self.tools, 'tools') else []
        logger.info(f"📦 Total tools registered: {len(names)} — {names}")

    async def _process_message(self, msg: InboundMessage, session_key: str | None = None) -> OutboundMessage | None:
        """
        Process a single inbound message.
        
        Args:
            msg: The inbound message to process.
            session_key: Override session key (used by process_direct).
        
        Returns:
            The response message, or None if no response needed.
        """
        # Handle system messages (subagent announces)
        # The chat_id contains the original "channel:chat_id" to route back to
        if msg.channel == "system":
            return await self._process_system_message(msg)
        
        preview = msg.content[:80] + "..." if len(msg.content) > 80 else msg.content
        logger.info(f"Processing message from {msg.channel}:{msg.sender_id}: {preview}")
        
        # Get or create session
        session = self.sessions.get_or_create(session_key or msg.session_key)
        
        # Consolidate memory before processing if session is too large
        if len(session.messages) > self.memory_window:
            await self._consolidate_memory(session)
        
        # Update tool contexts
        message_tool = self.tools.get("message")
        if isinstance(message_tool, MessageTool):
            message_tool.set_context(msg.channel, msg.chat_id)
        
        spawn_tool = self.tools.get("spawn")
        if isinstance(spawn_tool, SpawnTool):
            spawn_tool.set_context(msg.channel, msg.chat_id)
        
        cron_tool = self.tools.get("cron")
        if isinstance(cron_tool, CronTool):
            cron_tool.set_context(msg.channel, msg.chat_id)
        
        # Build initial messages (use get_history for LLM-formatted messages)
        messages = self.context.build_messages(
            history=session.get_history(),
            current_message=msg.content,
            media=msg.media if msg.media else None,
            channel=msg.channel,
            chat_id=msg.chat_id,
        )
        
        # Agent loop
        iteration = 0
        final_content = None
        tools_used: list[str] = []
        
        while iteration < self.max_iterations:
            iteration += 1
            logger.info(f"🔄 Iteration {iteration}/{self.max_iterations}")
            
            # Compress history to save context window
            messages = compress_history(messages)

            # Call LLM
            import time as _time
            _t0 = _time.monotonic()
            # Dispatcher always uses default model (cheap/balanced)
            # Expensive models are used by spawned workers, not the dispatcher
            active_model = self.model

            logger.info(f"🤖 Calling {active_model} ({len(messages)} msgs, ~{sum(len(m.get('content','') or '') for m in messages):,} chars)")
            response = await self.provider.chat(
                messages=messages,
                tools=self.tools.get_definitions(),
                model=active_model
            )
            logger.info(f"📨 LLM responded in {_time.monotonic()-_t0:.1f}s — has_tools: {response.has_tool_calls}")
            
            # Handle tool calls
            if response.has_tool_calls:
                # Add assistant message with tool calls
                tool_call_dicts = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments)  # Must be JSON string
                        }
                    }
                    for tc in response.tool_calls
                ]
                messages = self.context.add_assistant_message(
                    messages, response.content, tool_call_dicts,
                    reasoning_content=response.reasoning_content,
                )
                
                # Execute tools
                for tool_call in response.tool_calls:
                    tools_used.append(tool_call.name)
                    args_str = json.dumps(tool_call.arguments, ensure_ascii=False)
                    logger.info(f"🔧 Tool call: {tool_call.name}({args_str[:200]})")
                    _t1 = _time.monotonic()
                    result = await self.tools.execute(tool_call.name, tool_call.arguments)
                    _tool_elapsed = _time.monotonic() - _t1
                    _result_str = truncate_tool_output(str(result))
                    messages = self.context.add_tool_result(
                        messages, tool_call.id, tool_call.name, _result_str
                    )
                # If spawn was used, dispatcher is done — break immediately
                if "spawn" in tools_used:
                    # Count how many workers were spawned
                    spawn_count = sum(1 for t in tools_used if t == "spawn")
                    plural = "workers" if spawn_count > 1 else "a worker"
                    final_content = response.content or f"On it! Dispatched {plural}. I'll report back when done. ⏳"
                    # Ensure we always have a visible message (LLM might return empty content with tool calls)
                    if not final_content or not final_content.strip():
                        final_content = f"On it! Dispatched {plural}. I'll report back when done. ⏳"
                    logger.info("🚀 Spawn detected — breaking loop (dispatcher done)")
                    break

                # Interleaved CoT: reflect before next action
                messages.append({"role": "user", "content": "Reflect on the results and decide next steps."})
            else:
                # No tool calls, we're done
                final_content = response.content
                logger.info(f"✅ Done after {iteration} iterations, {len(tools_used)} tool calls — response: {(final_content or '')[:120]}...")
                break
        
        if final_content is None:
            final_content = "I've completed processing but have no response to give."
        
        # Log response preview
        preview = final_content[:120] + "..." if len(final_content) > 120 else final_content
        logger.info(f"Response to {msg.channel}:{msg.sender_id}: {preview}")
        
        # Save to session (include tool names so consolidation sees what happened)
        session.add_message("user", msg.content)
        session.add_message("assistant", final_content,
                            tools_used=tools_used if tools_used else None)
        self.sessions.save(session)
        
        return OutboundMessage(
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=final_content,
            metadata=msg.metadata or {},  # Pass through for channel-specific needs (e.g. Slack thread_ts)
        )
    
    async def _process_system_message(self, msg: InboundMessage) -> OutboundMessage | None:
        """
        Process a system message (e.g., subagent announce).
        
        The chat_id field contains "original_channel:original_chat_id" to route
        the response back to the correct destination.
        """
        logger.info(f"Processing system message from {msg.sender_id}")
        
        # Parse origin from chat_id (format: "channel:chat_id")
        if ":" in msg.chat_id:
            parts = msg.chat_id.split(":", 1)
            origin_channel = parts[0]
            origin_chat_id = parts[1]
        else:
            # Fallback
            origin_channel = "cli"
            origin_chat_id = msg.chat_id
        
        # Use the origin session for context
        session_key = f"{origin_channel}:{origin_chat_id}"
        session = self.sessions.get_or_create(session_key)
        
        # Update tool contexts
        message_tool = self.tools.get("message")
        if isinstance(message_tool, MessageTool):
            message_tool.set_context(origin_channel, origin_chat_id)
        
        spawn_tool = self.tools.get("spawn")
        if isinstance(spawn_tool, SpawnTool):
            spawn_tool.set_context(origin_channel, origin_chat_id)
        
        cron_tool = self.tools.get("cron")
        if isinstance(cron_tool, CronTool):
            cron_tool.set_context(origin_channel, origin_chat_id)
        
        # Build messages with the announce content
        messages = self.context.build_messages(
            history=session.get_history(),
            current_message=msg.content,
            channel=origin_channel,
            chat_id=origin_chat_id,
        )
        
        # Agent loop (limited for announce handling)
        iteration = 0
        final_content = None
        
        while iteration < self.max_iterations:
            iteration += 1
            
            response = await self.provider.chat(
                messages=messages,
                tools=self.tools.get_definitions(),
                model=self.model
            )
            
            if response.has_tool_calls:
                tool_call_dicts = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments)
                        }
                    }
                    for tc in response.tool_calls
                ]
                messages = self.context.add_assistant_message(
                    messages, response.content, tool_call_dicts,
                    reasoning_content=response.reasoning_content,
                )
                
                for tool_call in response.tool_calls:
                    args_str = json.dumps(tool_call.arguments, ensure_ascii=False)
                    logger.info(f"Tool call: {tool_call.name}({args_str[:200]})")
                    result = await self.tools.execute(tool_call.name, tool_call.arguments)
                    messages = self.context.add_tool_result(
                        messages, tool_call.id, tool_call.name, truncate_tool_output(str(result))
                    )
                # If spawn was used, dispatcher is done — break immediately
                if "spawn" in tools_used:
                    # Count how many workers were spawned
                    spawn_count = sum(1 for t in tools_used if t == "spawn")
                    plural = "workers" if spawn_count > 1 else "a worker"
                    final_content = response.content or f"On it! Dispatched {plural}. I'll report back when done. ⏳"
                    # Ensure we always have a visible message (LLM might return empty content with tool calls)
                    if not final_content or not final_content.strip():
                        final_content = f"On it! Dispatched {plural}. I'll report back when done. ⏳"
                    logger.info("🚀 Spawn detected — breaking loop (dispatcher done)")
                    break

                # Interleaved CoT: reflect before next action
                messages.append({"role": "user", "content": "Reflect on the results and decide next steps."})
            else:
                final_content = response.content
                break
        
        if final_content is None:
            final_content = "Background task completed."
        
        # Save to session (mark as system message in history)
        session.add_message("user", f"[System: {msg.sender_id}] {msg.content}")
        session.add_message("assistant", final_content)
        self.sessions.save(session)
        
        return OutboundMessage(
            channel=origin_channel,
            chat_id=origin_chat_id,
            content=final_content
        )
    
    async def _consolidate_memory(self, session) -> None:
        """Consolidate old messages into MEMORY.md + HISTORY.md, then trim session."""
        memory = MemoryStore(self.workspace)
        keep_count = min(10, max(2, self.memory_window // 2))
        old_messages = session.messages[:-keep_count]  # Everything except recent ones
        if not old_messages:
            return
        logger.info(f"Memory consolidation started: {len(session.messages)} messages, archiving {len(old_messages)}, keeping {keep_count}")

        # Format messages for LLM (include tool names when available)
        lines = []
        for m in old_messages:
            if not m.get("content"):
                continue
            tools = f" [tools: {', '.join(m['tools_used'])}]" if m.get("tools_used") else ""
            lines.append(f"[{m.get('timestamp', '?')[:16]}] {m['role'].upper()}{tools}: {m['content']}")
        conversation = "\n".join(lines)
        current_memory = memory.read_long_term()

        prompt = f"""You are a memory consolidation agent. Process this conversation and return a JSON object with exactly two keys:

1. "history_entry": A paragraph (2-5 sentences) summarizing the key events/decisions/topics. Start with a timestamp like [YYYY-MM-DD HH:MM]. Include enough detail to be useful when found by grep search later.

2. "memory_update": The updated long-term memory content. Add any new facts: user location, preferences, personal info, habits, project context, technical decisions, tools/services used. If nothing new, return the existing content unchanged.

## Current Long-term Memory
{current_memory or "(empty)"}

## Conversation to Process
{conversation}

Respond with ONLY valid JSON, no markdown fences."""

        try:
            response = await self.provider.chat(
                messages=[
                    {"role": "system", "content": "You are a memory consolidation agent. Respond only with valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                model=self.model,
            )
            import json as _json
            text = (response.content or "").strip()
            # Strip markdown fences that LLMs often add despite instructions
            if text.startswith("```"):
                text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            result = _json.loads(text)

            if entry := result.get("history_entry"):
                memory.append_history(entry)
            if update := result.get("memory_update"):
                if update != current_memory:
                    memory.write_long_term(update)

            # Trim session to recent messages
            session.messages = session.messages[-keep_count:]
            self.sessions.save(session)
            logger.info(f"Memory consolidation done, session trimmed to {len(session.messages)} messages")
        except Exception as e:
            logger.error(f"Memory consolidation failed: {e}")

    async def process_direct(
        self,
        content: str,
        session_key: str = "cli:direct",
        channel: str = "cli",
        chat_id: str = "direct",
    ) -> str:
        """
        Process a message directly (for CLI or cron usage).
        
        Args:
            content: The message content.
            session_key: Session identifier (overrides channel:chat_id for session lookup).
            channel: Source channel (for tool context routing).
            chat_id: Source chat ID (for tool context routing).
        
        Returns:
            The agent's response.
        """
        msg = InboundMessage(
            channel=channel,
            sender_id="user",
            chat_id=chat_id,
            content=content
        )
        
        response = await self._process_message(msg, session_key=session_key)
        return response.content if response else ""