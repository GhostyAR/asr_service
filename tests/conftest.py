"""
Shared test configuration and fixtures.
"""
import os
import pytest
from dotenv import load_dotenv

# Load test environment variables if .env.test exists
if os.path.exists(".env.test"):
    load_dotenv(".env.test")
else:
    # Set default test database environment variables
    # These can be overridden by actual environment variables
    os.environ.setdefault("POSTGRES_USER", "test_user")
    os.environ.setdefault("POSTGRES_PASSWORD", "test_pass")
    os.environ.setdefault("POSTGRES_DB", "test_db")
    os.environ.setdefault("POSTGRES_HOST", "localhost")
    os.environ.setdefault("POSTGRES_PORT", "5432")
    os.environ.setdefault("SECRET_KEY", "test-secret-key-for-testing")
    os.environ.setdefault("ALGORITHM", "HS256")
    os.environ.setdefault("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    os.environ.setdefault("ASR_SERVICE_URL", "http://localhost:8000/transcribe")
    os.environ.setdefault("DEBUG", "True")