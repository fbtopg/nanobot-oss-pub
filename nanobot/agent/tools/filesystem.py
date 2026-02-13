#!/usr/bin/env python3
"""
File system tools for reading, writing, listing, and editing files.

This module provides safe file system operations with path validation,
size limits, and proper error handling.
"""

import os
import re
from pathlib import Path
from typing import Any, List, Optional, Union

from .base import Tool, ToolResult, tool


# Constants
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
MAX_FILES_PER_LIST = 1000
FORBIDDEN_PATTERNS = [
    r'\.{0,2}/$',  # Denies absolute paths and parent directory references
    r'\.{0,2}/\.\.(/|$)',  # Denies paths containing ..
]


def validate_path(path: str, base_dir: Optional[Path] = None) -> tuple[Path, Optional[str]]:
    """
    Validate a file path for safety.
    
    Args:
        path: The path to validate
        base_dir: Optional base directory to resolve relative paths against
        
    Returns:
        Tuple of (resolved_path, error_message)
        error_message is None if path is valid
    """
    if not path:
        return Path(), "Path cannot be empty"
    
    # Check for forbidden patterns
    for pattern in FORBIDDEN_PATTERNS:
        if re.search(pattern, path):
            return Path(), f"Path contains forbidden pattern: {path}"
    
    try:
        # Resolve to absolute path
        if base_dir:
            full_path = (base_dir / path).resolve()
        else:
            full_path = Path(path).resolve()
    except Exception as e:
        return Path(), f"Invalid path: {str(e)}"
    
    return full_path, None


@tool(category="filesystem")
class ReadFile(Tool):
    """Read the contents of a file."""
    
    name = "read_file"
    description = "Read the contents of a file at the given path."
    
    async def validate_args(self, path: str, **kwargs) -> Optional[str]:
        """Validate file path before reading."""
        full_path, error = validate_path(path)
        if error:
            return error
        
        if not full_path.exists():
            return f"File not found: {path}"
        
        if not full_path.is_file():
            return f"Path is not a file: {path}"
        
        # Check file size
        try:
            size = full_path.stat().st_size
            if size > MAX_FILE_SIZE:
                return f"File too large ({size} bytes > {MAX_FILE_SIZE} bytes limit)"
        except Exception as e:
            return f"Cannot access file: {str(e)}"
        
        return None
    
    async def execute(self, path: str, encoding: str = "utf-8", **kwargs) -> ToolResult:
        """
        Read file contents.
        
        Args:
            path: The file path to read
            encoding: File encoding (default: utf-8)
            
        Returns:
            ToolResult with file contents or error
        """
        full_path, error = validate_path(path)
        if error:
            return ToolResult.error(error)
        
        try:
            content = full_path.read_text(encoding=encoding)
            return ToolResult.ok({
                "path": str(full_path),
                "content": content,
                "size": len(content),
            })
        except UnicodeDecodeError:
            # Try reading as binary
            try:
                binary_content = full_path.read_bytes()
                return ToolResult.ok({
                    "path": str(full_path),
                    "content": f"<Binary file, {len(binary_content)} bytes>",
                    "size": len(binary_content),
                    "binary": True,
                })
            except Exception as e:
                return ToolResult.error(f"Failed to read file: {str(e)}")
        except Exception as e:
            return ToolResult.error(f"Failed to read file: {str(e)}")


