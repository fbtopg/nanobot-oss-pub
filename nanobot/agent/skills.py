"""
Skills - Skill Loading and Management

Manages agent skills including:
- Loading skill definitions from SKILL.md files
- Skill validation and registration
- Skill execution context
- Hot-reloading capabilities
"""

import ast
import json
import re
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass, field
from pathlib import Path
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class SkillType(Enum):
    """Types of skills."""
    FILESYSTEM = "filesystem"
    EXEC = "exec"
    WEB = "web"
    ANALYSIS = "analysis"
    CODE = "code"
    CUSTOM = "custom"


@dataclass
class Skill:
    """A registered skill with metadata."""
    name: str
    skill_type: SkillType
    description: str
    triggers: List[str]
    steps: List[Dict[str, Any]]
    working_dir: Optional[str] = None
    max_steps: int = 50
    
    # Loaded from analysis
    source_file: Optional[str] = None
    source_line: int = 0
    
    def matches_query(self, query: str) -> float:
        """
        Check if query matches this skill.
        
        Returns relevance score (0.0-1.0).
        """
        query_lower = query.lower()
        
        # Check triggers
        for trigger in self.triggers:
            if trigger.lower() in query_lower:
                return 1.0
        
        # Check description keywords
        desc_words = set(self.description.lower().split())
        query_words = set(query_lower.split())
        overlap = desc_words & query_words
        
        if overlap:
            return len(overlap) / len(desc_words) * 0.5
        
        return 0.0


@dataclass
class SkillRegistry:
    """Registry of loaded skills."""
    skills: Dict[str, Skill] = field(default_factory=dict)
    trigger_index: Dict[str, List[str]] = field(default_factory=dict)  # trigger -> skill names
    
    def get_by_trigger(self, trigger: str) -> List[Skill]:
        """Get skills matching a trigger."""
        skill_names = self.trigger_index.get(trigger.lower(), [])
        return [self.skills[name] for name in skill_names if name in self.skills]
    
    def search(self, query: str) -> List[Skill]:
        """Search for skills matching query."""
        matches = []
        for skill in self.skills.values():
            score = skill.matches_query(query)
            if score > 0:
                matches.append((skill, score))
        
        # Sort by relevance
        matches.sort(key=lambda x: x[1], reverse=True)
        return [s for s, _ in matches]


