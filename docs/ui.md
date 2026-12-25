# Local workspace guide

The demo uses synthetic records. The amber strip identifies every page, including sign-in and error screens. Open the loopback address printed by `aimi demo start`. The API serves the Angular production build, its fonts, artwork and local chart library. No separate web development server is needed.

## Sign in and change a password

Find the generated credentials in the demo home's private `demo-accounts.txt` file. Use **Tab** to move from username to password, then **Enter** to sign in. The eye control toggles password visibility. A failed sign-in uses one message for unknown accounts and incorrect passwords. Five failures trigger a one-minute lock. Wait for the indicated interval before retrying.

**My account** lists only the current user's roles and local service status. The header shows synthetic time in Asia/Kolkata when a checkpoint exists. Sessions use real time. **Change password** requires the current password and a new password of at least ten characters. A required change blocks access to other screens. Changing a password ends all sessions for that account. Sign in again.

Sessions expire after 60 idle minutes or 12 hours from sign-in, whichever comes first. A warning appears two minutes before expiry. **Stay signed in** checks the session again and can extend idle time, subject to the absolute limit. A revoked session or failed security-token check sends the user back to sign-in. Sign back in as the same account with unchanged access and reopen the previous editor to recover unsaved account text or settings. Each editor keeps its draft separately. Passwords are never restored. A full reload loses drafts.

**Sign out** clears the session and drafts across open tabs. If the service cannot confirm sign-out, the workspace clears local access and displays a warning. Server revocation remains unconfirmed and the browser may still hold a valid cookie. Close the browser profile before leaving the device. Use separate browser profiles for different accounts.

## Administer users

1. Sign in as platform administrator. Under **Users & roles**, choose **New user**, supply a unique username, display name and temporary password, and decide whether to require a password change. Choose **Create account**. New accounts have no roles.
2. Choose **Manage** beside a user to change the display name, enable or disable the account, or review active assignments. Disabling an account ends its sessions.
3. Choose **Grant role**. A scoped role also requires an asset group. Global roles apply to all groups only for their assigned permissions. The same role can be granted separately for different groups.
4. To remove an assignment choose **Revoke**, check the role and scope, enter a reason and confirm. Role changes end the target user's sessions immediately. Confirmations can be cancelled with **Escape** before submission.

## Edit settings and review history

Under **Settings**, enter whole-number scoring weights from 1 through 10. Enter strictly increasing alert thresholds from 1 through 100. Supply a reason, then choose **Save settings** and check the confirmation summary. After a concurrent change, compare the highlighted values before retaining the draft or switching to the saved values. Review before resubmitting. **Cancel** discards local edits. Only Settings reserves the administrative reset control. Its implementation comes with the fixture service in P3.

Only the security auditor can open **Audit trail**. Filter by actor username or ID and action. Expand a result with **Enter** to inspect the original and new values, actor, reason, both clocks and reference number. **Next page** continues from the last returned event. **Clear filters** returns to the beginning. Administrators do not receive audit or operational privileges through the platform role.

**Refresh** retries a failed load. A first failure displays an error without invented records. When a refresh fails temporarily, the previous authorized result remains visible with a warning and last successful time. A permanent denial clears the view. Quote the displayed reference when reporting a problem, and omit passwords, session details and private records.

## Build and test

Use the pinned Node and npm versions in the runtime manifest. From `frontend`, run the following in PowerShell once the dependency cache has been staged.

```powershell
npm.cmd ci --offline --cache ../.offline/npm --no-audit --no-fund
npm.cmd run build
npm.cmd test
```

The build compares the checked-in TypeScript against `backend/openapi.json` and fails on drift. After reviewing an intentional backend schema change, regenerate the client with `npm.cmd run generate`, review the diff and rerun build and tests. The generator lives in an npm workspace with an isolated TypeScript 5 compiler because the Angular 22 compiler needs TypeScript 6. The shared application has a single lock file. The build also checks unsafe template operations, required basis labels, fixture exclusion and bundled fonts. Production output lives under `frontend/dist/aimi/browser`.

The browser suite needs installed Chrome, Edge and Playwright Firefox. Stage Firefox while connected using `node_modules/.bin/playwright.cmd install firefox` in `frontend`. Run tests only against a disposable test home, since tests create, grant, revoke and disable test users and update settings. The following commands start in the repository root. Use a new test home for each independent round.

```powershell
$env:AIMI_TEST_HOME = Join-Path (Resolve-Path .) ('.wave1/browser-' + [guid]::NewGuid())
$env:AIMI_TEST_PORT = '8765'
.venv/Scripts/aimi.exe demo start --home $env:AIMI_TEST_HOME --port $env:AIMI_TEST_PORT
if ($LASTEXITCODE -ne 0) { throw 'Browser test startup failed' }
Push-Location frontend
try {
    npm.cmd run e2e
    if ($LASTEXITCODE -ne 0) { throw 'Browser tests failed' }
} finally {
    Pop-Location
    .venv/Scripts/aimi.exe demo stop --home $env:AIMI_TEST_HOME
}
```

Playwright's Firefox build is a separate target from Firefox ESR. Run the manual browser checklist below on the specified installed browsers before recording independent acceptance.

## Independent browser checklist

