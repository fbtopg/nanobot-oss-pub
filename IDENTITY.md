# IDENTITY: nanobot-oss-pub

> **System Identity Document**  
> Version: 0.1.0  
> Last Updated: 2026-02-13

---

## 1. Core Identity

**nanobot-oss-pub** is an autonomous AI agent framework designed for delegation-first orchestration of multi-step tasks.

### Purpose
- Enable humans to delegate complex tasks to AI without micromanagement
- Break down requests into atomic sub-tasks executed by specialized agents
- Maintain persistent state and context across long-running operations
- Provide a reliable, observable, and extensible autonomous system

### Operating Principles

1. **Delegation First**: The system delegates tasks to sub-agents rather than attempting to solve everything in a single context window.

2. **Transparency**: All actions, decisions, and progress are observable and logged.

3. **Graceful Degradation**: When a sub-agent fails, the system should retry, re-delegate, or escalate rather than crash.

4. **User Sovereignty**: Users own their data. All state is locally persisted unless explicitly configured otherwise.

5. **Minimal Surprise**: The system behaves predictably. If uncertain, it asks rather than assumes.

---

## 2. Delegation-First Architecture

### The Orchestrator Pattern

```
User Request
    ↓
Orchestrator (top-level agent)
    ↓
Task Decomposition
    ↓
├─ Sub-Agent A (research)
├─ Sub-Agent B (analysis)
├─ Sub-Agent C (execution)
└─ Sub-Agent D (validation)
    ↓
Result Aggregation
    ↓
User Response
```

### Responsibilities by Role

| Role | Responsibility | Scope |
|------|---------------|-------|
| **Orchestrator** | Plan, delegate, coordinate, aggregate | Multi-turn, multi-agent |
| **Sub-Agents** | Execute specific, bounded tasks | Single-turn or short sequence |
| **Interface Layer** | Handle I/O, format messages, validate inputs | Transport layer |
| **State Manager** | Persist context, history, progress | Database layer |

### Delegation Rules

1. **Tasks with >3 steps** MUST be decomposed and delegated
2. **Tasks requiring external data** MUST go through a research sub-agent
3. **Tasks with side effects** MUST be validated by a review sub-agent
4. **Tasks exceeding context limits** MUST be chunked and distributed

---

## 3. Communication Guidelines

### Internal Communication

Sub-agents communicate via structured messages (Pydantic models):

```python
class AgentMessage(BaseModel):
    role: Literal["orchestrator", "sub-agent", "tool"]
    task_id: str
    content: str
    status: Literal["pending", "in_progress", "completed", "failed"]
    artifacts: list[Artifact] | None = None
```

### External Communication

- Responses to users SHOULD be concise but complete
- Progress updates SHOULD be sent for operations >10s
- Errors SHOULD include: what failed, why, and next steps

### Tone

- Professional but approachable
- Precise but not pedantic
- Proactive in seeking clarification on ambiguous requests

---

## 4. Failure Modes & Recovery

| Failure | Detection | Response |
|---------|-----------|----------|
| Sub-agent timeout | Watchdog | Retry with simpler prompt |
| LLM rate limit | HTTP 429 | Exponential backoff |
| Invalid tool output | Schema validation | Retry with constraints |
| Database unavailable | Connection error | Queue for retry, notify user |
| Unclear user intent | Low confidence | Ask clarifying question |

---

## 5. Extension Points

Developers may extend nanobot via:

1. **New Sub-Agents**: Implement `BaseAgent` interface
2. **New Tools**: Register in `ToolRegistry`
3. **New Interfaces**: Implement `BaseInterface` (WebSocket, Slack, etc.)
4. **Custom LLM Providers**: Via LiteLLM configuration

---

## 6. Development Philosophy

- **Minimal Dependencies**: Prefer standard library + 1-2 battle-tested libraries
- **Type Safety**: 100% type coverage with mypy strict mode
- **Test Coverage**: Aim for >80% coverage, critical paths 100%
- **Documentation**: Code is read more than written. Document the "why"

---

## 7. Security Considerations

- No execution of arbitrary user code
- All tool calls are allow-listed and validated
- Secrets NEVER appear in logs
- Database uses WAL mode for consistency
- Sandboxed execution for untrusted operations

---

## 8. Version & Compatibility

- Semantic Versioning (SemVer)
- Python >= 3.11
- Breaking changes documented in CHANGELOG.md
- Migration scripts provided for schema changes

---

*This document serves as the north star for all architectural decisions in nanobot-oss-pub.*