class SkillLoader:
    """
    Loads and manages agent skills from SKILL.md files.
    
    Skills are defined in markdown files with special sections
    that describe triggers, steps, and context.
    """
    
    def __init__(self, skills_dir: Path = Path("skills")):
        self.skills_dir = skills_dir
        self.registry = SkillRegistry()
        self._parsed_files: Dict[str, float] = {}  # file -> mtime
    
    def load_all(self) -> int:
        """
        Load all skills from the skills directory.
        
        Returns:
            Number of skills loaded
        """
        if not self.skills_dir.exists():
            logger.warning(f"Skills directory not found: {self.skills_dir}")
            return 0
        
        loaded_count = 0
        
        for skill_file in self.skills_dir.rglob("SKILL.md"):
            try:
                skill = self._parse_skill_file(skill_file)
                if skill:
                    self._register_skill(skill)
                    loaded_count += 1
                    self._parsed_files[str(skill_file)] = skill_file.stat().st_mtime
            except Exception as e:
                logger.error(f"Failed to load skill from {skill_file}: {e}")
        
        logger.info(f"Loaded {loaded_count} skills from {self.skills_dir}")
        return loaded_count
    
    def _parse_skill_file(self, skill_file: Path) -> Optional[Skill]:
        """Parse a SKILL.md file and extract skill definition."""
        with open(skill_file, 'r') as f:
            content = f.read()
        
        # Parse skill name from first heading
        name_match = re.search(r'^#\s+(.+)$', content, re.MULTILINE)
        if not name_match:
            logger.warning(f"No name found in {skill_file}")
            return None
        
        skill_name = name_match.group(1).strip()
        
        # Parse triggers section
        triggers = self._extract_list_section(content, "Triggers")
        
        # Parse steps
        steps = self._extract_steps(content)
        
        # Parse description
        description = self._extract_description(content)
        
        # Determine skill type
        skill_type = self._detect_skill_type(content, skill_file)
        
        # Parse optional fields
        working_dir = self._extract_field(content, "Working Directory")
        max_steps_str = self._extract_field(content, "Max Steps")
        max_steps = int(max_steps_str) if max_steps_str else 50
        
        return Skill(
            name=skill_name,
            skill_type=skill_type,
            description=description,
            triggers=triggers,
            steps=steps,
            working_dir=working_dir,
            max_steps=max_steps,
            source_file=str(skill_file),
        )
    
    def _extract_list_section(self, content: str, section_name: str) -> List[str]:
        """Extract a list section from markdown."""
        pattern = rf'##?\s*{re.escape(section_name)}\s*\n+((?:- .+\n?)+)'
        match = re.search(pattern, content, re.IGNORECASE)
        
        if not match:
            return []
        
        list_content = match.group(1)
        items = re.findall(r'^-\s*(.+)$', list_content, re.MULTILINE)
        return [item.strip() for item in items]
    
    def _extract_steps(self, content: str) -> List[Dict[str, Any]]:
        """Extract execution steps from code blocks."""
        steps = []
        
        # Find fenced code blocks
        pattern = r'```python\n(.*?)```'
        matches = re.finditer(pattern, content, re.DOTALL)
        
        for i, match in enumerate(matches):
            code = match.group(1).strip()
            steps.append({
                "step_number": i + 1,
                "type": "python",
                "code": code,
            })
        
        return steps
    
    def _extract_description(self, content: str) -> str:
        """Extract description from content."""
        # Look for Description section
        pattern = r'##?\s*Description\s*\n+([^#]+)'
        match = re.search(pattern, content, re.IGNORECASE)
        
        if match:
            return match.group(1).strip()
        
        # Fallback: first paragraph after heading
        lines = content.split('\n')
        for i, line in enumerate(lines):
            if line.startswith('#'):
                # Get next non-empty line
                for j in range(i + 1, len(lines)):
                    if lines[j].strip():
                        return lines[j].strip()
        
        return ""
    
    def _extract_field(self, content: str, field_name: str) -> Optional[str]:
        """Extract a single field value."""
        pattern = rf'{re.escape(field_name)}:\s*(.+)$'
        match = re.search(pattern, content, re.MULTILINE | re.IGNORECASE)
        return match.group(1).strip() if match else None
    
    def _detect_skill_type(self, content: str, skill_file: Path) -> SkillType:
        """Determine skill type from content and path."""
        # Check explicit type declaration
        type_match = re.search(r'Type:\s*(\w+)', content, re.IGNORECASE)
        if type_match:
            try:
                return SkillType(type_match.group(1).lower())
            except ValueError:
                pass
        
        # Infer from path
        path_str = str(skill_file).lower()
        if 'analyze' in path_str or 'analysis' in content.lower():
            return SkillType.ANALYSIS
        elif 'web' in path_str or 'search' in content.lower():
            return SkillType.WEB
        elif 'exec' in path_str or 'command' in content.lower():
            return SkillType.EXEC
        elif 'code' in path_str or 'develop' in content.lower():
            return SkillType.CODE
        elif 'file' in path_str:
            return SkillType.FILESYSTEM
        
        return SkillType.CUSTOM
    
    def _register_skill(self, skill: Skill) -> None:
        """Register a skill in the registry."""
        self.registry.skills[skill.name] = skill
        
        # Index triggers
        for trigger in skill.triggers:
            trigger_lower = trigger.lower()
            if trigger_lower not in self.registry.trigger_index:
                self.registry.trigger_index[trigger_lower] = []
            if skill.name not in self.registry.trigger_index[trigger_lower]:
                self.registry.trigger_index[trigger_lower].append(skill.name)
        
        logger.debug(f"Registered skill: {skill.name} ({skill.skill_type.value})")
    
    def reload_changed(self) -> int:
        """
        Reload skills that have been modified.
        
        Returns:
            Number of skills reloaded
        """
        reloaded = 0
        
        for skill_file in self.skills_dir.rglob("SKILL.md"):
            file_str = str(skill_file)
            current_mtime = skill_file.stat().st_mtime
            
            if file_str not in self._parsed_files:
                # New file
                try:
                    skill = self._parse_skill_file(skill_file)
                    if skill:
                        self._register_skill(skill)
                        self._parsed_files[file_str] = current_mtime
                        reloaded += 1
                except Exception as e:
                    logger.error(f"Failed to load new skill {skill_file}: {e}")
            
            elif current_mtime > self._parsed_files[file_str]:
                # Modified file
                try:
                    skill = self._parse_skill_file(skill_file)
                    if skill:
                        # Remove old triggers
                        old_skill = self.registry.skills.get(skill.name)
                        if old_skill:
                            for trigger in old_skill.triggers:
                                trigger_lower = trigger.lower()
                                if trigger_lower in self.registry.trigger_index:
                                    self.registry.trigger_index[trigger_lower].remove(skill.name)
                        
                        self._register_skill(skill)
                        self._parsed_files[file_str] = current_mtime
                        reloaded += 1
                        logger.info(f"Reloaded modified skill: {skill.name}")
                except Exception as e:
                    logger.error(f"Failed to reload skill {skill_file}: {e}")
        
        return reloaded
    
    def get_skill(self, name: str) -> Optional[Skill]:
        """Get a skill by name."""
        return self.registry.skills.get(name)
    
    def find_skill_for_query(self, query: str) -> Optional[Skill]:
        """
        Find the best matching skill for a query.
        
        Returns:
            Best matching skill or None
        """
        matches = self.registry.search(query)
        return matches[0] if matches else None
    
    def list_skills(self) -> List[Skill]:
        """List all registered skills."""
        return list(self.registry.skills.values())
    
    def get_skills_by_type(self, skill_type: SkillType) -> List[Skill]:
        """Get all skills of a specific type."""
        return [
            s for s in self.registry.skills.values()
            if s.skill_type == skill_type
        ]


