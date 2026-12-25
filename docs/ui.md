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

Under **Settings**, enter whole-number scoring weights from 1 through 10. Enter strictly increasing alert thresholds from 1 through 100. Supply a reason, then choose **Save settings** and check the confirmation summary. After a concurrent change, compare the highlighted values before retaining the draft or switching to the saved values. Review before resubmitting. **Cancel** discards local edits.

Only the security auditor can open **Audit trail**. Filter by actor username or ID and action. Expand a result with **Enter** to inspect the original and new values, actor, reason, both clocks and reference number. **Next page** continues from the last returned event. **Clear filters** returns to the beginning. Administrators do not receive audit or operational privileges through the platform role.

**Refresh** retries a failed load. A first failure displays an error without invented records. When a refresh fails temporarily, the previous authorized result remains visible with a warning and last successful time. A permanent denial clears the view. Quote the displayed reference when reporting a problem, and omit passwords, session details and private records.

## Find and inspect equipment

1. Sign in with access to an asset group and choose **Equipment**. Enter part of a tag, or choose a group, site or equipment type. Expand **Component and profile filters** to search by domain, exact parent tag or ID, component name or ID, profile code or ID, positive revision number and method. **Search** starts again on page one. **Clear filters** removes the query.
2. Open a tag. The condition badge, driving component and assessment time explain the parent roll-up. Incomplete coverage can coexist with a critical warning. Last-known severity includes the age of the evidence. Availability is an independent operational record. Unknown availability is never inferred from condition.
3. Choose a component to inspect the method and each signal's value, units, freshness, operating context and reason when assessment is unavailable. In the June fixture, find **LV-05** and choose **L01** to inspect the missing pump temperature. Missing evidence has no invented value.
4. **Show period** applies an Asia/Kolkata interval. **Latest 24 hours** follows the synthetic clock. The horizontal axis is observation time, even when a reading arrived late. Each unit has its own scale. The shaded area represents the expected range where known. A gap breaks the measured line. Where a series is reduced, the server keeps the minimum, maximum and last samples per interval. Numbered event buttons open a two-hour interval centred on the event.
5. The readings table below the plot includes the same samples and gaps with observation and receipt times, freshness and context. Tab to the table and use the arrow keys to scroll. Use **Previous readings** and **Next readings** for longer periods. **Back to equipment** or browser Back restores the filter and list position.

Open equipment pages check for scoped changes every three real seconds. Hidden tabs suspend checks and catch up on return. A failed check shows the last successful status time when available. Use **Refresh status** or **Refresh** to retry. A change of run, sign-out or loss of authorization clears the protected view. Automatic checks do not extend the idle session. No pages make requests to remote services.

## Control the simulation

The control bar shows the current fixture, running or paused state, synthetic clock, speed and real times of the last update and feed contact. **Feed not responding** means a running feed has had no contact for ten seconds. Check the local process and refresh. Pausing deliberately does not trigger this warning.

Planners with control over the whole active fixture can **Start**, **Pause** or **Resume** the simulation. A pause waits for the current batch. Select **1×**, **2×** or **4×** for up to two, four or eight synthetic hours per three-second interval. **Pause at story steps** changes automatic pauses. While a request is pending the panel keeps the last confirmed values. Review the latest state before retrying a conflict or interrupted command.

**Reset or switch fixture** opens the authorized choices. Administrators instead use **Settings** → **Check reset status**, which requests minimal status without equipment details. Choose a fixture or keep the current one, then choose **Reset demo**. Read the confirmation carefully. **Escape** or **Cancel** leaves the run untouched. **Confirm reset** archives the database, installs the starting data and signs everyone out. Only the last five archives are retained. Unsaved work is lost. After success, sign in again. After interruption, recheck the active fixture before retrying.

## Maintain configuration

Platform administrators open **Master data** and select a resource. Expand **Show fields** to inspect the current configuration. **Protected** records are frozen or already referenced and cannot be edited. Use **New record** or **Edit**, fill the required fields and select existing references. For integer flags use 1 or 0. JSON fields take an object. Choose **Save record** and review the proposed values before confirming. **Cancel** discards the draft. A version conflict preserves the draft and displays the current record. Compare values before accepting a new baseline. If the record became protected, cancel and review the references. This view does not load sensor history or poll operational changes.

## Build and test

Use the pinned Node and npm versions in the runtime manifest. From `frontend`, run the following in PowerShell once the dependency cache has been staged.

```powershell
npm.cmd ci --offline --cache ../.offline/npm --no-audit --no-fund
npm.cmd run build
npm.cmd test
```

