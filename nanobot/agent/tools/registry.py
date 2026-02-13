#!/usr/bin/env python3
"""
Tool registry with discovery and management capabilities.

This module provides a central registry for all tools, including:
- Tool registration and lookup
- Automatic discovery from modules
- Tool set management (for different agent types)
- Permission and safety checking
"""

import importlib
import inspect
import pkgutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Type, Union

from .base import Tool, ToolMetadata, ToolResult


class ToolRegistry:
    """
    Central registry for managing and accessing tools.
    
    The registry maintains a mapping of tool names to tool instances
    and provides methods for registration, lookup, and discovery.
    """
    
    def __init__(self):
        self._tools: Dict[str, Tool] = {}
        self._metadata: Dict[str, ToolMetadata] = {}
        self._categories: Dict[str, Set[str]] = {}
        self._dangerous_tools: Set[str] = set()
        self._confirmation_required: Set[str] = set()
    
    def register(self, tool: Tool) -> None:
        """
        Register a tool instance.
        
        Args:
            tool: The tool instance to register
            
        Raises:
            ValueError: If a tool with the same name is already registered
        """
        name = tool.name
        
        if name in self._tools:
            raise ValueError(f"Tool '{name}' is already registered")
        
        # Store the tool and its metadata
        self._tools[name] = tool
        metadata = tool.get_metadata()
        self._metadata[name] = metadata
        
        # Categorize
        category = metadata.category
        if category not in self._categories:
            self._categories[category] = set()
        self._categories[category].add(name)
        
        # Track special flags
        if metadata.dangerous:
            self._dangerous_tools.add(name)
        if metadata.requires_confirmation:
            self._confirmation_required.add(name)
    
    def unregister(self, name: str) -> bool:
        """
        Unregister a tool by name.
        
        Args:
            name: The name of the tool to unregister
            
        Returns:
            True if the tool was found and removed, False otherwise
        """
        if name not in self._tools:
            return False
        
        tool = self._tools[name]
        metadata = self._metadata[name]
        
        # Remove from all tracking structures
        del self._tools[name]
        del self._metadata[name]
        
        self._categories[metadata.category].discard(name)
        self._dangerous_tools.discard(name)
        self._confirmation_required.discard(name)
        
        return True
    
    def get(self, name: str) -> Optional[Tool]:
        """
        Get a tool by name.
        
        Args:
            name: The name of the tool
            
        Returns:
            The tool instance, or None if not found
        """
        return self._tools.get(name)
    
    def get_metadata(self, name: str) -> Optional[ToolMetadata]:
        """
        Get metadata for a tool.
        
        Args:
            name: The name of the tool
            
        Returns:
            The tool metadata, or None if not found
        """
        return self._metadata.get(name)
    
    def list_tools(self, category: Optional[str] = None) -> List[str]:
        """
        List all registered tool names.
        
        Args:
            category: If provided, only list tools in this category
            
        Returns:
            List of tool names
        """
        if category:
            return sorted(self._categories.get(category, set()))
        return sorted(self._tools.keys())
    
    def list_categories(self) -> List[str]:
        """
        List all tool categories.
        
        Returns:
            List of category names
        """
        return sorted(self._categories.keys())
    
    def get_tools_by_category(self, category: str) -> List[Tool]:
        """
        Get all tools in a category.
        
        Args:
            category: The category name
            
        Returns:
            List of tool instances
        """
        names = self._categories.get(category, set())
        return [self._tools[name] for name in names if name in self._tools]
    
    def is_dangerous(self, name: str) -> bool:
        """Check if a tool is marked as dangerous."""
        return name in self._dangerous_tools
    
    def requires_confirmation(self, name: str) -> bool:
        """Check if a tool requires user confirmation."""
        return name in self._confirmation_required
    
    def to_dict(self) -> Dict[str, Any]:
        """Export registry contents as a dictionary."""
        return {
            "tools": {
                name: metadata.to_dict()
                for name, metadata in self._metadata.items()
            },
            "categories": {
                cat: list(tools) for cat, tools in self._categories.items()
            },
            "dangerous_tools": list(self._dangerous_tools),
            "confirmation_required": list(self._confirmation_required),
        }


class ToolSet:
    """
    A curated set of tools for a specific purpose.
    
    ToolSets are used to restrict which tools are available to different
    agent types (e.g., workers shouldn't have spawn tool).
    """
    
    def __init__(self, registry: ToolRegistry, allowed_tools: Optional[List[str]] = None):
        """
        Create a tool set.
        
        Args:
            registry: The parent tool registry
            allowed_tools: List of allowed tool names, or None for all
        """
        self._registry = registry
        self._allowed = set(allowed_tools) if allowed_tools else None
    
    def get(self, name: str) -> Optional[Tool]:
        """Get a tool if it's in this set."""
        if self._allowed is not None and name not in self._allowed:
            return None
        return self._registry.get(name)
    
    def list_tools(self) -> List[str]:
        """List tools in this set."""
        all_tools = self._registry.list_tools()
        if self._allowed is None:
            return all_tools
        return sorted([t for t in all_tools if t in self._allowed])
    
    def has_tool(self, name: str) -> bool:
        """Check if a tool is in this set."""
        if self._allowed is not None and name not in self._allowed:
            return False
        return self._registry.get(name) is not None
    
    def get_metadata(self, name: str) -> Optional[ToolMetadata]:
        """Get metadata for a tool in this set."""
        if not self.has_tool(name):
            return None
        return self._registry.get_metadata(name)


def discover_tools(package_path: Union[str, Path]) -> List[Type[Tool]]:
    """
    Discover Tool classes in a package.
    
    Args:
        package_path: Path to the package to scan
        
    Returns:
        List of Tool subclasses found
    """
    tools: List[Type[Tool]] = []
    package_path = Path(package_path)
    
    if not package_path.exists():
        return tools
    
    # Get the package name from the path
    package_name = package_path.name
    
    for _, module_name, is_pkg in pkgutil.iter_modules([str(package_path)]):
        if is_pkg:
            continue
        
        try:
            # Import the module
            full_module_name = f"{package_name}.{module_name}"
            module = importlib.import_module(full_module_name)
            
            # Find Tool subclasses
            for name, obj in inspect.getmembers(module):
                if (inspect.isclass(obj) and 
                    issubclass(obj, Tool) and 
                    obj is not Tool and
                    not inspect.isabstract(obj)):
                    tools.append(obj)
                    
        except Exception as e:
            # Log but don't fail on import errors
            print(f"Warning: Could not import {module_name}: {e}")
            continue
    
    return tools


# Global registry instance
_global_registry: Optional[ToolRegistry] = None


def get_global_registry() -> ToolRegistry:
    """Get or create the global tool registry."""
    global _global_registry
    if _global_registry is None:
        _global_registry = ToolRegistry()
    return _global_registry


def reset_global_registry() -> None:
    """Reset the global registry (useful for testing)."""
    global _global_registry
    _global_registry = None
