# Offline qualification for the synthetic V3.2 profiles

## Operator workflow

Run from the repository root in the locked Windows virtual environment. Start once to provision the catalogue and local accounts, then stop the demo. Keep the working directory on a local disk under operator control. Allow several minutes for preparation and evaluation on a two-core machine. The commands show the first prospective campaign. For another candidate, reserve an unused seed before generation and use it for all three commands.

```powershell
aimi model generate --home runtime --seed 731906
aimi model train --home runtime --seed 731906
aimi model evaluate --home runtime --seed 731906
```

Generation creates the cohort manifest and checkpoint arrays under `runtime/cohorts/731904`. Training validates the manifest, fits the three estimators, freezes the decision policy and then opens calibration. Evaluation verifies the candidate, computes a sealed report and registers each revision in the installed database. Administrator activation is a separate decision. A blocked revision remains on the statistical path. Startup never fits a model.

Use the same directory for all three commands. Repeating evaluation verifies the stored report and outcome digest. If an interrupted evaluation left only its reservation, retry the identical candidate. A changed estimator or decision policy needs a new seed and independent parents across every affected profile. Keep the old record and investigate any mismatch before proceeding. Never supply untrusted Joblib files.

## Cohorts and provenance

The V3.2 catalogue has 20 profile types. For each, the generator assigns parents to partitions before it extracts windows. Four main partitions use normal, primary and alternate patterns in proportions 40%, 30%, 30%. It rotates integer remainders over 7, 14, 30, 60 and 90 days. The split is independent of model scores.

| Partition | Per profile | Total | Histories per duration and profile |
| --- | ---: | ---: | ---: |
| Training | 240 | 4,800 | 48 |
| Validation | 40 | 800 | 8 |
| Calibration | 40 | 800 | 8 |
| Test | 80 | 1,600 | 16 |
| Stress | 40 | 800 | 8 |

NumPy SeedSequence gives every parent separate equipment, noise, load, wear, stress and sampling streams. The generation guard rejects presentation tags and variants, the June seed 20260601, shared lineages and matching trajectory fingerprints. The fingerprints cover raw values through the first observed crossing or cutoff, including actual gaps. Only checkpoint arrays and reconstruction metadata are cached. A bounded profile/partition batch is the largest unit written at once.

Each parent has at least 72 steady warm-up samples. The running-hour generator shares the feed's keyed noise, baseline, limits and progression arithmetic. Startup affects usage and observed crossings. Stopped time contributes no operating hours. Synthetic utilization, load phase, onset, ambient temperature, context and severity vary. The predeclared short-follow-up subset ends at about 44% of the intended progression. These histories remain in warning evaluation. They provide no regression or coverage truth.

### Profile qualification experiment

Use a new stopped demo home and a fresh seed. Pass `--profile-campaign` to `aimi model generate`, then run `model train` and `model evaluate` with the same home and seed. The manifest records the protocol. The standard generation path keeps its eight-hour checks and pooled forecast radius.

The profile experiment keeps the 72-reading input and three consecutive scores for confirmation. It scores every two operating hours, includes earlier measured degradation in classifier training, and compares warning thresholds on validation histories for each equipment type. Strong opposing drift on two channels is evaluated by the novelty path using limits from healthy validation readings. The unfiltered forest comparison keeps its ordinary cutoff. The resulting policy must also satisfy the separate novelty validation challenge. It calibrates forecast ranges using independent residuals for the corresponding profile, with at least ten parents per profile. A missing range makes the model forecast unavailable for that profile. The independent statistical path and the qualification targets are the same for both protocols. This offline trial changes the calibration and scoring design from V3.2 and requires a separate review before release.

For a more precise check, pass both `--profile-campaign` and `--extended-cohort` during generation. This keeps 240 training histories per profile and increases calibration to 240 and independent testing to 320 histories per profile. Development validation includes benign opposing-signal noise in addition to its ordinary healthy controls. Evaluation retains every two-hour detection checkpoint and the exact first supported forecast. It records the independent forecast comparison at eight-hour intervals for the other checkpoints. Those additional comparisons are reported separately from qualification.

### Robustness campaign

Add `--robust-campaign` to profile campaign generation with a fresh seed. The generator varies fault onset, wear curves and load schedules, and adds correlated noise, sensor offsets and gaps to healthy and fault histories. The simulated physical crossing time is recorded before adding sensor measurement errors. The shared regressor uses a constant placeholder in the cumulative-usage input slot. Artifact checks reject splits on that slot, and remaining-life support checks use the other 41 inputs. The detector can still use operating hours. The normal training and calibration partitions stay disjoint from evaluation and stress histories. Evaluate robustness by scoring a separate fresh set under paired measurement, age and wear changes, and report cases where either model withholds a forecast.

