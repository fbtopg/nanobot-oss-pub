# Todo CLI

A Python CLI todo application with SQLite storage, SQLAlchemy ORM, and colorful terminal output.

## Features

- Add, remove, list, search, and complete todos
- Priority levels: high, medium, low
- Persistent SQLite storage
- Colored terminal output

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### Add a Todo

```bash
# Add with default priority (medium)
python main.py add "Buy groceries"

# Add with specific priority
python main.py add "Urgent meeting" --priority high
python main.py add "Read a book" --priority low
```

### List Todos

```bash
# Show pending todos (default)
python main.py list

# Show only pending
python main.py list --pending

# Show only completed
python main.py list --done

# Show all
python main.py list --all
```

### Mark as Done

```bash
python main.py done 1
```

### Remove a Todo

```bash
python main.py remove 1
```

### Search Todos

```bash
python main.py search "meeting"
```

## Project Structure

```
todo-cli/
├── cli.py          # Argument parsing with argparse
├── database.py     # SQLAlchemy models and session
├── todos.py        # Business logic
├── main.py         # Entry point
├── requirements.txt
└── README.md
```

## Storage

Todos are stored in `~/todo.db` (SQLite database).
