#!/usr/bin/env python3
"""
Tool base classes and decorators for the agent system.

This module defines the base Tool class and decorators used to create
typed, validated, and documented tools for agent tasks.
"""

import asyncio
import inspect
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Type, Union
from datetime import datetime


@dataclass
class ToolCall:
    """Represents a tool call request."""
    tool_name: str
    arguments: Dict[str, Any]
    call_id: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class ToolResult:
    """Represents the result of a tool execution."""
    success: bool
    data: Any
    error: Optional[str] = None
    duration_ms: Optional[float] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)
    
    @classmethod
    def ok(cls, data: Any, duration_ms: Optional[float] = None) -> "ToolResult":
        """Create a successful result."""
        return cls(success=True, data=data, duration_ms=duration_ms)
    
    @classmethod
    def error(cls, message: str, duration_ms: Optional[float] = None) -> "ToolResult":
        """Create an error result."""
        return cls(success=False, data=None, error=message, duration_ms=duration_ms)


class ToolMetadata:
    """Metadata for a tool."""
    
    def __init__(
        self,
        name: str,
        description: str,
        parameters: Dict[str, Any],
        returns: Dict[str, Any],
        category: str = "general",
        requires_confirmation: bool = False,
        dangerous: bool = False,
    ):
        self.name = name
        self.description = description
        self.parameters = parameters
        self.returns = returns
        self.category = category
        self.requires_confirmation = requires_confirmation
        self.dangerous = dangerous
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert metadata to dictionary format."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "returns": self.returns,
            "category": self.category,
            "requires_confirmation": self.requires_confirmation,
            "dangerous": self.dangerous,
        }


class Tool(ABC):
    """
    Abstract base class for all tools.
    
    Tools must implement the `execute` method and define their metadata.
    All tool operations are async to support I/O operations.
    """
    
    name: str
    description: str
    category: str = "general"
    requires_confirmation: bool = False
    dangerous: bool = False
    
    def __init__(self):
        self._validate_implementation()
    
    def _validate_implementation(self) -> None:
        """Validate that the tool is properly implemented."""
        if not hasattr(self, 'name') or not self.name:
            raise ValueError(f"Tool {self.__class__.__name__} must have a 'name' attribute")
        if not hasattr(self, 'description') or not self.description:
            raise ValueError(f"Tool {self.__class__.__name__} must have a 'description' attribute")
        
        # Check that execute is async
        if not asyncio.iscoroutinefunction(self.execute):
            raise ValueError(f"Tool {self.name} must have an async execute method")
    
    @abstractmethod
    async def execute(self, **kwargs: Any) -> ToolResult:
        """
        Execute the tool with the given arguments.
        
        Args:
            **kwargs: Tool-specific arguments
            
        Returns:
            ToolResult containing success status, data, and any error
        """
        pass
    
    def get_metadata(self) -> ToolMetadata:
        """Get tool metadata for documentation and API generation."""
        # Extract parameter information from execute signature
        sig = inspect.signature(self.execute)
        type_hints = getattr(self.execute, '__annotations__', {})
        
        parameters = {}
        for param_name, param in sig.parameters.items():
            if param_name == 'return':
                continue
            
            param_info = {
                "type": type_hints.get(param_name, Any).__name__ if param_name in type_hints else "Any",
                "required": param.default is inspect.Parameter.empty,
            }
            
            if param.default is not inspect.Parameter.empty and param.default is not None:
                param_info["default"] = param.default
            
            parameters[param_name] = param_info
        
        return_type = type_hints.get('return', Any).__name__ if 'return' in type_hints else "Any"
        
        return ToolMetadata(
            name=self.name,
            description=self.description,
            parameters=parameters,
            returns={"type": return_type},
            category=self.category,
            requires_confirmation=self.requires_confirmation,
            dangerous=self.dangerous,
        )
    
    async def validate_args(self, **kwargs: Any) -> Optional[str]:
        """
        Validate arguments before execution.
        
        Returns None if valid, or an error message if invalid.
        """
        return None
    
    async def safe_execute(self, **kwargs: Any) -> ToolResult:
        """
        Execute with validation, error handling, and timing.
        
        This is the main entry point for tool execution.
        """
        import time
        
        start_time = time.time()
        
        try:
            # Validate arguments
            validation_error = await self.validate_args(**kwargs)
            if validation_error:
                duration_ms = (time.time() - start_time) * 1000
                return ToolResult.error(f"Validation error: {validation_error}", duration_ms=duration_ms)
            
            # Execute the tool
            result = await self.execute(**kwargs)
            
            # Calculate duration if not set
            if result.duration_ms is None:
                result.duration_ms = (time.time() - start_time) * 1000
            
            return result
            
        except Exception as e:
            duration_ms = (time.time() - start_time) * 1000
            return ToolResult.error(f"{type(e).__name__}: {str(e)}", duration_ms=duration_ms)


def tool(category: str = "general", requires_confirmation: bool = False, dangerous: bool = False):
    """
    Decorator to mark a class as a tool.
    
    Args:
        category: Tool category for organization
        requires_confirmation: Whether this tool requires user confirmation
        dangerous: Whether this tool performs dangerous operations
    """
    def decorator(cls: Type[Tool]) -> Type[Tool]:
        cls.category = category
        cls.requires_confirmation = requires_confirmation
        cls.dangerous = dangerous
        
        # Ensure it inherits from Tool
        if not issubclass(cls, Tool):
            raise TypeError(f"Tool class {cls.__name__} must inherit from Tool")
        
        return cls
    return decorator


def param(name: str, description: str, required: bool = True, default: Any = None):
    """
    Decorator to add parameter documentation to tool execute method.
    
    This is a simple documentation decorator; actual validation should
    be done in validate_args or execute methods.
    """
    def decorator(func: Callable) -> Callable:
        if not hasattr(func, '__tool_params__'):
            func.__tool_params__ = {}  # type: ignore
        func.__tool_params__[name] = {  # type: ignore
            "description": description,
            "required": required,
            "default": default,
        }
        return func
    return decorator
