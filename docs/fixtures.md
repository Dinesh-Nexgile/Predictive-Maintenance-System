# Offline equipment catalogue and replay

All equipment, limits, events and resources are synthetic. Run commands from the checkout root in the project virtual environment. Keep the versioned catalogue and fixture directories alongside the backend.

## Verify the source

```powershell
aimi demo validate-catalogue Documentation/PIMS_V3.2_Equipment_Catalogue.json
```

The dry run parses UTF-8, rejects duplicate keys and non-finite values, and reports invalid field paths and profile codes. It leaves the database untouched. The file checksum covers the original bytes. The public digest hashes compact UTF-8 JSON with sorted object keys and preserved array order. The reviewed V3.2 digest is `0139255dc7ec01505cd3ca363bf6c5646f5f51b411fad875633742b18c096a9b`.

| Fixture | Parents | Slots per hour | Groups |
| --- | ---: | ---: | --- |
| june | 12 | 60 | FLEET-NORTH, FLEET-SOUTH |
| land-extra | 4 | 8 | LAND-EXTRA |
| factory | 5 | 10 | FACTORY |
| air | 5 | 10 | AIRCRAFT, SUPPORT |
| marine | 3 | 10 | VESSELS |
| all-equipment | 29 | 98 | All seven groups above |

Each database holds one run and all 20 profile definitions. Only the selected fixture's parents contribute to counts. Select **All equipment** to open the Land, Factory, Aviation and Marine asset details from the same run and advance their readings together with **Start** on Equipment. The single-domain fixtures support their original demo workflows. Factory records use the three fictional DPSU sites. LT-02 uses the high-altitude context with both H and D bands and limits shifted up two points. LT-01 retains standard values.

## Load and check the demo

Start with `aimi demo start` in a fresh demo directory. Sign in with one of the generated local accounts. Keep the credentials file private. To change the fixture, stop the demo, then run `aimi demo prepare --fixture factory --username platform_admin --confirm` for an authorized demo account. This archives the old run and signs out all users. Start the demo again. Use the same procedure with `--fixture june` to restore the original fleet.

June opens at 06:00 Asia/Kolkata on 1 June 2026. The seed loads the preceding 60 days through the reading import service in 18 chunks, each below the 5,000-row limit. At seed 20260601 the 86,400 expected slots contain 84,960 readings and 1,440 genuine gaps on the LV-05 pump temperature channel. An identical replay must report 84,960 duplicates and zero additions. The first full two-hour interval contains 118 readings and two gaps. No zero readings are invented.

Check these starting facts independently of any future assessment.

- The twelve vehicles each have a pump and fan. North has nine of ten available with a minimum of eight. LV-10 is under long-term repair. The two South vehicles are separate.
- LV-03 starts with a high-load shift and remains within its applicable range. LV-05 still reports its other channels. Neither circumstance changes recorded availability.
- LV-07 has importance three and windows from 08:00 through 12:00 on 9, 11 and 16 June. LV-04 already has planned downtime on 9 June. The pump job takes 180 minutes, one pump kit and one day of lead time. A mechanic has 480 minutes per local day. An inspection takes 60 minutes of the same skill and no kit.
- Scheduling, warning, forecast and act-by decisions are intentionally absent at bootstrap. Check them using the corresponding later services.

## Publish a profile

Use an authenticated session. `GET /api/v1/pm/profiles?component_id=<uuid>` requires scoped `pm.asset.read`. It returns ordered revisions and channels with `limit` and `cursor` pagination. A missing component and an out-of-scope component both return 404.

`POST /api/v1/pm/profiles` requires `pm.master.manage`, the session CSRF token in `X-CSRF-Token` and a unique `Idempotency-Key`. Put one portable profile object from the source file under the JSON key `profile`. For a new revision increase `revision` by one. Keep its type, domain, signal codes, units, slots, directions, skill and kit consistent. The server resolves the public defaults and evidence requirements. An identical retry returns the published result. A changed payload under the same key or an edit to an existing revision returns 409. Invalid configuration returns 422.

Each revision installs a distinct primary and alternate mode pair. L01 groups temperature with vibration while retaining an independent temperature threshold. Model qualification starts pending. Publication never switches the current run to a later revision. Loading the run checks profile digests, mode IDs and component bindings. Keep the original files intact when investigating a failed digest check.

## Replay and verification

The feed uses a private script stored separately from the public starting data. It samples from the left edge of each interval. The first hour of each local shift is startup. Low and high steady loads alternate by day. A stopped asset accumulates zero usage. Repair events affect only the serviced component's epoch. An inspection preserves wear. Only recorded actions can change the work state.

The offline generator `aimi.feed.simulation.generate_slice(manifest, start_at, end_at, scenarios, events)` accepts UTC milliseconds and returns readings, gaps, availability events, expected slots and a comparison digest. Keep the same seed, frozen configuration and event history when changing batch lengths. Use `defaults=False` for an isolated scenario without the private fixture script.

```powershell
python -m pytest -q backend/tests/test_catalogue.py backend/tests/test_fixtures.py backend/tests/test_simulation.py
```

| Test file | Observable checks with V3.2 inputs |
| --- | --- |
| test_catalogue.py | 20 profiles, 41 definitions, 40 mode mappings, seven groups, three sites and four journeys. Invalid files, hidden components, replay, concurrent publication and audit uniqueness are exercised. |
| test_fixtures.py | Real SQLite seeding of all five fixtures, North readiness, resources, warm-up digest, duplicate replay and rollback on altered bindings. |
| test_simulation.py | S01–S14 input compatibility, all five durations, directional limits, speed-independent and UUID-independent replay, stopped writers, masks, service events and sub-hour fragments. The untreated June branch checks 60 and 70 completed hours on 8 and 9 June, then a raw threshold crossing on 17 June at 06:00 after 140 operating hours. |

The service-event tests use recorded-event inputs. The full job workflow, downstream decisions and measured warning lead time require their later implementation waves.
