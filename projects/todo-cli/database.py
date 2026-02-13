"""
Database configuration and models for Todo CLI app.
"""
import os
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, String, Boolean, DateTime, Enum, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session
import enum


class Priority(enum.Enum):
    """Priority levels for todos."""
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Base(DeclarativeBase):
    """Base class for SQLAlchemy models."""
    pass


class Todo(Base):
    """Todo item model."""
    __tablename__ = "todos"
    
    id: Mapped[int] = mapped_column(primary_key=True)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    priority: Mapped[Priority] = mapped_column(Enum(Priority), default=Priority.MEDIUM)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    
    def __repr__(self) -> str:
        status = "✓" if self.completed else "○"
        return f"<Todo {self.id}: [{status}] {self.description}>"


# Database file location in user's home directory
DB_PATH = Path.home() / "todo.db"
DATABASE_URL = f"sqlite:///{DB_PATH}"

# Create engine
engine = create_engine(DATABASE_URL, echo=False)


# Enable foreign key support for SQLite
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_conn, connection_record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def init_db() -> None:
    """Initialize the database by creating all tables."""
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as e:
        print(f"Error initializing database: {e}")
        raise


def get_session() -> Session:
    """Get a new database session."""
    return Session(bind=engine)
