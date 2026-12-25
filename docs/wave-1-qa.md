# Wave 1 follow-up verification

25 December 2026 · AIMI 3.2.0 · [Issues #1–#13](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%201)

The live assignments and issue descriptions matched the [65-item acceptance matrix](wave-1.md). This round revisited those workflows, reproduced defects against temporary local data, added regression tests and repeated the automated checks. The [redacted test record](wave-1-qa-results.json) identifies the revision, component tests, browser scenarios, run UUID, fixture digest, audit counts and measured startup durations.

## Result

**174 automated tests passed, with no failures or skips.** This includes 120 Python tests, 16 Angular component tests, 2 build checks and 36 Playwright tests. Each browser ran 12 scenarios against the production bundle and local services. The OpenAPI snapshot, generated client, lint, offline asset checks and 115-entry traceability comparison also passed. The register includes planned work and its size is separate from the test count.

On the disposable browser database, SQLite 3.55.0 reported integrity OK, no broken foreign keys, 81 application tables, 42 indexes and 43 triggers. The database held 183 audit events with 164 distinct correlation IDs. Observed startup times were 7.042 seconds on a new home, 7.408 seconds on reopening and 6.697 seconds for the browser instance. Shutdown removed the supervisor state and heartbeat files.

The Python in-process coverage report recorded 1,624 of 1,880 statements (86.4%) and 431 of 582 branches (74.1%). Separate child-process execution is outside those counts. The 90% branch gate applies to specified calculation modules in later waves. This report makes no claim of complete path coverage.

## Follow-up findings

The table groups related symptoms by cause and gives the highest impact in each group. Independent human retesting remains pending.

| Area | Reproduction and impact | Correction and automated retest |
|---|---|---|
| #1 and #9 · High | Omit a source file from a calculation package, supply an unrelated file with the same name, skip an acceptance variant, leave observations blank or self-confirm a fix. Incomplete evidence could pass the review. | [Gate tests](../backend/tests/test_quality.py) check complete file coverage, unique required cases, manual and automated evidence, failed dependencies, explicit deferrals and distinct reviewers. The runner checks fresh JUnit reports for empty, skipped and failed tests. |
| #2–#4 · Critical | Supply an unrelated database, a sidecar, an incomplete manifest or a changed restore checkpoint. Fail a replacement of the oldest retained copy. An invalid snapshot could count against retention or the chosen copy could be lost. | [Recovery tests](../backend/tests/test_db_recovery.py) exercise schema, integrity and metadata checks, preservation on failure and repeated restore with a fresh run UUID. Empty allocated files and unmarked V2 files now take distinct paths. |
| #4 and #7 · High | Start a V3 feed with no run record. An insert collided with the saved feed. Injecting failure during recovery initially left role changes committed. | [Startup checks](../backend/tests/test_platform_regressions.py) verify one backed-up transaction, rollback on interruption, last confirmed time, paused state, pending review evidence and stable identity on reopening. Fresh heartbeat files are required after launch. |
| #5 · High | Submit repeated fields or headers, invalid Unicode, non-finite numbers, an invalid UUID or an instant outside the UTC range. Retry an accepted command. During correction, a protected malformed request also returned 422 before authentication. | [API regressions](../backend/tests/test_platform_regressions.py) verify rejection before mutation, a 401 with denial audit for anonymous access, and the original 202 with one effect after retry. Contract generation and client comparison were rerun. |
| #6 · High | Let an older assessment fail after a newer success, change a leased input or leave a malformed task on the queue. A stale result could obscure the correct status or publish unintended effects. | [Worker tests](../backend/tests/test_worker.py) and [queue regressions](../backend/tests/test_platform_regressions.py) cover input revision ordering, claim validation, invalid task isolation, process exit, retries and single publication. |
| #10–#12 · Critical | Interrupt credential publication, supply conflicting CSRF headers, grant a role with the wrong stored scope, use a feed permission for asset reads or reopen a legacy file missing the urgency setting. | [Identity regressions](../backend/tests/test_identity.py) verify password-hash matching before recovery, denial of invalid scopes and repeated CSRF values, strict cursors and audited defaults. Additional checks cover concurrent account creation, history pagination during inserts and rollback on audit failure. |
| #8 and #13 · Critical | Change identity or group privileges while an editor is open, sign out in another tab or interrupt logout. Old access or drafts could remain. A skip link also reloaded the editor. | [Component tests](../frontend/src/app/core/shell.spec.ts) and [browser tests](../frontend/e2e/defensive.spec.ts) check session detachment, draft separation and clearing, stale data limits, keyboard focus, invalid fields, conflict review and cancellation at 320 CSS pixels. An interrupted sign-out clears local access and warns that the server may still have a session. |

## Repeat the automated run

Use a stopped, prepared Windows checkout with the staged packages and browser engines. Run the following in PowerShell from the repository root.

```powershell
.\.venv\Scripts\python.exe scripts/bootstrap.py --environment .venv-qa
.\.venv-qa\Scripts\python.exe scripts/verify.py --port 18768
```

The bootstrap ran with Python package indexes disabled and npm in offline mode. The network adapter stayed enabled. The runtime probe checked the numerical stack, SQLite version and PDF text extraction with the bundled font. The Angular build checked local assets, generated contract and template restrictions. Reports under `.artifacts` are private. Use the [review procedure](quality.md) for manual evidence.

An additional CLI drill used a temporary home and generated passwords. A mismatched password and a duplicate administrator were rejected. A newly created administrator could open the account list. An online backup succeeded with the database open. A restore without confirmation was refused and the original session remained valid. Confirmed restore rotated the run ID, advanced the run number to two, paused the feed, rejected the old session with 401 and permitted a fresh administrative login. Integrity and foreign-key checks passed.

### Supplemental 200% zoom drill

The [zoom script](../frontend/scripts/verify-zoom.mjs) ran separately from the 174 tests. It used fresh profiles, the production bundle and an isolated instance. Sign-in, My account, Change password, Users & roles, Settings and Audit trail fit without horizontal overflow. The keyboard skip link focused the main region and retained unsaved text. The administrator and auditor both signed out by pointer. No uncaught script errors or external page requests were observed. See the [reproduction steps](ui.md#repeat-the-zoom-drill).

| Browser | Observed CSS viewport at 200% | Result |
|---|---|---|
| Chrome 159.0.8154.113 | 674 × 336 | Passed |
| Edge 159.0.4402.78 | 670 × 337 | Passed |
| Playwright Firefox 162.0.1 | 683 × 384 | Passed |

The initial Firefox profile had retained the full viewport. The final drill initializes full-page zoom in a fresh browser context and checks the halved CSS width. A click that timed out in the first zoomed run was traced to the driver using original viewport coordinates. The script now verifies that the center of the button is unobscured, converts the coordinates and sends the pointer action. The complete drill then passed on all three engines.

## Checks still open

- Independent reviewer feedback, manual accessibility inspection, retesting by someone other than the implementer and phase sign-off remain open. These automated results do not replace that review.
- Firefox ESR was unavailable. Automatic approval review rejected the earlier Firefox ESR installer extraction as blocked by policy. The staged Playwright Firefox build was tested separately.
- Physical disconnection and sign-off on the specified four-core, 16 GB target laptop remain open. This host has two physical cores and about 8 GB of memory. Startup samples are observations from this host. The five-run performance gate belongs to #82.
- The archive and migration drills use synthetic on-disk instances of the documented schemas. Later equipment, feed, reset, assessment, model and journey integrations retain their original dependencies in the [acceptance matrix](wave-1.md).