@tool(category="filesystem", requires_confirmation=True)
class WriteFile(Tool):
    """Write content to a file."""
    
    name = "write_file"
    description = "Write content to a file at the given path. Creates parent directories if needed."
    
    async def validate_args(
        self, 
        path: str, 
        content: str,
        overwrite: bool = False,
        **kwargs
    ) -> Optional[str]:
        """Validate file path and options before writing."""
        full_path, error = validate_path(path)
        if error:
            return error
        
        # Check if exists and overwrite
        if full_path.exists() and not overwrite:
            return f"File already exists (use overwrite=True to replace): {path}"
        
        if full_path.exists() and not full_path.is_file():
            return f"Path exists but is not a file: {path}"
        
        # Check content size
        if len(content) > MAX_FILE_SIZE:
            return f"Content too large ({len(content)} bytes > {MAX_FILE_SIZE} bytes limit)"
        
        return None
    
    async def execute(
        self, 
        path: str, 
        content: str,
        encoding: str = "utf-8",
        overwrite: bool = False,
        **kwargs
    ) -> ToolResult:
        """
        Write content to a file.
        
        Args:
            path: The file path to write to
            content: The content to write
            encoding: File encoding (default: utf-8)
            overwrite: Whether to overwrite existing files
            
        Returns:
            ToolResult with success status
        """
        full_path, error = validate_path(path)
        if error:
            return ToolResult.error(error)
        
        try:
            # Create parent directories
            full_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Write the file
            full_path.write_text(content, encoding=encoding)
            
            return ToolResult.ok({
                "path": str(full_path),
                "bytes_written": len(content.encode(encoding)),
                "created": not full_path.exists(),
            })
        except Exception as e:
            return ToolResult.error(f"Failed to write file: {str(e)}")


@tool(category="filesystem")
class ListDir(Tool):
    """List directory contents."""
    
    name = "list_dir"
    description = "List the contents of a directory."
    
    async def validate_args(self, path: str, **kwargs) -> Optional[str]:
        """Validate directory path before listing."""
        full_path, error = validate_path(path)
        if error:
            return error
        
        if not full_path.exists():
            return f"Directory not found: {path}"
        
        if not full_path.is_dir():
            return f"Path is not a directory: {path}"
        
        return None
    
    async def execute(
        self, 
        path: str,
        recursive: bool = False,
        include_hidden: bool = False,
        **kwargs
    ) -> ToolResult:
        """
        List directory contents.
        
        Args:
            path: The directory path to list
            recursive: Whether to list recursively (default: False)
            include_hidden: Whether to include hidden files (default: False)
            
        Returns:
            ToolResult with directory contents
        """
        full_path, error = validate_path(path)
        if error:
            return ToolResult.error(error)
        
        try:
            entries = []
            
            if recursive:
                # Recursive listing with depth limit
                max_depth = 5
                for root, dirs, files in os.walk(full_path):
                    # Calculate depth
                    depth = len(Path(root).relative_to(full_path).parts)
                    if depth > max_depth:
                        # Skip deeper levels
                        dirs[:] = []
                        continue
                    
                    current_dir = Path(root)
                    rel_path = current_dir.relative_to(full_path) if current_dir != full_path else "."
                    
                    for d in sorted(dirs):
                        if not include_hidden and d.startswith('.'):
                            continue
                        entry_path = current_dir / d
                        entries.append({
                            "name": d,
                            "path": str(entry_path.relative_to(full_path) if full_path != entry_path else "."),
                            "type": "directory",
                            "size": None,
                        })
                    
                    for f in sorted(files):
                        if not include_hidden and f.startswith('.'):
                            continue
                        entry_path = current_dir / f
                        try:
                            size = entry_path.stat().st_size
                        except:
                            size = None
                        entries.append({
                            "name": f,
                            "path": str(entry_path.relative_to(full_path)),
                            "type": "file",
                            "size": size,
                        })
                        
                        if len(entries) >= MAX_FILES_PER_LIST:
                            break
                    
                    if len(entries) >= MAX_FILES_PER_LIST:
                        break
            else:
                # Simple listing
                for entry in sorted(full_path.iterdir()):
                    if not include_hidden and entry.name.startswith('.'):
                        continue
                    
                    try:
                        is_dir = entry.is_dir()
                        size = entry.stat().st_size if not is_dir else None
                    except:
                        is_dir = False
                        size = None
                    
                    entries.append({
                        "name": entry.name,
                        "path": str(entry.relative_to(full_path)),
                        "type": "directory" if is_dir else "file",
                        "size": size,
                    })
            
            return ToolResult.ok({
                "path": str(full_path),
                "entries": entries,
                "total": len(entries),
            })
            
        except Exception as e:
            return ToolResult.error(f"Failed to list directory: {str(e)}")


