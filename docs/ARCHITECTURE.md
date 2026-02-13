# Architecture Overview

## System Components

```
┌─────────────────────────────────────────────────────────────┐
│                        User Layer                           │
│  ┌─────────────┐  ┌──────────────┐  ┌──────────────────┐   │
│  │  Telegram   │  │   HTTP API   │  │  Future: Slack   │   │
│  └──────┬──────┘  └──────┬───────┘  └─────────┬────────┘   │
└─────────┼────────────────┼────────────────────┼────────────┘
          └────────────────┴────────────────────┘
                              │
                    ┌─────────▼──────────┐
                    │   Interface Layer  │
                    │  (telegram.py,     │
                    │   web.py)          │
                    └─────────┬──────────┘
                              │
                    ┌─────────▼──────────┐
                    │    Orchestrator    │
                    │  (orchestrator.py) │
                    │  - Task planning   │
                    │  - Delegation      │
                    └─────────┬──────────┘
                              │
          ┌───────────────────┼───────────────────┐
          │                   │                   │
   ┌──────▼─────┐     ┌──────▼─────┐     ┌──────▼─────┐
   │ Sub-Agent  │     │ Sub-Agent  │     │ Sub-Agent  │
   │ (Research) │     │  (Code)    │     │ (Analysis) │
   └──────┬─────┘     └──────┬─────┘     └──────┬─────┘
          │                   │                   │
          └───────────────────┴───────────────────┘
                              │
                    ┌─────────▼──────────┐
                    │   Shared Services  │
                    │  ┌──────────────┐  │
                    │  │     LLM      │  │
                    │  │   (litellm)  │  │
                    │  └──────────────┘  │
                    │  ┌──────────────┐  │
                    │  │   Database   │  │
                    │  │  (sqlite)    │  │
                    │  └──────────────┘  │
                    └────────────────────┘
```

## Data Flow

1. User sends request via Telegram or HTTP API
2. Interface layer validates and formats the request
3. Orchestrator receives the request and analyzes it
4. If complex, task is decomposed and delegated to sub-agents
5. Sub-agents use LLM and tools to complete their tasks
6. Results are aggregated and returned to the user

## Module Responsibilities

- `config.py`: Centralized configuration management
- `db/`: Database models and connection management
- `interfaces/`: I/O handling (Telegram, HTTP)
- `agent/`: Agent logic (orchestrator, sub-agents)
- `llm/`: LLM client and tool definitions
- `models/`: Pydantic data models
