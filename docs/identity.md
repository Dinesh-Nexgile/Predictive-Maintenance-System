# Local identity and history

## Sign in

Use the loopback URL printed by `aimi demo start`. Open `demo-accounts.txt` in the selected local demo directory. Each line contains a lowercase account name and its random initial password, separated by a tab. Keep that file in a private Windows user directory and out of source control, logs, screenshots and shared folders. A password change leaves the original file unchanged. Creating a fresh account or changing its role never restores a revoked session.

If first startup stops while saving credentials, leave `demo-accounts.pending.txt` in the same private directory. Resolve the file access problem and start again. The account seed verifies staged values against the committed password hashes before publishing the file. A mismatch leaves both files untouched for local review. An interrupted transaction with no committed accounts generates fresh credentials when retried.

| Initial account | Authority |
|---|---|
| platform_admin | Accounts, roles, configuration, master data, aggregate model metadata, model activation and administrative reset |
| security_auditor | Read-only access to the full decision history |
| pm_planner | Read scoped data, plan, approve, schedule, control the feed for assigned groups, and manage operational decisions |
| pm_technician | Read scoped data, write on assigned jobs |
| pm_leader and pm_reviewer | Read scoped assets and decision history, view model metadata |
| ingest_service | Submit readings and recorded availability, operate the feed batch protocol |

The initial group-scoped accounts cover FLEET-NORTH and FLEET-SOUTH. Permissions on another role do not widen a particular write grant. For example, a reviewer on South who plans only for North can see both groups but can schedule only North. A whole-run planner action requires all affected groups. Administrative reset remains separate. The permission matrix already reserves capabilities for the later operational waves.

For an additional local administrator, stop the demo, then run `aimi create-admin operator --home runtime` on the initialized local database. Replace the user name and directory as appropriate. The command prompts twice for a private password. Restart the demo. Repeating an account seed preserves the existing passwords, account statuses, grants and revocations. It cannot recover an existing password.

## Accounts and settings

Use the administrator account to add a user, edit a display name, disable an account or manage its assignments. Account names accept letters, digits, full stops, underscores and hyphens. Names are unique regardless of ASCII case. Passwords must have at least ten characters. Newly created accounts default to a password change on first use. Enter the current password and a different new one. Sign in again after saving.

An administrator or auditor assignment is global. Each other role needs an asset group. Choose the role and its scope together. To remove a grant, select the active assignment and enter a reason. Disabling an account, changing its password, adding a role or revoking a role ends all of that user's sessions. Subsequent requests from open tabs prompt for sign-in. Previous records retain the actor roles at the time of the decision.

The urgency setting implements the starting weights and boundaries in §5.5. Time, availability and importance weights start at 3, 2 and 1. Medium, High and Urgent start at 8, 12 and 16. P1 accepts positive integer weights up to 10 and strictly increasing integer thresholds up to 100. Supply a nonblank reason. Refresh and review a concurrent change before submitting again. The alert calculation connects in P6.

When upgrading an older file, the P1 migration supplies the default urgency setting only if it is missing. The setting and its audit record commit together. Rerunning the migration preserves any existing value and version.

## Service integration

Use the local OpenAPI contract at `/api/v1/openapi.json`. All paths below are relative to `/api/v1`.

| Operation | Contract and recovery |
|---|---|
| POST /auth/login | Provide username and password. The same failure message covers wrong and unknown credentials. A fifth failure locks the account for one real minute. Respect 429 and Retry-After. |
| GET /auth/me | Rehydrate the current user, effective permissions, per-permission scopes, CSRF value and idle and absolute deadlines. Keep this data in memory. The idle deadline follows authenticated activity, with a 60-minute idle and 12-hour absolute limit in real time. |
| POST /auth/password and POST /auth/logout | Change with current_password and new_password, or end the current session. Reusing an ended session returns 401. |
| GET and POST /admin/users | Read the user page with grant choices, or supply username, display_name, password and optional must_change_password. |
| PATCH /admin/users/{id} | Supply display_name, status or both. Valid statuses are active and disabled. |
| POST /admin/users/{id}/role-assignments | Supply role_code and asset_group_id. Send null for a global assignment. |
| POST /admin/role-assignments/{id}/revoke | Supply the assignment ID in the URL and a reason in the body. |
| GET and PUT /admin/settings/urgency | Read the versioned setting or submit the complete value and a reason. |
| GET /admin/audit | As a security auditor, filter by actor ID or username and an action substring. Inspect previous and new values, reason, times and correlation ID. |
| GET /pm/history | PM roles can query current in-scope rows by actor, action, asset and job. Counts and pagination include only authorized records. Administrative events stay outside this view. |

Send exactly one CSRF header on authenticated writes. The server rejects conflicting headers before dispatch. Account cursors refer to an existing username. For both user lists and decision history, keep the filters unchanged and submit the last returned cursor. New records can change the total while paging.

Authenticated writes require the HttpOnly session cookie and the current X-CSRF-Token. For an existing user, including a grant or revocation, send the user's quoted version as If-Match. For settings send the quoted setting version. A 409 VERSION_CONFLICT returns current_version. Administrative commands accept an Idempotency-Key for a safe retry of the same input and version. Use a fresh key after changing the input. Login, logout and password changes do not replay credentials. For list endpoints use the returned next_cursor and the same filters, with a limit of 1–200 and default 50.

In a new service, recheck the session, permission and version inside the commit transaction before mutation. Resolve the permission-specific AccessScope from that connection. Apply its group predicate in the inner asset query and verify each affected record, including assigned technician checks. A missing or hidden target returns the same 404. Report an outside constraint as a boolean explanation only. Write the immutable audit and change notice through the same connection. For cross-group changes, supply separately projected before and after records to record_groups. Include the initiating user in the actor context for delegated actions. Never include secrets or raw request bodies.

## Verification

Run `.venv\Scripts\python.exe -m pytest -q backend/tests/test_identity.py` from the repository root. Tests initialize a temporary on-disk V3 database, use the SQLite backup API to isolate cases, and exercise the real FastAPI router.

| Issue | Checks and observed outcomes |
|---|---|
| #10 | Seeded seven random accounts. Wrong and unknown sign-ins matched through the fifth attempt, then returned 429. The one-minute boundary, CSRF rejection, idle and absolute expiry, sign-out, current password, forced change, restart and all-session invalidation checks passed. |
| #11 | Grant drift removed legacy admin feed control and invalidated affected sessions. Scoped lists omitted hidden assets, the mixed-role account could plan only in North, and grant and revoke retries produced a single effect. |
| #12 | The two-group history fixture yielded exactly one scoped reschedule and two global records. The auditor could read both versions. Admin-only access was denied. An injected audit failure rolled back the setting, replay result and notification. Concurrent edits produced one success, one conflict and one audit event. |

The later end-to-end checks remain assigned to their delivery phases. The simulation tests verify the reset actor and archive reference. Verify model activation and aggregate access in P5, the live approval, booking and technician workflows in P6–P7, the history screen in P8 and all delivered routes in P11. The P1 fixtures exercise service boundaries without claiming those workflows have run.
