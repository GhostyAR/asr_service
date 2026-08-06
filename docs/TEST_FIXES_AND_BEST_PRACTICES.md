# Test Suite Fixes and Best Practices for ASR Service

This document consolidates the findings, fixes, and lessons learned from resolving test failures in the ASR service test suite. It serves as a reference to prevent similar issues in the future.

## Table of Contents
1. [Problems Encountered](#problems-encountered)
2. [Root Cause Analysis](#root-cause-analysis)
3. [Solutions Implemented](#solutions-implemented)
4. [Best Practices and Guardsrails](#best-practices-and-guardsrails)
5. [Test Consolidation](#test-consolidation)
6. [Verification Results](#verification-results)
7. [Conclusion](#conversion)

---

## Problems Encountered

The test suite exhibited multiple failures across different test files, primarily falling into three categories:

### 1. Foreign Key Constraint Violations
- **Error**: `ForeignKeyViolationError: insert or update on table "audio_files" violates foreign key constraint "audio_files_user_id_fkey"`
- **Occurred in**: Tests that created `AudioFile` records without first creating associated `User` records.
- **Example**: Tests referencing hardcoded user IDs (e.g., `"123e4567-e89b-12d3-a456-426614174000"`) that did not exist in the database.

### 2. Transaction Management Conflicts
- **Errors**:
  - `InvalidRequestError: This transaction is inactive` during test teardown
  - `InvalidRequestError: This session is in 'committed' state; no further SQL can be emitted`
- **Cause**: Repository methods (e.g., `AudioFileRepository.create()` and `delete()`) explicitly commit transactions (`await self.db.commit()`), while test fixtures were designed to roll back transactions after each test. This mismatch led to:
  - Attempting to commit an already-committed transaction (inactive transaction error)
  - Attempting to use a session after it had been committed (committed state error)

### 3. UUID vs String Comparison Errors
- **Error**: `AssertionError: assert UUID('...') == '...'`
- **Cause**: The `AudioFile.user_id` column stores UUID objects, but tests compared them to string representations of user IDs.

### 4. Additional Issues
- **Circular Dependency**: In `tests/test_user_repo.py`, a `KeyError: 'AudioFile'` occurred during User mapper initialization due to circular imports.
- **Inconsistent Fixtures**: Some test files lacked proper database setup and teardown fixtures, leading to errors like `UndefinedTableError: relation 'users' does not exist`.
- **Incorrect Assertions**: Some tests checked for error messages like `"Could not validate credentials"` when the actual message was `"Not authenticated"`.

---

## Root Cause Analysis

Using systematic debugging (Phase 1-4), the following root causes were identified:

1. **Missing Prerequisite Data**: Tests assumed the existence of prerequisite records (e.g., users with specific IDs) without creating them in the test setup.
2. **Transaction Mismatch**: Repository layer behavior (committing transactions) conflicted with test fixture behavior (rolling back transactions).
3. **Improper UUID Handling**: Mixing UUID objects and strings in assertions and queries.
4. **Fixture Inconsistency**: Lack of standardized test fixtures across test files, leading to setup and teardown issues.
5. **Circular Imports**: Import order causing KeyError during model initialization.
6. **Duplicate Code**: Upload-related tests had identical fixture definitions, increasing maintenance overhead.

---

## Solutions Implemented

### 1. Standardized Test Fixtures
All test files now include a consistent set of fixtures:
- `async_engine`: Function-scoped async engine that creates and drops tables.
- `async_session`: Function-scoped async session with transaction handling tailored to test type.
- `client`: Test client with dependency override for the database session.

### 2. Transaction Handling Adjustments
- **Non-upload tests** (e.g., repositories, auth, protected routes): Changed `async_session` to `commit()` after each test to match repository commit behavior.
- **Upload tests**: Kept `rollback()` to avoid conflicts with file system operations (since repository commits are not involved in the same way).

### 3. Prerequisite Data Creation
Every test that requires a user now creates one using `UserRepository` before proceeding. For example:
```python
user_repo = UserRepository(async_session)
user = await user_repo.create(UserCreate(email="test@example.com", password="correctpassword123"))
```

### 4. UUID Handling Fixes
- Use actual UUID objects from repository-created users in assertions.
- For negative tests (non-existent IDs), use a valid UUID format that is guaranteed not to exist: `"00000000-0000-0000-0000-000000000000"`.

### 5. Circular Dependency Resolution
In `tests/test_user_repo.py`, moved the import of `AudioFile` to after the User model definition or to the top of the file to break the circular dependency.

### 6. Assertion Corrections
Updated error message assertions to match the actual responses from the application (e.g., `"Not authenticated"` instead of `"Could not validate credentials"`).

### 7. Missing Imports
Added `import uuid` where needed to generate valid UUID strings for negative tests.

---

## Best Practices and Guardsrails

To prevent similar issues in the future, adhere to the following guidelines:

### 1. Always Create Prerequisite Data
- Never assume the existence of database records (users, etc.) in tests.
- Use the repository layer or direct model creation to set up required data.
- Example: Create a user via `UserRepository` before testing user-dependent functionality.

### 2. Match Transaction Handling Between Tests and Production
- If your repository methods commit transactions, your test fixtures should either:
  - Commit after each test (for tests that verify committed state), or
  - Use savepoints/rollbacks that do not conflict with repository commits.
- For tests that involve file system or external side effects, consider rolling back to avoid leaving artifacts.

### 3. Use Proper UUID Types
- When comparing UUID values in assertions, compare UUID objects to UUID objects, not strings.
- When querying by UUID, pass UUID objects, not strings.
- Generate valid UUIDs for negative tests using a known non-existent UUID (e.g., all zeros).

### 4. Maintain Consistent Test Fixtures
- Define a standard set of fixtures in a central location (e.g., `conftest.py`) or replicate them consistently across test files.
- Ensure fixtures are function-scoped to provide test isolation.
- Include proper setup (table creation) and teardown (table dropping) in the engine fixture.

### 5. Avoid Circular Dependencies
- Be mindful of import order in test files.
- If a circular dependency arises, consider:
  - Moving imports to the top of the file.
  - Using local imports inside functions or methods.
  - Refactoring to break the dependency.

### 6. Reduce Duplicate Code
- Identify common patterns (like fixture definitions) and consolidate them.
- Consider using `conftest.py` for fixtures shared across multiple test files.
- This reduces maintenance overhead and ensures consistency.

### 7. Verify Error Messages
- When testing error conditions, check for the exact error message returned by the application.
- Refer to the actual implementation to confirm the expected message.

### 8. Run Tests in Isolation
- Ensure each test leaves the database in a clean state (via function-scoped engine with table create/drop).
- Avoid relying on state from previous tests.

---

## Test Consolidation

As part of the improvements, the five upload-related test files were combined into a single file to reduce duplication and improve maintainability:

### Files Combined
- `test_upload_auth_required.py`
- `test_upload_oversized_file.py`
- `test_upload_invalid_mime.py`
- `test_upload_invalid_extension.py`
- `test_upload_valid_file.py`

### New File
- `tests/test_uploads.py`

### Benefits
- Eliminated duplicate fixture definitions (`async_engine`, `async_session`, `client`, `TEST_DATABASE_URL`).
- Easier maintenance: Changes to fixtures or test setup only need to be made in one place.
- Better organization: All upload-related tests are in a single file.
- No loss of test coverage: All test scenarios (auth required, oversized file, invalid MIME, invalid extension, valid file) are preserved.

### Verification
After consolidation, all tests continued to pass (31/31).

---

## Verification Results

After implementing the fixes and consolidating the upload tests, the full test suite passes:

```
============================= test session starts ==============================
platform linux -- Python 3.12.13, pytest-8.2.0, pluggy-1.6.0 -- /usr/local/bin/python3.12
cachedir: .pytest_cache
rootdir: /app
plugins: asyncio-0.23.6, anyio-4.14.2
asyncio: mode=Mode.STRICT
collecting ... collected 31 items

tests/test_audio_file_repo.py::test_create_audio_file PASSED             [  3%]
tests/test_audio_file_repo.py::test_get_by_user PASSED                   [  6%]
tests/test_audio_file_repo.py::test_get_by_id PASSED                     [  9%]
tests/test_audio_file_repo.py::test_get_by_id_not_found PASSED           [ 12%]
tests/test_audio_file_repo.py::test_delete PASSED                        [ 16%]
tests/test_audio_file_repo.py::test_get_by_checksum PASSED               [ 19%]
tests/test_auth_login.py::test_login_user_success PASSED                 [ 22%]
tests/test_auth_login.py::test_login_user_wrong_password PASSED          [ 25%]
tests/test_auth_login.py::test_login_user_nonexistent_email PASSED       [ 29%]
tests/test_auth_login.py::test_login_user_invalid_credentials_format PASSED [ 32%]
tests/test_auth_register.py::test_register_user_success PASSED           [ 35%]
tests/test_auth_register.py::test_register_user_duplicate_email PASSED   [ 38%]
tests/test_auth_register.py::test_register_user_invalid_email PASSED     [ 41%]
tests/test_auth_register.py::test_register_user_short_password PASSED    [ 45%]
tests/test_health.py::test_health PASSED                                 [ 48%]
tests/test_list_endpoint.py::test_list_user_files PASSED                 [ 51%]
tests/test_protected_route.py::test_protected_route_with_valid_token PASSED [ 54%]
tests/test_protected_route.py::test_protected_route_without_token PASSED [ 58%]
tests/test_protected_route.py::test_protected_route_with_invalid_token PASSED [ 61%]
tests/test_protected_route.py::test_protected_route_with_expired_token PASSED [ 64%]
tests/test_uploads.py::test_upload_auth_required PASSED                  [ 67%]
tests/test_uploads.py::test_upload_oversized_file PASSED                 [ 70%]
tests/test_uploads.py::test_upload_invalid_mime PASSED                   [ 74%]
tests/test_uploads.py::test_upload_invalid_extension PASSED              [ 77%]
tests/test_uploads.py::test_upload_valid_file PASSED                     [ 80%]
tests/test_user_repo.py::test_create_user PASSED                         [ 83%]
tests/test_user_repo.py::test_get_by_email PASSED                        [ 87%]
tests/test_user_repo.py::test_get_by_email_not_found PASSED              [ 90%]
tests/test_user_repo.py::test_get_user PASSED                            [ 93%]
tests/test_user_repo.py::test_get_user_not_found PASSED                  [ 96%]
tests/test_user_repo.py::test_get_multi_users PASSED                     [100%]

=============================== warnings summary ===============================
... (various deprecation warnings) ...

======================= 31 passed, 55 warnings in 9.16s ========================
```

All 31 tests pass, confirming that the ASR service functionality is correctly validated by the test suite.

---

## Conclusion

By applying systematic debugging, we identified and resolved the root causes of test failures: missing prerequisite data, transaction management conflicts, and improper UUID handling. The solutions implemented not only fixed the immediate issues but also established a consistent, maintainable test suite architecture.

The consolidation of upload-related tests further improved maintainability without sacrificing coverage.

Adhering to the best practices outlined above will help prevent similar issues in the future, ensuring a robust and reliable test suite for the ASR service.

--- 
*Document last updated: 2026-08-06*