#!/usr/bin/env python3
"""
Entry point for the Todo CLI application.
"""
import sys
from cli import TodoCLI
from todos import TodoService


def main() -> int:
    """Main entry point."""
    cli = TodoCLI()
    args = cli.parse()
    
    service = TodoService()
    
    try:
        if args.command == "add":
            service.add(args.description, args.priority)
        
        elif args.command == "remove":
            service.remove(args.id)
        
        elif args.command == "list":
            filter_status = cli.get_list_filter(args)
            service.list(filter_status)
        
        elif args.command == "done":
            service.mark_done(args.id)
        
        elif args.command == "search":
            service.search(args.query)
        
        else:
            # Should not reach here due to argparse handling
            cli.parser.print_help()
            return 1
    
    except KeyboardInterrupt:
        print("\nOperation cancelled.")
        return 130
    except Exception as e:
        print(f"Error: {e}")
        return 1
    finally:
        service.close()
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