### Prospective cohort protocol v3.2.2

The v3.2.1 generator assigned nuisance events by the same list index used to order driver classes. Its validation set had no healthy drift and no single-driver spikes or gaps. Its test set put every fault spike and gap on the alternate driver. This made the nuisance mix depend on the role and partition. Preserve both historical records below. Existing v3.2.1 manifests remain readable for verification and sealed evaluations. Training on those cohorts is disabled. Reusing a historical seed in another directory would repeat parent streams.

For each profile, main partition and role, v3.2.2 allocates one twelfth of the parents, rounded to the nearest integer, to **each** of spike, gap and drift. Each parent receives at most one perturbation. The remainder are clean. A separate SeedSequence branch shuffles the assignments, spreads each event across durations and reserves a complete clean control for every role and duration. The small development cohort caps assignments at the available capacity. Stress histories keep their separate assignment, streams and challenge definitions.

| Main partition | Healthy parents per event | Primary parents per event | Alternate parents per event |
| --- | ---: | ---: | ---: |
| Training | 8 | 6 | 6 |
| Validation | 1 | 1 | 1 |
| Calibration | 1 | 1 | 1 |
| Test | 3 | 2 | 2 |

Validation now counts visible episode starts through the same one-hour processing rule used for independent evaluation. A confirmation must start at or after fault onset and become visible strictly before the cutoff. A retained pre-onset confirmation cannot become a new hit. Healthy episode burden includes the combined statistical and model path. Known-fault recall requires the correct confirmed driver. Censored histories remain in recall. Lead comparisons use observed crossings with visible confirmations from both methods and record the paired count and both medians. The estimator settings, threshold search grid, selection order, pooled interval rule and qualification gates are unchanged. Seed 731906 was reserved before this campaign. A new design still requires its own independent decisions for all 20 profiles.

### Prospective results for 731906

Generation produced 4,800 training, 800 validation, 800 calibration, 1,600 test and 800 stress parents. Preparation took 70.61 seconds and fitting took 12.29 seconds here. The independent check reconciled 2,400 test and stress parents, including 861 matched comparisons, with the registered report. The CSV and 206-page PDF reconciled across all 20 profiles.

Only **M01** qualified. The [per-profile record](evidence/qualification-731906.json) lists every missed gate. On the separate 831906 replay, M01 confirmed and selected a model result for each of the ten driver and duration combinations. Its five functional scenarios passed. Of 140 qualification, replay and functional rows, seven passed and 133 remained blocked. These counts apply to this campaign alone. The two older campaigns below remain independent. Do not combine their qualified profiles or select a seed after seeing the results.

### Saved records

- `dataset.json` records version, parent, partition, lineage, role, duration, perturbation, observed follow-up, censoring, trajectory checksum, checkpoint offsets, sampled peak RSS, array size and preparation time. Timings and memory are excluded from the deterministic data checksum.
- `candidate.json` in the cohort folder fixes the estimator fingerprints, features, reference values, selected cutoffs, alternatives, versions, seeds, support envelope and training membership counts before calibration.
- `calibration.json` records per-profile counts, exclusions and one actual and predicted pair for each retained parent.
- `evaluation.lock.json` binds one candidate and calibration digest to the independent cohort. `outcomes.jsonl` retains parent-level warning times, abstentions, forecast pairs, signed errors and classification counts. The tuple of parent, profile revision, epoch and usage identifies a checkpoint.
- `report.json` contains aggregate, profile, driver, duration and separate stress results. Its `digest` hashes canonical JSON excluding that field. The serving registry separately pins the complete file.

## Features and decisions

Feature schema `v3.2-progress-42.1` uses 42 finite float64 values. Before computing anything, the live builder filters by observation and receipt time, epoch and revision, aligns the configured slots, rejects conflicting duplicates and requires increasing usage. A missing configured channel is ineligible. A two-slot type has no third slot and its dependent products are structural zeros. A gap over two usage hours invalidates a steady window. Operating-load and unit matching use the frozen profile, including the shifted high-altitude L03 values.

Compute signed progress as (raw − matched center) / (limit − matched center). For each of primary, alternate and context, emit presence, latest, distance to one, then mean, population standard deviation and centered change per 100 operating hours over each of 5, 24 and 72 aligned samples. Add the three means of 24 pairwise products in primary/alternate, primary/context and alternate/context order. Finish with low/high load encoded 0/1, ambient temperature in °C and cumulative usage in hours. The data generator, live builder and matched-healthy perturbation replay call the same NumPy calculation. The estimator sees no IDs, latent progress, future events, seeds or partition labels.

