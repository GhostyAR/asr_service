# Milestone 1 - User Authentication (JWT) + Repository Layer
## Implementation Plan

### Goal
Users can register, log in, and access protected routes. Auth-related code is isolated, uses async DB session, and introduces the Repository Pattern.

### Decisions Made & Rationale

#### 1. Database Model Consistency
**Decision**: Use the application's base metadata (`app.db.base.Base`) instead of declaring a separate Base in the user model.
**Why**: Ensures the User table is created with the correct metadata when running migrations or application startup. Prevents table creation issues.

#### 2. Dependency Naming
**Decision**: Rename `get_db` to `get_async_db` to match planning documentation.
**Why**: Improves code clarity and consistency with documented API. Makes it explicit that this dependency provides an async session.

#### 3. Protected Route Implementation
**Decision**: Implement the `GET /me` endpoint that returns current user data.
**Why**: Required by the planning document spec and provides a way for clients to verify authentication and retrieve user profile.

#### 4. Migration Strategy
**Decision**: Generate Alembic migration for the users table.
**Why**: Ensures database schema matches application models. Required for reliable deployments and team collaboration.

#### 5. Frontend Implementation
**Decision**: Create basic Bootstrap 5 templates for login and registration with client-side form handling.
**Why**: Fulfills the planning document requirement for frontend components and provides a complete user experience for testing authentication flows.

#### 6. Test Coverage (Updated per user feedback)
**Decision**: Implement comprehensive test suite using PostgreSQL test database instead of SQLite.
**Why**: Ensures tests run against the same database technology as production, catching environment-specific issues early.
- Repository unit tests use PostgreSQL with transaction rollback for isolation
- API tests configured to use test database via environment variables
- Test setup includes database migration and cleanup between tests

### Files Modified/Created

#### Modified Files:
- `app/db/models/user.py` - Fixed Base import to use `app.db.base.Base`
- `app/db/session.py` - Renamed `get_db()` to `get_async_db()`
- `app/api/deps.py` - Updated to use `get_async_db`
- `app/api/v1/endpoints/auth.py` - Uncommented and fixed `GET /me` endpoint
- `alembic.ini` - Fixed logging configuration (changed `[handler_class]` to `[handler_console]`)

#### Created Files:
- `alembic/versions/[timestamp]_create_users_table.py` - Migration creating users table with:
  - `id` (UUID, primary key)
  - `email` (String, unique, indexed)
  - `hashed_password` (String, not nullable)
  - `is_active` (Boolean, default True, not nullable)
  - `created_at` (DateTime with timezone, server default)
- `tests/conftest.py` - Shared test configuration setting up test database environment
- `tests/test_user_repo.py` - Repository unit tests using PostgreSQL test DB
- `tests/test_auth_register.py` - Registration API tests
- `tests/test_auth_login.py` - Login API tests
- `tests/test_protected_route.py` - Protected route access tests
- `docs/milestone1_plan.md` - This implementation plan

### Verification Steps
1. Verify database migration applies correctly: `alembic upgrade head`
2. Start the application: `docker compose up --build`
3. Run the test suite: `pytest`
4. Verify API documentation at `/docs` shows all auth endpoints correctly
5. Test frontend templates by accessing login/register pages
6. Confirm application still starts and `/health` endpoint works

### Open Questions for Review