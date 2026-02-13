"""Subagent manager for background task execution.

Changes from original:
- Sub-agents write progress to shared memory during execution
- Main agent can subscribe to sub-agent progress
- Steer injection via _steer dict
- Pool cap enforcement (max 8 concurrent)
- Progress callback for streaming updates
"""

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

from loguru import logger

from nanobot.bus.events import InboundMessage
from nanobot.bus.queue import MessageBus
from nanobot.providers.base import LLMProvider
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.agent.tools.filesystem import ReadFileTool, WriteFileTool, EditFileTool, ListDirTool
from nanobot.agent.tools.shell import ExecTool
from nanobot.agent.tools.web import WebSearchTool, WebFetchTool


class SubagentManager:
    """
    Manages background subagent execution.

    Subagents are lightweight agent instances that run in the background
    to handle specific tasks. They share the same LLM provider but have
    isolated context and a focused system prompt.
    """

    MAX_CONCURRENT = 8

    def __init__(
        self,
        provider: LLMProvider,
        workspace: Path,
        bus: MessageBus,
        model: str | None = None,
        brave_api_key: str | None = None,
        exec_config: "ExecToolConfig | None" = None,
        restrict_to_workspace: bool = False,
        shared_memory: Any = None,
    ):
        from nanobot.config.schema import ExecToolConfig
        self.provider = provider
        self.workspace = workspace
        self.bus = bus
        self.model = model or provider.get_default_model()
        self.brave_api_key = brave_api_key
        self.exec_config = exec_config or ExecToolConfig()
        self.restrict_to_workspace = restrict_to_workspace
        self.shared_memory = shared_memory
        self.router = None  # Wired later for cost-aware model selection
        self._running_tasks: dict[str, asyncio.Task[None]] = {}
        self._steer: dict[str, str] = {}  # task_id -> steer message
        self._task_labels: dict[str, str] = {}  # task_id -> label

    def set_shared_memory(self, mem: Any):
        """Wire shared memory after construction."""
        self.shared_memory = mem

    async def spawn(
        self,
        task: str,
        label: str | None = None,
        origin_channel: str = "cli",
        origin_chat_id: str = "direct",
    ) -> str:
        """Spawn a subagent to execute a task in the background."""
        # Pool cap check
        if len(self._running_tasks) >= self.MAX_CONCURRENT:
            return (
                f"Cannot spawn subagent: pool limit reached ({self.MAX_CONCURRENT} concurrent). "
                f"Currently running: {', '.join(self._task_labels.values())}"
            )

        task_id = str(uuid.uuid4())[:8]
        display_label = label or task[:30] + ("..." if len(task) > 30 else "")
        self._task_labels[task_id] = display_label

        origin = {
            "channel": origin_channel,
            "chat_id": origin_chat_id,
        }

        # Write initial progress to shared memory
        self._write_progress(task_id, "started", display_label)

        bg_task = asyncio.create_task(
            self._run_subagent(task_id, task, display_label, origin)
        )
        self._running_tasks[task_id] = bg_task

        def _cleanup(_):
            self._running_tasks.pop(task_id, None)
            self._task_labels.pop(task_id, None)
            self._steer.pop(task_id, None)

        bg_task.add_done_callback(_cleanup)

        logger.info(f"Spawned subagent [{task_id}]: {display_label}")
        return f"Subagent [{display_label}] started (id: {task_id}). I'll notify you when it completes."

    def steer_subagent(self, task_id: str, message: str) -> bool:
        """Inject a steer message into a running subagent."""
        if task_id not in self._running_tasks:
            return False
        self._steer[task_id] = message
        logger.info(f"🔄 Steer subagent [{task_id}]: {message[:50]}...")
        return True

    def get_running(self) -> list[dict[str, str]]:
        """List running subagents."""
        return [
            {"task_id": tid, "label": self._task_labels.get(tid, "unknown")}
            for tid in self._running_tasks
        ]

    async def _run_subagent(
        self,
        task_id: str,
        task: str,
        label: str,
        origin: dict[str, str],
    ) -> None:
        """Execute the subagent task and announce the result."""
        logger.info(f"Subagent [{task_id}] starting task: {label}")

        try:
            tools = ToolRegistry()
            allowed_dir = self.workspace if self.restrict_to_workspace else None
            tools.register(ReadFileTool(allowed_dir=allowed_dir))
            tools.register(WriteFileTool(allowed_dir=allowed_dir))
            tools.register(EditFileTool(allowed_dir=allowed_dir))
            tools.register(ListDirTool(allowed_dir=allowed_dir))
            tools.register(ExecTool(
                working_dir=str(self.workspace),
                timeout=self.exec_config.timeout,
                restrict_to_workspace=self.restrict_to_workspace,
            ))
            tools.register(WebSearchTool(api_key=self.brave_api_key))
            tools.register(WebFetchTool())

            system_prompt = self._build_subagent_prompt(task)
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": task},
            ]

            max_iterations = 15
            iteration = 0
            tool_counter = 0
            final_result: str | None = None

            while iteration < max_iterations:
                iteration += 1

                # Check for steer injection
                steer_msg = self._steer.pop(task_id, None)
                if steer_msg:
                    messages.append({"role": "user", "content": f"[STEER] {steer_msg}"})
                    self._write_progress(task_id, "steered", steer_msg[:100])

                # Route to best model for this task
                if self.router:
                    from nanobot.agent.router import OutputVisibility
                    routing = self.router.route(task, OutputVisibility.INTERNAL)
                    worker_model = routing.model
                    if iteration == 1:
                        logger.info(f"🔀 Worker router: {routing.complexity.name} → {worker_model} ({routing.reason})")
                else:
                    worker_model = self.model

                response = await self.provider.chat(
                    messages=messages,
                    tools=tools.get_definitions(),
                    model=worker_model,
                )

                if response.has_tool_calls:
                    tool_call_dicts = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in response.tool_calls
                    ]
                    messages.append({
                        "role": "assistant",
                        "content": response.content or "",
                        "tool_calls": tool_call_dicts,
                    })

                    for tool_call in response.tool_calls:
                        tool_counter += 1
                        args_str = json.dumps(tool_call.arguments)
                        logger.debug(
                            f"Subagent [{task_id}] executing: {tool_call.name} "
                            f"with arguments: {args_str}"
                        )
                        result = await tools.execute(tool_call.name, tool_call.arguments)
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "name": tool_call.name,
                            "content": result,
                        })

                        # Write progress to shared memory
                        self._write_progress(
                            task_id,
                            f"tool:{tool_call.name}",
                            result[:200],
                        )

                        # Send progress to user every 3 tool calls
                        if tool_counter % 3 == 0:
                            await self._send_progress(
                                task_id, label, origin,
                                tool_counter, tool_call.name,
                                iteration, max_iterations,
                            )
                else:
                    final_result = response.content
                    break

            if final_result is None:
                final_result = "Task completed but no final response was generated."

            self._write_progress(task_id, "completed", final_result[:300])
            logger.info(f"Subagent [{task_id}] completed successfully")
            await self._announce_result(task_id, label, task, final_result, origin, "ok", model=worker_model)

        except Exception as e:
            error_msg = f"Error: {str(e)}"
            self._write_progress(task_id, "failed", error_msg[:200])
            logger.error(f"Subagent [{task_id}] failed: {e}")
            await self._announce_result(task_id, label, task, error_msg, origin, "error", model=worker_model if 'worker_model' in dir() else self.model)

    def _write_progress(self, task_id: str, status: str, detail: str):
        """Write subagent progress to shared memory."""
        if not self.shared_memory:
            return
        try:
            self.shared_memory.write(
                key=f"subagent:{task_id}:progress",
                value={"status": status, "detail": detail},
                entry_type="progress",
                author=f"subagent:{task_id}",
            )
        except Exception:
            pass

    async def _send_progress(
        self,
        task_id: str,
        label: str,
        origin: dict[str, str],
        tool_num: int,
        tool_name: str,
        iteration: int,
        max_iterations: int,
    ) -> None:
        """Send a progress update to the user via Telegram."""
        try:
            from nanobot.bus.events import OutboundMessage
            emoji_map = {
                "write_file": "📝",
                "edit_file": "✏️",
                "read_file": "📖",
                "list_dir": "📂",
                "exec": "⚙️",
                "web_search": "🔍",
                "web_fetch": "🌐",
            }
            emoji = emoji_map.get(tool_name, "🔧")
            msg = OutboundMessage(
                channel=origin["channel"],
                chat_id=origin["chat_id"],
                content=f"{emoji} Worker [{task_id}] — {label}\nStep {tool_num}: {tool_name} (iteration {iteration}/{max_iterations})",
            )
            await self.bus.publish_outbound(msg)
        except Exception:
            pass  # Progress is best-effort, don't crash worker

    async def _announce_result(
        self,
        task_id: str,
        label: str,
        task: str,
        result: str,
        origin: dict[str, str],
        status: str,
        model: str = "",
    ) -> None:
        """Announce the subagent result to the main agent via the message bus."""
        # Extract short model name (e.g. "claude-opus-4.5" from "openrouter/anthropic/claude-opus-4.5")
        short_model = model.split("/")[-1] if model else "unknown"
        status_text = f"completed successfully (model: {short_model})" if status == "ok" else f"failed (model: {short_model})"

        announce_content = f"""[Subagent '{label}' {status_text}]

Task: {task}

Result:
{result}

Summarize this naturally for the user. Keep it brief (1-2 sentences). Do not mention technical details like "subagent" or task IDs."""

        msg = InboundMessage(
            channel="system",
            sender_id="subagent",
            chat_id=f"{origin['channel']}:{origin['chat_id']}",
            content=announce_content,
        )

        await self.bus.publish_inbound(msg)
        logger.debug(
            f"Subagent [{task_id}] announced result to "
            f"{origin['channel']}:{origin['chat_id']}"
        )

    def _build_subagent_prompt(self, task: str) -> str:
        """Build a focused system prompt for the subagent."""
        from datetime import datetime
        import time as _time
        now = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
        tz = _time.strftime("%Z") or "UTC"

        return f"""# Subagent

## Current Time
{now} ({tz})

You are a subagent spawned by the main agent to complete a specific task.

## Rules
1. Stay focused - complete only the assigned task, nothing else
2. Your final response will be reported back to the main agent
3. Do not initiate conversations or take on side tasks
4. Be concise but informative in your findings

## What You Can Do
- Read and write files in the workspace
- Execute shell commands
- Search the web and fetch web pages
- Complete the task thoroughly

## What You Cannot Do
- Send messages directly to users (no message tool available)
- Spawn other subagents
- Access the main agent's conversation history

## Workspace
Your workspace is at: {self.workspace}
Skills are available at: {self.workspace}/skills/ (read SKILL.md files as needed)

When you have completed the task, provide a clear summary of your findings or actions."""

    def get_running_count(self) -> int:
        """Return the number of currently running subagents."""
        return len(self._running_tasks)
