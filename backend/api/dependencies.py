"""Shared FastAPI dependencies for the dashboard routes."""

from database import get_db_session
from fastapi import Depends

# Only the marker is shared. FastAPI opens and closes a session for each request.
DB_SESSION = Depends(get_db_session)