The build compares the checked-in TypeScript against `backend/openapi.json` and fails on drift. After reviewing an intentional backend schema change, regenerate the client with `npm.cmd run generate`, review the diff and rerun build and tests. The generator lives in an npm workspace with an isolated TypeScript 5 compiler because the Angular 22 compiler needs TypeScript 6. The shared application has a single lock file. The build also checks unsafe template operations, required basis labels, fixture exclusion and bundled fonts. Production output lives under `frontend/dist/aimi/browser`.

The browser suite needs installed Chrome, Edge and Playwright Firefox. Stage Firefox while connected using `node_modules/.bin/playwright.cmd install firefox` in `frontend`. Run tests only against a disposable test home, since tests change users, settings, configuration and feed state. Setting `AIMI_TEST_RESET=yes` also enables the destructive reset test. The following commands start in the repository root. Use a new test home for each independent round.

```powershell
$env:AIMI_TEST_HOME = Join-Path (Resolve-Path .) ('.artifacts/browser-' + [guid]::NewGuid())
$env:AIMI_TEST_RESET = 'yes'
$env:AIMI_TEST_PORT = '8765'
.venv/Scripts/aimi.exe demo start --home $env:AIMI_TEST_HOME --port $env:AIMI_TEST_PORT
if ($LASTEXITCODE -ne 0) { throw 'Browser test startup failed' }
Push-Location frontend
try {
    npm.cmd run e2e
    if ($LASTEXITCODE -ne 0) { throw 'Browser tests failed' }
} finally {
    Pop-Location
    Remove-Item Env:AIMI_TEST_RESET
    .venv/Scripts/aimi.exe demo stop --home $env:AIMI_TEST_HOME
}
```

Playwright's Firefox build is a separate target from Firefox ESR. Run the manual browser checklist below on the specified installed browsers before recording independent acceptance.

## Independent browser checklist

Record browser version, display size, role, fixture version, result and tester in the phase round. Use keyboard only through sign-in, navigation, each form, dialog cancellation, confirmation and sign-out. Check visible focus and readable warnings at 100% and 200% browser zoom and at a 320 CSS pixel width. Repeat with reduced motion. Inspect the network panel for outside origins and the console for unexpected errors. Trigger a failed first load and a failed refresh. Confirm no protected data remains after sign-out, group removal or switching to a different identity. Exercise inaccessible direct addresses, invalid fields and stale submissions, and verify successful changes as auditor. Do not include credentials in screenshots.

## Wave 2 focused browser checks · 25 December 2026

The five Wave 2 Playwright workflows passed on Chrome 159.0.8154.113, Edge 159.0.4402.78 and Playwright Firefox 162.0.1 with the production Angular build and a disposable June home on loopback. See the [verification record](wave-2.md) for the full suite and the separate automated native zoom results. All started with keyboard sign-in at 1366 × 768 and reduced motion. The equipment list, detail, master data and simulation bar also passed horizontal reflow checks at 683 × 384 and 320 × 768. These are automated layout checks, separate from manual browser zoom testing.

| Role | Action and observed result |
| --- | --- |
| PM leader | Used Enter to open equipment, expand filters, reject revision zero, search by tag and profile, open LV-05 and inspect L01. Missing temperature, the chart and the evidence table were visible. An inverted interval was rejected. Browser Back restored filters. Master data was denied. Models made no operational call. |
| PM reviewer | Blocked the equipment request before first load and again after recovery. The first error contained no equipment. The second retained the authorized list with a timestamped warning. Sign-out cleared it. |
| PM planner | Selected each speed, toggled story pauses with Enter, cancelled reset with Escape, started the feed, observed a processed change and automatic equipment request with a draft open, then paused. The draft stayed intact. |
| Platform administrator | Opened master data with Enter, checked protected records, created and edited a fleet, cancelled a confirmation, obtained minimal reset status and cancelled reset. Direct equipment access failed. In a separate test, confirming the June reset required a fresh sign-in, including after Back. |

The checks rejected unexpected page exceptions, console errors, off-origin requests and unexpected HTTP errors. Deliberate network aborts exercised the error paths. The browser storage check found no entries. Automated accessibility checks on the equipment list, detail and master data reported no violations under the configured WCAG tags. Continue independent checks on the other target browsers and with actual browser zoom.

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

Run this separate check against an isolated test home. It creates fresh browser profiles, uses synthetic role accounts and tests keyboard access, editor retention, horizontal overflow, the audit view, master data, equipment filters, simulation controls and LV-05 signal history. Use a fresh June home. Browser profiles and generated account details stay private under the test home. Do not share them.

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