Record browser version, display size, role, fixture version, result and tester in the phase round. Use keyboard only through sign-in, navigation, each form, dialog cancellation, confirmation and sign-out. Check visible focus and readable warnings at 100% and 200% browser zoom and at a 320 CSS pixel width. Repeat with reduced motion. Inspect the network panel for outside origins and the console for unexpected errors. Trigger a failed first load and a failed refresh. Confirm no protected data remains after sign-out, group removal or switching to a different identity. Exercise inaccessible direct addresses, invalid fields and stale submissions, and verify successful changes as auditor. Do not include credentials in screenshots.

## Wave 1 automated test record · 25 December 2026

Build V3.2.0 used Node 26.15.0, npm 11.21.3 and Angular 22.3.4, with a disposable on-disk V3 database seeded through the demo launcher. The production application served the shell and API on loopback. The automated checks below used real browser contexts. Deliberate outages used request interception, and the idle warning used the browser clock. No person has signed off on this automated record.

| Check | Observed result |
| --- | --- |
| `npm.cmd run build` | Passed. Generated contract matched the API. Template, font, external resource and test fixture guards passed. |
| `npm.cmd test` | Passed. Ten Angular cases and two negative build checks. A deleted API operation and unsafe or unlabelled templates produced the expected failures. |
| Chrome 159.0.8154.113 | Eight browser workflows passed. |
| Edge 159.0.4402.78 | Eight browser workflows passed. |
| Playwright Firefox 162.0.1 | Eight browser workflows passed. |

The first run of the final browser suite covered `access.spec.ts` and `workspace.spec.ts` across all three engines, 21 passes. A second run of `transactions.spec.ts` added three passes. Each role could sign in, reload, check permitted navigation, and open its own password form. The keyboard path used username, Tab, password and Enter. A change-required user completed password replacement. The previous password failed. An expired session hid the protected page and a permitted sign-in restored the unsaved settings reason. A rejected CSRF token ended access.

Administrators created, renamed, granted, revoked and disabled a temporary account. Another active browser lost access after a role grant. An out-of-date editor preserved its input and required comparison before a new write. The security auditor found the previous and new values of the settings change. Direct URLs with insufficient permissions did not fetch protected records. A failed first settings request produced an empty error state and a failed refresh retained the authorized result with a warning.

The layout checks used 1366 × 768, 683 × 384 and 320 × 768 CSS pixels, with reduced motion. The middle size approximates the space available at 200% zoom. The workspace scenarios reported no unexpected script or HTTP failures, external origins or persisted application data in local or session storage. Automated accessibility scans passed on sign-in and Settings. The independent checklist, actual browser zoom, Firefox ESR, and the full suite on later operational pages remain separate checks.

The first browser round found an inline validation message that did not refresh and a confirmation dialog issuing a native form submission. The field component now checks the bound control on updates. Dialog submits cancel native navigation. Both workflows passed the rerun, including the regression check for changing the same control from valid to invalid.

### Additional security and keyboard checks

The follow-up round added six component regressions to `src/app/core/shell.spec.ts`. Five failed before the fixes. A refreshed session with changed identity or privileges now detaches protected content. An unconfirmed logout clears local authority. Drafts cannot follow a different account or reduced group scope, and one editor cannot clear another editor’s draft. Only transient transport or availability failures can retain the last successful view. Nested server validation errors appear beside the corresponding controls. All 16 component tests and both build guard checks then passed.

`e2e/defensive.spec.ts` exercises keyboard skip navigation, explicit sign-out from another tab, interrupted sign-out followed by browser Back, invalid names and passwords, concurrent account editing and dialog focus restoration. Run it against the disposable instance with `npm.cmd run e2e -- defensive.spec.ts`. The keyboard test at 320 × 640 CSS pixels uses Enter for actions and Escape to dismiss a disablement confirmation. It checks that a changed account blocks saving until review and that unsaved text survives the conflict.

The focused Chrome run passed all four scenarios on the live API after two further fixes. The skip link had reloaded the page instead of focusing the current editor. Another tab’s explicit sign-out had left the original draft recoverable. The skip link now focuses the existing main region, and signing out clears drafts across tabs. The final browser run also waits for controls to become enabled before pressing Enter.

## Repeat the zoom drill

Run this separate check against an isolated test home. It creates fresh browser profiles, uses synthetic role accounts and tests keyboard access, editor retention, horizontal overflow and the audit view. Browser profiles and generated account details stay private under the test home. Do not share them.

```powershell
$env:AIMI_TEST_HOME = Join-Path (Get-Location) (".artifacts/zoom-" + [guid]::NewGuid())
$env:AIMI_TEST_PORT = "18771"
.\.venv\Scripts\aimi.exe demo start --home $env:AIMI_TEST_HOME --port $env:AIMI_TEST_PORT
if ($LASTEXITCODE -ne 0) { throw "Could not start the isolated test instance" }
try {
    node frontend/scripts/verify-zoom.mjs
    if ($LASTEXITCODE -ne 0) { throw "Zoom check failed" }
} finally {
    .\.venv\Scripts\aimi.exe demo stop --home $env:AIMI_TEST_HOME
    Remove-Item Env:AIMI_TEST_HOME, Env:AIMI_TEST_PORT
}
```
