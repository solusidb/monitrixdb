import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv
from pathlib import Path

# Load environment variables from .env file
# Get the directory where this file is located (app/)
app_dir = Path(__file__).parent
# Go up one level to control-plane/ directory
control_plane_dir = app_dir.parent
# Load .env from control-plane/.env
env_path = control_plane_dir / '.env'
# Use override=True to ensure .env file values take precedence
load_dotenv(dotenv_path=env_path, override=True)

# Use psycopg (not psycopg2) for psycopg library
# PostgreSQL connection string - MUST be set in .env file
DATABASE_URL_ENV = os.getenv("DATABASE_URL")
if not DATABASE_URL_ENV:
    raise ValueError("DATABASE_URL environment variable is required. Please set it in .env file")

# Create engine lazily to allow testing without DB
def get_engine():
    if not hasattr(get_engine, '_cached_engine'):
        # Use connect_args for SQLite to allow foreign keys
        if DATABASE_URL_ENV.startswith("sqlite"):
            get_engine._cached_engine = create_engine(
                DATABASE_URL_ENV,
                connect_args={"check_same_thread": False}
            )
        elif DATABASE_URL_ENV.startswith("postgresql"):
            # For PostgreSQL, use psycopg (not psycopg2)
            url = DATABASE_URL_ENV.replace("postgresql://", "postgresql+psycopg://")
            get_engine._cached_engine = create_engine(url, pool_pre_ping=True)
        else:
            get_engine._cached_engine = create_engine(DATABASE_URL_ENV, pool_pre_ping=True)
    return get_engine._cached_engine

# Try to create engine, but don't fail if DB is not available
# Create SessionLocal lazily to ensure DATABASE_URL is set
def get_session_local():
    if not hasattr(get_session_local, '_cached_session'):
        try:
            engine = get_engine()
            get_session_local._cached_session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        except Exception as e:
            print(f"Warning: Database connection not available: {e}")
            get_session_local._cached_session = None
    return get_session_local._cached_session

# For backward compatibility
try:
    engine = get_engine()
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
except Exception as e:
    print(f"Warning: Database connection not available: {e}")
    engine = None
    SessionLocal = None

Base = declarative_base()
