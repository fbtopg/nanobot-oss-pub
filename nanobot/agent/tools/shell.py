#!/usr/bin/env python3
"""
Shell command execution tools with safety limits.

This module provides controlled shell command execution with:
- Timeout limits
- Output size limits
- Working directory restrictions
- Dangerous command detection
"""

import asyncio
import os
import re
import shlex
from pathlib import Path
from typing import Any, List, Optional, Set, Union

from .base import Tool, ToolResult, tool


# Safety constants
DEFAULT_TIMEOUT = 60  # seconds
MAX_TIMEOUT = 300  # 5 minutes max
MAX_OUTPUT_SIZE = 1024 * 1024  # 1MB output limit
MAX_OUTPUT_LINES = 10000  # Max lines to return

# Dangerous command patterns (partial list)
DANGEROUS_PATTERNS = [
    # System destruction
    r'\brm\s+-rf\s+/\b',
    r'\bmkfs\.',
    r'\bdd\s+if=.*of=/dev/',
    r'\b:(){ :|:& };:',  # Fork bomb
    
    # Privilege escalation
    r'\bsudo\s+',
    r'\bsu\s+-',
    
    # Network dangers
    r'\bwget\s+.*\|.*sh',
    r'\bcurl\s+.*\|.*sh',
    r'\bnc\s+-[eLl]',
    
    # Data exfiltration
    r'\bscp\s+',
    r'\brsync\s+.*::',
]

# Commands that require confirmation
CONFIRMATION_COMMANDS = [
    'rm', 'rmdir', 'mv', 'cp', 'chmod', 'chown',
    'git reset', 'git clean', 'git push --force',
    'docker', 'kubectl delete',
]


def is_dangerous_command(command: str) -> tuple[bool, Optional[str]]:
    """
    Check if a command is potentially dangerous.
    
    Args:
        command: The command string to check
        
    Returns:
        Tuple of (is_dangerous, reason)
    """
    # Normalize command for checking
    normalized = command.strip().lower()
    
    for pattern in DANGEROUS_PATTERNS:
        if re.search(pattern, normalized, re.IGNORECASE):
            return True, f"Command matches dangerous pattern: {pattern}"
    
    return False, None


def requires_confirmation(command: str) -> bool:
    """Check if a command requires user confirmation."""
    normalized = command.strip().lower()
    
    for cmd in CONFIRMATION_COMMANDS:
        if normalized.startswith(cmd.lower()):
            return True
    
    return False


def validate_timeout(timeout: Optional[int]) -> int:
    """Validate and clamp timeout value."""
    if timeout is None:
        return DEFAULT_TIMEOUT
    
    timeout = max(1, min(timeout, MAX_TIMEOUT))
    return timeout


@tool(category="shell", dangerous=True)
class ExecuteCommand(Tool):
    """Execute a shell command with safety limits."""
    
    name = "exec"
    description = "Execute a shell command and return its output. Use with caution."
    
    async def validate_args(
        self,
        command: str,
        timeout: Optional[int] = None,
        working_dir: Optional[str] = None,
        **kwargs
    ) -> Optional[str]:
        """Validate command before execution."""
        if not command or not command.strip():
            return "Command cannot be empty"
        
        # Check for dangerous commands
        is_dangerous, reason = is_dangerous_command(command)
        if is_dangerous:
            return f"Dangerous command detected: {reason}"
        
        # Validate working directory
        if working_dir:
            wd_path = Path(working_dir).resolve()
            if not wd_path.exists():
                return f"Working directory not found: {working_dir}"
            if not wd_path.is_dir():
                return f"Working directory is not a directory: {working_dir}"
        
        return None
    
    async def execute(
        self,
        command: str,
        timeout: Optional[int] = None,
        working_dir: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        **kwargs
    ) -> ToolResult:
        """
        Execute a shell command.
        
        Args:
            command: The shell command to execute
            timeout: Maximum execution time in seconds (default: 60, max: 300)
            working_dir: Working directory for the command
            env: Additional environment variables
            
        Returns:
            ToolResult with stdout, stderr, and return code
        """
        timeout = validate_timeout(timeout)
        
        # Prepare environment
        cmd_env = os.environ.copy()
        if env:
            cmd_env.update(env)
        
        # Prepare working directory
        cwd = Path(working_dir).resolve() if working_dir else None
        
        try:
            # Execute the command
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=cmd_env,
                cwd=cwd,
            )
            
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                return ToolResult.error(f"Command timed out after {timeout} seconds")
            
            # Decode output
            stdout_str = stdout.decode('utf-8', errors='replace')
            stderr_str = stderr.decode('utf-8', errors='replace')
            
            # Truncate if too large
            if len(stdout_str) > MAX_OUTPUT_SIZE:
                stdout_str = stdout_str[:MAX_OUTPUT_SIZE] + "\n... (output truncated)"
            
            lines = stdout_str.split('\n')
            if len(lines) > MAX_OUTPUT_LINES:
                stdout_str = '\n'.join(lines[:MAX_OUTPUT_LINES]) + "\n... (output truncated)"
            
            return ToolResult.ok({
                "stdout": stdout_str,
                "stderr": stderr_str,
                "return_code": process.returncode,
                "command": command,
                "timed_out": False,
            })
            
        except Exception as e:
            return ToolResult.error(f"Failed to execute command: {str(e)}")


@tool(category="shell")
class ReadCommandOutput(Tool):
    """Read output from a command without executing (for testing)."""
    
    name = "read_command"
    description = "Parse and validate a command without executing it."
    
    async def execute(self, command: str, **kwargs) -> ToolResult:
        """
        Parse and analyze a command without executing.
        
        Args:
            command: The command to analyze
            
        Returns:
            ToolResult with command analysis
        """
        if not command:
            return ToolResult.error("Command cannot be empty")
        
        # Parse the command
        try:
            args = shlex.split(command)
        except ValueError as e:
            return ToolResult.error(f"Invalid command syntax: {str(e)}")
        
        # Analyze
        is_dangerous, reason = is_dangerous_command(command)
        needs_confirm = requires_confirmation(command)
        
        return ToolResult.ok({
            "command": command,
            "parsed_args": args,
            "is_dangerous": is_dangerous,
            "danger_reason": reason,
            "requires_confirmation": needs_confirm,
            "executable": not is_dangerous,
        })
