# V3.2 demonstration limits and decision owners

These are demonstration assumptions. Only the named authorities can confirm the corresponding operational requirements. Use the [operator guide](operator.md) and retain every unresolved discrepancy. The tables below reproduce sections 13 and 14 of the [approved plan](../Documentation/IMPLEMENTATION_PLAN_Predictive_Maintenance_V3.2_FINAL.md).

## 23 decisions and future owners

| ID | Question | Answer used in the demo | Who answers it for real-world use |
| --- | --- | --- | --- |
| UR-01 | Which implementation revision governs this demo? | V3.2 supersedes V3.1. Keep earlier files for reference. | Project sponsor |
| UR-04 | Should Predictive Maintenance exchange data with Digital Twin? | No exchange | Product owner |
| UR-05 | Which classification, marking and accreditation rules apply, including approved cryptography? | No markings; the demo controls in Section 4 | Security authority |
| UR-06 | Local accounts, directory or smart card? Is a second factor required? | Local accounts, one factor | Security authority |
| UR-07 | Password, lockout and session limits? | Values in Section 4.1 | Security authority |
| UR-08 | How long are audit records, readings, jobs and decisions kept, and how are they disposed of? | Kept until reset; the last five archived copies are kept | Records authority |
| UR-09 | What outage and data loss are acceptable? | Copies before each reset and on request; restart by hand | Operations |
| UR-10 | How many users and how much data must the system support? | One laptop, up to five signed-in sessions | Operations |
| UR-12 | How do sensor readings arrive, in what format and at what rate? | Synthetic feed, and JSON or CSV import | Maintenance systems owner |
| UR-14 | Expected ranges, thresholds, freshness limits, lead times and minimum history? | Synthetic fleet values, and the model targets in 5.17 | Maintenance engineering |
| UR-15 | Who supplies the failure-mode library? | The synthetic catalogue in §5.18 provides two driver patterns per profile and their checks. | Maintenance engineering |
| UR-19 | How is an approved job withdrawn? Only Planned, In Progress and Completed are defined. | No cancellation; the planner reschedules | Maintenance planning |
| UR-20 | Who are the "authorized users" for cost assumptions, and in which currency? | Planner; one configured currency | Finance |
| UR-21 | Does recorded availability expire if not updated? | No; its time is always shown | Operations |
| UR-22 | Which forecast is judged when several precede a threshold crossing? | The one in force at approval, otherwise the latest before the crossing | Maintenance engineering |
| UR-23 | When must the proposed job start and finish? | Allow preparation, start by the act-by date and finish by the early crossing boundary. See §5.3. | Maintenance planning |
| UR-25 | Which trained algorithms are required? | Three estimators, split conformal calibration and the statistical fallback in §5.17 | Product owner |
| UR-26 | What software runs at a disconnected site, and what does it export? | Documented JSON import | Maintenance systems owner |
| UR-27 | Is volume encryption enough, or must the database file itself be encrypted? | No encryption beyond the laptop's own | Security authority |
| UR-28 | Are the urgency weights and boundaries right? | Values in Section 5.5 | Operations |
| UR-29 | Required languages, browsers and accessibility standard? | English; current Chrome, Edge and Firefox ESR; WCAG 2.2 AA as the design target | Product owner |
| UR-31 | What counts as sufficient data and a similar pattern in PM-F11? | Enough readings for PM-F02 to judge; at least two assets | Maintenance engineering |
| UR-32 | May one planner approve and schedule the same work? | Yes, as the specification describes; both are audited | Security authority |

## 13 risks and responses

| # | Limitation or risk | Effect | Response |
| --- | --- | --- | --- |
| 1 | The demo could be mistaken for a system ready for use | Decisions based on invented data | Banner on every screen, synthetic label on the data, and Section 13.2 |
| 2 | SQLite allows one writer at a time | The feed, worker and users could wait for each other | Short transactions, one batch every three seconds, and the 30-minute laptop run |
| 3 | SQLite's WAL-reset defect affects versions before 3.51.3 | Possible database corruption | Version check at startup, and a pinned SQLite library |
| 4 | The laptop sleeps, restarts or runs out of space during a demo | The story stops | Batches are repeated safely after a restart; the demo guide covers power and disk settings |
| 5 | Training and test histories are synthetic | Results apply only to the tested fixtures | Label every result and keep real-world claims outside this demonstration. |
| 6 | Training data and demo data come from the same kind of generator | Accuracy looks better than it would elsewhere | Harder test set, different seed for the demo fleet, both results shown |
| 7 | The model may miss its targets or fire outside the story's expected days | Demo story changes | Formulas remain as backup; the discrepancy is investigated in Phase 8, never the displayed result |
| 8 | A model file works only with the library versions that trained it | The model stops after an upgrade | Version check, automatic use of the formulas, and retraining |
| 9 | Remaining life assumes wear continues in a similar way | Sudden failures are missed or mistimed | Show the range and uncertainty, and track results in PM-F13 |
| 10 | The worker falls behind at 4× | Late results on screen | The feed waits for the worker before sending the next batch |
| 11 | One pooled radius may fit some profiles poorly | Very wide ranges or poor coverage | Show width and coverage per profile. Block profiles that miss a gate and preserve the statistical route. |
| 12 | Larger training cohorts consume memory or disk | Long setup time | Generate compact batches before the demo. Measure training separately from playback and retain verified local artifacts. |
| 13 | Multiple components belong to one vessel | Double-counted outages or overstated readiness | Count distinct parents, merge intervals and verify N-01 and N-02 separately. |

## 12 reduced controls

| Area | In the demo | Real-world use would still need |
| --- | --- | --- |
| Network | One laptop, local connections only, no HTTPS | Server setup, HTTPS and certificates, firewall, network approval |
| Stored data | The laptop's own protection | Encrypted database, files and backups, with key management |
| Sign-in | Passwords, short lockout, longer sessions | Organisation directory or smart card, second factor, approved password and session limits |
| Decision history | Append-only tables | Tamper-evident hash chain or external store, regular verification, agreed retention |
| Software supply | Fixed library versions | List of components, vulnerability scanning, signed releases |
| Security testing | Login, roles, access limits, form and file checks | Independent security test, accreditation, classification markings |
| Backup | Copies before reset and on request, on the same laptop | Scheduled copies on another device, restore rehearsals, agreed recovery times |
| Performance | Demo pace, 30-minute run, 12 vehicles | Tests with real fleets, more users and long running; a different database if constant availability is needed |
| Logs | Local file | Central collection, alerts and review |
| Data sources | Synthetic feed and file import | Approved connections to real sensors and maintenance systems, data-quality checks, and handling rules for real information |
| Trained model | Synthetic training and test data | Real failure records, engineering approval, a trial beside existing practice, monitoring for falling accuracy, and approved retraining |
| Limits and thresholds | Synthetic values | Values approved by maintenance engineering for each equipment type |