Require 20 comparable observations for a trend, 72 for ML and at least eight additional operating hours for each subsequent model boundary. Select at most twelve training windows per parent across early, middle and late thirds. Retain all validation, calibration, test and stress checkpoints. Fit one 100-tree IsolationForest on uncontaminated healthy windows, one 100-iteration log-loss classifier on normal and single-driver examples from 15% wear, and one 100-iteration absolute-error regressor on pre-crossing degradation with observed targets. Training uses one CPU thread with internal early stopping disabled. The class order comes from the fitted classifier.

Policy selection first prefers candidates that recognize an unfamiliar joint pattern on a separate development cohort without increasing false episodes over the forest on its healthy controls. The development histories use different random streams from the held-out stress tests. Among candidate policies, validation minimizes healthy episode burden, then maximizes known-pattern recall and median lead improvement over the formula on paired warnings. The classifier uses healthy examples with benign disturbances as normal training examples. Three consecutive scores are needed for confirmation. A known label requires consistent directional evidence. Novelty also requires sustained statistical deviation or an outlying healthy-reference product on at least two of the last three boundaries. The independent statistical method remains available. Predictions outside the lifetime training envelope are withheld.

The training command compares the default life regressor with two tree sizes. All three candidates fit only on training histories. Validation compares first supported forecasts across profiles and uses the other profiles' validation residuals to estimate one provisional radius for each comparison. The selected candidate maximizes the number of profiles in the coverage band, then minimizes the gap to the band and median absolute error. Only the selected regressor is packaged. Its final pooled radius is fitted on the independent calibration partition, and the sealed evaluation applies the existing qualification gates.

Calibration uses the first supported confirmed known checkpoint before crossing per independent parent, with a minimum of ten retained parents per profile. Negative predictions are abstentions. No later checkpoint replaces a failed first one. For n residuals use the one-based order statistic ceil(0.8 × (n + 1)), with no interpolation. The interval is [max(0, point − q), point, point + q] in operating hours. A zero early bound requires timing review. An observed threshold crossing is a separate fact. Marginal coverage relies on exchangeable eligible parents and does not guarantee coverage at every update, duration, profile or distribution shift.

Evaluation uses one-hour reservations and adds one operating hour before a warning becomes visible. Lead uses the first visible pre-crossing confirmation on parents warned by both methods. First-checkpoint, all-update and later-update results are separate. An eligible abstention counts as a miss in the tolerance fraction. Numeric error comparisons require matching forecasts at the same usage. The independent forecast uses SciPy's axis-batched 80% Theil–Sen fits and the same directional bounds and driver selection as the application. Empty comparisons and ties on strict improvement fail qualification.

## Measured offline record

Seed 731904 on Python 3.14.11, NumPy 2.5.5, SciPy 1.18.1 and scikit-learn 1.10.0 produced the following independent service-level results. These synthetic measurements do not establish field performance.

An early reduced smoke test reused some L01 and L03 seed coordinates from this first run. The full candidate used only its own training and validation cohorts for fitting and threshold selection. Development samples now have separate parent IDs and random streams. The [Wave 3 verification record](wave-3.md) reports the repeat on a fully separate seed and the replay results.

- Preparation took 73.28 seconds. Arrays occupied 91,027,470 bytes and sampled process RSS peaked at 122,204,160 bytes. The three fits took 7.91 seconds, separately from threshold selection, calibration and evaluation. Evaluation took 133.73 seconds in the shared test environment.
- Training retained 19,941 healthy forest examples, 44,111 classifier examples and 26,845 regressor examples. The chosen classifier cutoff was 0.55 and forest cutoff 0.6303791053478308.
- Of 800 calibration parents, 320 were healthy, 37 were censored and one produced an invalid negative prediction. The remaining 442 independent residuals gave order 355 and q = 61.48860002956263 hours. Every profile had at least 21 eligible parents.
- The main comparison had 960 true positives, 22 false-positive parents and no false negatives. There were 36 combined warning episodes in 301,070 healthy hours, or 0.1196 per thousand hours. First paired median lead was 266.5 hours versus 259.5 for the formula. Across 884 observed fault crossings, 858 first estimates paired, 26 were unavailable, and 666 of the 858 ML intervals included the observation. Another 76 fault parents were censored.
- The separate stress challenge confirmed one unknown among 200 joint cases, with 200 matched healthy controls. Filtered novelty had 30 false episodes versus 36 unfiltered over 446,966 healthy hours across main and stress. The minimal shared gate passed. **382 stress parents with unsupported patterns were classified as known.** This result limits confidence in unfamiliar-pattern handling.

