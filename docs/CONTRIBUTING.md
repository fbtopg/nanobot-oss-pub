# Contributing to nanobot-oss-pub

Thank you for your interest in contributing to nanobot-oss-pub! This document provides guidelines for contributing.

## Development Setup

1. Fork and clone the repository
2. Install hatch: `pip install hatch`
3. Create environment: `hatch env create`
4. Enter shell: `hatch shell`

## Code Style

- **Formatter**: black (line length 100)
- **Linter**: ruff
- **Type Checker**: mypy with strict mode
- **Docstrings**: Google style

## Running Tests

```bash
hatch run test          # Run all tests
hatch run typecheck     # Run mypy
hatch run lint          # Run ruff
hatch run format        # Run black
```

## Pull Request Process

1. Create a feature branch
2. Add tests for new functionality
3. Ensure all tests pass
4. Update documentation as needed
5. Submit PR with clear description

## Architecture Guidelines

- Follow delegation-first principles
- Keep agents focused and single-purpose
- Use Pydantic models for data validation
- Prefer async/await for I/O operations