class SkillExecutor:
    """
    Executes skills in a controlled environment.
    
    Provides:
    - Step-by-step execution
    - Error handling
    - Result collection
    """
    
    def __init__(self, skill: Skill, context: Dict[str, Any]):
        self.skill = skill
        self.context = context
        self.results: List[Dict[str, Any]] = []
        self.current_step = 0
        self.error: Optional[str] = None
    
    def can_execute(self) -> bool:
        """Check if skill can be executed."""
        return (
            self.current_step < len(self.skill.steps) and
            self.current_step < self.skill.max_steps
        )
    
    def execute_step(self) -> Dict[str, Any]:
        """
        Execute the next step.
        
        Returns:
            Step result dict
        """
        if not self.can_execute():
            return {
                "success": False,
                "error": "No more steps to execute",
            }
        
        step = self.skill.steps[self.current_step]
        self.current_step += 1
        
        try:
            if step["type"] == "python":
                result = self._execute_python(step["code"])
            else:
                result = {"success": False, "error": f"Unknown step type: {step['type']}"}
            
            self.results.append(result)
            return result
            
        except Exception as e:
            self.error = str(e)
            result = {"success": False, "error": str(e)}
            self.results.append(result)
            return result
    
    def _execute_python(self, code: str) -> Dict[str, Any]:
        """Execute Python code step."""
        # Create safe execution environment
        safe_globals = {
            "__builtins__": {
                "len": len,
                "range": range,
                "enumerate": enumerate,
                "zip": zip,
                "dict": dict,
                "list": list,
                "str": str,
                "int": int,
                "float": float,
                "print": print,
            }
        }
        safe_locals = self.context.copy()
        
        try:
            exec(code, safe_globals, safe_locals)
            return {
                "success": True,
                "output": safe_locals.get("__output__", None),
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
            }
    
    def execute_all(self) -> Dict[str, Any]:
        """Execute all remaining steps."""
        while self.can_execute() and not self.error:
            self.execute_step()
        
        return {
            "success": self.error is None,
            "steps_completed": self.current_step,
            "total_steps": len(self.skill.steps),
            "results": self.results,
            "error": self.error,
        }


# Singleton loader instance
_default_loader: Optional[SkillLoader] = None


def get_skill_loader(skills_dir: Path = Path("skills")) -> SkillLoader:
    """Get or create the default skill loader."""
    global _default_loader
    if _default_loader is None:
        _default_loader = SkillLoader(skills_dir)
        _default_loader.load_all()
    return _default_loader
