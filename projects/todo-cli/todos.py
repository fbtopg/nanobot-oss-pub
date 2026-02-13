"""
Business logic for Todo CLI app.
"""
from datetime import datetime
from typing import List, Optional

from sqlalchemy import or_
from rich.console import Console
from rich.table import Table
from rich import box

from database import get_session, Todo, Priority, init_db


console = Console()


class TodoService:
    """Service class for todo operations."""
    
    def __init__(self):
        init_db()
        self.session = get_session()
    
    def add(self, description: str, priority: str = "medium") -> Optional[Todo]:
        """Add a new todo item."""
        try:
            priority_enum = Priority(priority.lower())
        except ValueError:
            console.print(f"[red]Error: Invalid priority '{priority}'. Use high, medium, or low.[/red]")
            return None
        
        try:
            todo = Todo(
                description=description,
                priority=priority_enum
            )
            self.session.add(todo)
            self.session.commit()
            self.session.refresh(todo)
            console.print(f"[green]✓ Added todo #{todo.id}: {description}[/green]")
            return todo
        except Exception as e:
            self.session.rollback()
            console.print(f"[red]Error adding todo: {e}[/red]")
            return None
    
    def remove(self, todo_id: int) -> bool:
        """Remove a todo by ID."""
        try:
            todo = self.session.get(Todo, todo_id)
            if not todo:
                console.print(f"[red]Error: Todo #{todo_id} not found.[/red]")
                return False
            
            self.session.delete(todo)
            self.session.commit()
            console.print(f"[green]✓ Removed todo #{todo_id}[/green]")
            return True
        except Exception as e:
            self.session.rollback()
            console.print(f"[red]Error removing todo: {e}[/red]")
            return False
    
    def mark_done(self, todo_id: int) -> bool:
        """Mark a todo as completed."""
        try:
            todo = self.session.get(Todo, todo_id)
            if not todo:
                console.print(f"[red]Error: Todo #{todo_id} not found.[/red]")
                return False
            
            if todo.completed:
                console.print(f"[yellow]Todo #{todo_id} is already completed.[/yellow]")
                return False
            
            todo.completed = True
            todo.completed_at = datetime.utcnow()
            self.session.commit()
            console.print(f"[green]✓ Marked todo #{todo_id} as done: {todo.description}[/green]")
            return True
        except Exception as e:
            self.session.rollback()
            console.print(f"[red]Error marking todo as done: {e}[/red]")
            return False
    
    def list(self, filter_status: str = "pending") -> List[Todo]:
        """List todos with optional filtering."""
        try:
            query = self.session.query(Todo)
            
            if filter_status == "done":
                query = query.filter(Todo.completed == True)
                title = "Completed Todos"
            elif filter_status == "pending":
                query = query.filter(Todo.completed == False)
                title = "Pending Todos"
            else:  # all
                title = "All Todos"
            
            todos = query.order_by(Todo.created_at.desc()).all()
            self._display_todos(todos, title)
            return todos
        except Exception as e:
            console.print(f"[red]Error listing todos: {e}[/red]")
            return []
    
    def search(self, query: str) -> List[Todo]:
        """Search todos by text."""
        try:
            search_term = f"%{query}%"
            todos = self.session.query(Todo).filter(
                Todo.description.ilike(search_term)
            ).order_by(Todo.created_at.desc()).all()
            
            self._display_todos(todos, f'Search Results for "{query}"')
            return todos
        except Exception as e:
            console.print(f"[red]Error searching todos: {e}[/red]")
            return []
    
    def _display_todos(self, todos: List[Todo], title: str) -> None:
        """Display todos in a formatted table."""
        if not todos:
            console.print(f"[dim]No todos found.[/dim]")
            return
        
        table = Table(
            title=f"[bold]{title}[/bold]",
            box=box.ROUNDED,
            show_header=True,
            header_style="bold magenta"
        )
        
        table.add_column("ID", style="cyan", width=4, justify="right")
        table.add_column("Status", width=6, justify="center")
        table.add_column("Priority", width=8, justify="center")
        table.add_column("Description", min_width=30)
        table.add_column("Created", width=19)
        
        for todo in todos:
            # Status styling
            if todo.completed:
                status = "[dim]✓ Done[/dim]"
                desc_style = "dim"
            else:
                status = "[white]○ Pending[/white]"
                desc_style = "white"
            
            # Priority styling
            if todo.priority == Priority.HIGH:
                priority = "[bold red]HIGH[/bold red]"
            elif todo.priority == Priority.MEDIUM:
                priority = "[yellow]MED[/yellow]"
            else:
                priority = "[green]LOW[/green]"
            
            # Format dates
            created = todo.created_at.strftime("%Y-%m-%d %H:%M")
            
            table.add_row(
                str(todo.id),
                status,
                priority,
                f"[{desc_style}]{todo.description}[/{desc_style}]",
                created
            )
        
        console.print(table)
        console.print(f"[dim]Total: {len(todos)} todos[/dim]")
    
    def close(self) -> None:
        """Close the database session."""
        self.session.close()
