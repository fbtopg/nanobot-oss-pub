# nanobot-oss-pub

An autonomous AI agent framework built for delegation-first orchestration of multi-step tasks via Telegram and extensible interfaces.

## Overview

nanobot-oss-pub is a production-ready autonomous agent framework that enables:

- **Delegation-First Architecture**: Tasks are decomposed and delegated to specialized sub-agents
- **Multi-Interface Support**: Telegram bot interface with extensible webhook/API capabilities
- **LLM-Native Design**: Built on LiteLLM for multi-provider support (OpenAI, Anthropic, local models)
- **Persistent State**: SQLite-backed conversation and task state management
- **Async-First**: Built on asyncio for high-throughput concurrent operations

## Quick Start

### Prerequisites

- Python >= 3.11
- pip or hatch
- (Optional) Docker & Docker Compose

### Installation

```bash
# Clone the repository
git clone https://github.com/fbtopg/nanobot-oss-pub.git
cd nanobot-oss-pub

# Install with hatch
pip install hatch
hatch env create
hatch shell

# Or install with pip
pip install -e ".[dev]"
```

### Configuration

```bash
# Copy example environment file
cp .env.example .env

# Edit .env with your settings
# Required: TELEGRAM_BOT_TOKEN, LLM_API_KEY
```

### Running

```bash
# Run directly
python -m nanobot

# Or with Docker Compose
docker-compose up -d
```

## Architecture

```
nanobot-oss-pub/
├── src/nanobot/           # Core application code
│   ├── __init__.py
│   ├── __main__.py        # CLI entry point
│   ├── agent/             # Agent and sub-agent logic
│   ├── config.py          # Pydantic settings
│   ├── db/                # Database models and connection
│   ├── interfaces/        # I/O interfaces (Telegram, HTTP)
│   ├── llm/               # LLM client and tool definitions
│   ├── models/            # Pydantic models
│   └── utils/             # Utilities
├── tests/                 # Test suite
├── docs/                  # Documentation
├── systemd/               # System service files
├── data/                  # Persistent data (SQLite, logs)
└── scripts/               # Utility scripts
```

### Core Components

1. **Orchestrator**: Top-level agent that receives requests and delegates to sub-agents
2. **Sub-Agents**: Specialized agents (research, code, analysis, etc.) that execute tasks
3. **Interface Layer**: Handles Telegram messages, webhooks, and future API endpoints
4. **LLM Client**: Unified interface to multiple LLM providers via LiteLLM
5. **State Manager**: Persists conversation context and task progress in SQLite

## Development

```bash
# Run tests
hatch run test

# Run type checking
hatch run typecheck

# Run linting
hatch run lint

# Format code
hatch run format
```

## License

MIT License - see [LICENSE](LICENSE) for details.

## Contributing

Contributions are welcome! Please read our [Contributing Guide](docs/CONTRIBUTING.md) for details.