@tool(category="filesystem", requires_confirmation=True)
class EditFile(Tool):
    """Edit a file by replacing text."""
    
    name = "edit_file"
    description = "Edit a file by replacing old_text with new_text. The old_text must exist exactly in the file."
    
    async def validate_args(
        self,
        path: str,
        old_text: str,
        new_text: str,
        **kwargs
    ) -> Optional[str]:
        """Validate edit parameters."""
        full_path, error = validate_path(path)
        if error:
            return error
        
        if not full_path.exists():
            return f"File not found: {path}"
        
        if not full_path.is_file():
            return f"Path is not a file: {path}"
        
        if not old_text:
            return "old_text cannot be empty"
        
        # Check file size
        try:
            size = full_path.stat().st_size
            if size > MAX_FILE_SIZE:
                return f"File too large ({size} bytes > {MAX_FILE_SIZE} bytes limit)"
        except Exception as e:
            return f"Cannot access file: {str(e)}"
        
        # Check that old_text exists in file
        try:
            content = full_path.read_text()
            if old_text not in content:
                return f"old_text not found in file: {path}"
            if content.count(old_text) > 1:
                return f"old_text appears multiple times in file, replacement would be ambiguous: {path}"
        except Exception as e:
            return f"Cannot read file to verify old_text: {str(e)}"
        
        return None
    
    async def execute(
        self,
        path: str,
        old_text: str,
        new_text: str,
        **kwargs
    ) -> ToolResult:
        """
        Edit a file by replacing text.
        
        Args:
            path: The file path to edit
            old_text: The exact text to find and replace
            new_text: The text to replace with
            
        Returns:
            ToolResult with edit results
        """
        full_path, error = validate_path(path)
        if error:
            return ToolResult.error(error)
        
        try:
            content = full_path.read_text()
            
            if old_text not in content:
                return ToolResult.error(f"old_text not found in file")
            
            # Perform the replacement
            new_content = content.replace(old_text, new_text, 1)
            
            # Write back
            full_path.write_text(new_content)
            
            return ToolResult.ok({
                "path": str(full_path),
                "old_length": len(old_text),
                "new_length": len(new_text),
                "file_size_before": len(content),
                "file_size_after": len(new_content),
            })
            
        except Exception as e:
            return ToolResult.error(f"Failed to edit file: {str(e)}")


@tool(category="filesystem", requires_confirmation=True, dangerous=True)
class DeleteFile(Tool):
    """Delete a file or directory."""
    
    name = "delete"
    description = "Delete a file or directory at the given path."
    
    async def validate_args(self, path: str, **kwargs) -> Optional[str]:
        """Validate path before deletion."""
        full_path, error = validate_path(path)
        if error:
            return error
        
        if not full_path.exists():
            return f"Path not found: {path}"
        
        return None
    
    async def execute(
        self,
        path: str,
        recursive: bool = False,
        **kwargs
    ) -> ToolResult:
        """
        Delete a file or directory.
        
        Args:
            path: The path to delete
            recursive: Whether to delete directories recursively
            
        Returns:
            ToolResult with deletion status
        """
        full_path, error = validate_path(path)
        if error:
            return ToolResult.error(error)
        
        try:
            import shutil
            
            if full_path.is_file():
                full_path.unlink()
                return ToolResult.ok({
                    "path": str(full_path),
                    "deleted": True,
                    "type": "file",
                })
            elif full_path.is_dir():
                if not recursive:
                    return ToolResult.error(
                        "Path is a directory. Use recursive=True to delete directories."
                    )
                shutil.rmtree(full_path)
                return ToolResult.ok({
                    "path": str(full_path),
                    "deleted": True,
                    "type": "directory",
                })
            else:
                return ToolResult.error("Path is neither a file nor directory")
                
        except Exception as e:
            return ToolResult.error(f"Failed to delete: {str(e)}")