### Revision 1 outcomes

Every row below passed recall, paired sample count, healthy exposure, duration, driver and median error checks. The reasons column lists the failed thresholds without rounding a boundary into a pass.

| Profile | Outcome | Failed checks |
| --- | --- | --- |
| L01 | Blocked | Precision, false episodes, coverage below 75% |
| L02 | Qualified | None |
| L03 | Blocked | Lead, coverage above 90% |
| L04 | Blocked | Lead |
| L05 | Blocked | Lead, coverage above 90% |
| M01 | Qualified | None |
| M02 | Blocked | False episodes, coverage below 75% |
| M03 | Blocked | Coverage above 90% |
| M04 | Qualified | None |
| M05 | Blocked | Coverage below 75% |
| A01 | Blocked | False episodes |
| A02 | Blocked | Coverage above 90% |
| A03 | Blocked | Lead, coverage above 90% |
| A04 | Blocked | Lead |
| A05 | Blocked | Lead, coverage above 90% |
| N01 | Blocked | Coverage below 75% |
| N02 | Blocked | False episodes, coverage below 75% |
| N03 | Blocked | Coverage below 75% |
| N04 | Blocked | Lead, coverage below 75% |
| N05 | Blocked | Coverage below 75% |

| Reproducibility key | SHA-256 |
| --- | --- |
| Data | `4ea264af88cc023eec6f42473db8e902d56b5b8bf73211a3027e8834943f91b4` |
| Candidate | `86a444f935706f8d1c7674e99ac14c51cd8fc6ab05bbead004f521d67df557b5` |
| Outcomes | `715155a2f3710a35a5638c56b93b729e06321a41111357fc749d2853318e9c21` |
| Report body | `758924706fc5a66aa5bb6c470441ba1ed066cb8ac9c83eb074b927d3cb3a2eca` |

Run `python -m pytest -q backend/tests/test_ml_features.py backend/tests/test_ml_offline.py` for independent hand calculations, feed parity, reduced-cohort replay and refusal cases. Reduced cohorts always fail full release checks. The outcome file contains only synthetic histories and remains local to the offline operator.


## Independent repeat after development isolation

The second cohort used seed 731905 for all five partitions. The catalogue and feature contract stayed fixed. The frozen training procedure selected its policy using that cohort’s own validation parents. The calibration set contributed 443 usable histories with rank 356 and q = 65.7342 hours. All three shared gates passed. Unfamiliar patterns remain a limitation, as documented in the [verification record](wave-3.md).

| Revision | Decision | Failed gates |
| --- | --- | --- |
| L01 | Blocked | Precision, false episodes |
| L02 | Qualified | None |
| L03 | Blocked | Lead |
| L04 | Blocked | Lead, coverage above 90% |
| L05 | Blocked | Lead, coverage above 90% |
| M01 | Blocked | Lead |
| M02 | Blocked | False episodes, coverage below 75% |
| M03 | Qualified | None |
| M04 | Blocked | Lead |
| M05 | Blocked | Coverage below 75% |
| A01 | Blocked | False episodes |
| A02 | Qualified | None |
| A03 | Blocked | Lead, coverage above 90% |
| A04 | Blocked | Lead, coverage above 90% |
| A05 | Blocked | Lead, coverage above 90% |
| N01 | Blocked | Coverage below 75% |
| N02 | Blocked | False episodes |
| N03 | Blocked | Coverage below 75% |
| N04 | Blocked | Lead |
| N05 | Blocked | Lead |

| Profile | Matched forecasts | Median lead, model / formula (h) | Median absolute error, model / formula (h) | Coverage |
| --- | ---: | ---: | ---: | ---: |
| A02 | 42 | 136 / 130 | 8.50 / 1,137.87 | 88.10% |
| L02 | 43 | 220.5 / 214 | 17.40 / 844.06 | 79.07% |
| M03 | 43 | 186 / 185 | 9.68 / 906.69 | 88.37% |

All three had 100% measured precision and recall with zero false episodes in their individual synthetic test partitions. The one-hour lead difference on M03 illustrates how a passing comparison can depend on the sample.

| Reproducibility key | SHA-256 |
| --- | --- |
| Data | `e01be5b0305899d54d5504b5bf11601cf80bf9b4caadf1016631251a440179bf` |
| Candidate | `b19eeb7d4a5bd56d1cd55ed28690df185ada6def38d59aea3c812423b49439a8` |
| Report body | `d52db379220774f44463640b4e511f036aa8539a72e339c041c4fb3c55f00a38` |
| Complete report file | `4cadd045cc1173d78c39334808d4aa632d506d18fcde9ac6139d7ee70abced1e` |
