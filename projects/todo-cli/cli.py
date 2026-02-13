"""
Command line interface for Todo CLI app.
"""
import argparse
import sys
from typing import List, Optional


class TodoCLI:
    """Command line argument parser for the Todo app."""
    
    def __init__(self):
        self.parser = argparse.ArgumentParser(
            prog="todo",
            description="A CLI todo application with SQLite storage",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog="""
Examples:
  %(prog)s add "Buy groceries"
  %(prog)s add "Urgent meeting" --priority high
  %(prog)s list
  %(prog)s list --done
  %(prog)s done 1
  %(prog)s remove 1
  %(prog)s search "meeting"
            """
        )
        
        self.subparsers = self.parser.add_subparsers(dest="command", help="Available commands")
        self._setup_parsers()
    
    def _setup_parsers(self) -> None:
        """Setup subparsers for each command."""
        
        # Add command
        add_parser = self.subparsers.add_parser(
            "add",
            help="Add a new todo"
        )
        add_parser.add_argument(
            "description",
            type=str,
            help="Todo description"
        )
        add_parser.add_argument(
            "--priority", "-p",
            type=str,
            choices=["high", "medium", "low"],
            default="medium",
            help="Priority level (default: medium)"
        )
        
        # Remove command
        remove_parser = self.subparsers.add_parser(
            "remove",
            help="Remove a todo by ID"
        )
        remove_parser.add_argument(
            "id",
            type=int,
            help="Todo ID to remove"
        )
        
        # List command
        list_parser = self.subparsers.add_parser(
            "list",
            help="List todos"
        )
        list_group = list_parser.add_mutually_exclusive_group()
        list_group.add_argument(
            "--done",
            action="store_true",
            help="Show only completed todos"
        )
        list_group.add_argument(
            "--pending",
            action="store_true",
            help="Show only pending todos (default)"
        )
        list_group.add_argument(
            "--all",
            action="store_true",
            help="Show all todos"
        )
        
        # Done command
        done_parser = self.subparsers.add_parser(
            "done",
            help="Mark a todo as completed"
        )
        done_parser.add_argument(
            "id",
            type=int,
            help="Todo ID to mark as done"
        )
        
        # Search command
        search_parser = self.subparsers.add_parser(
            "search",
            help="Search todos by text"
        )
        search_parser.add_argument(
            "query",
            type=str,
            help="Search query"
        )
    
    def parse(self, args: Optional[List[str]] = None) -> argparse.Namespace:
        """Parse command line arguments."""
        parsed = self.parser.parse_args(args)
        
        # Default to list --pending if no command given
        if not parsed.command:
            self.parser.print_help()
            sys.exit(0)
        
        return parsed
    
    def get_list_filter(self, args: argparse.Namespace) -> str:
        """Determine the list filter based on arguments."""
        if args.done:
            return "done"
        elif args.all:
            return "all"
        else:
            return "pending"  # Default
