CREATE TABLE pm_site (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, timezone TEXT NOT NULL
) STRICT;
CREATE TABLE pm_fleet (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_equipment_type (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_asset_group (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_reporting_group (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  last_contact_at INTEGER
) STRICT;

CREATE TABLE pm_asset (
  id TEXT PRIMARY KEY,
  tag TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  fleet_id TEXT REFERENCES pm_fleet(id),
  equipment_type_id TEXT NOT NULL REFERENCES pm_equipment_type(id),
  reporting_group_id TEXT NOT NULL REFERENCES pm_reporting_group(id),
  asset_class TEXT NOT NULL,
  usage_unit TEXT NOT NULL DEFAULT 'h',
  operational_importance INTEGER NOT NULL CHECK (operational_importance BETWEEN 1 AND 4),
  in_scope INTEGER NOT NULL DEFAULT 1 CHECK (in_scope IN (0,1)),
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic'),
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE INDEX ix_asset_group ON pm_asset(asset_group_id);
CREATE INDEX ix_asset_site ON pm_asset(site_id);
CREATE INDEX ix_asset_fleet ON pm_asset(fleet_id);
CREATE INDEX ix_asset_type ON pm_asset(equipment_type_id);

CREATE TABLE pm_component_type (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_component (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  name TEXT NOT NULL,
  parts_batch TEXT,
  is_required INTEGER NOT NULL DEFAULT 1 CHECK (is_required IN (0,1)),
  installed_at INTEGER,
  trend_start_at INTEGER,                  -- reset when repaired or replaced
  UNIQUE (asset_id, name)
) STRICT;
CREATE INDEX ix_component_type ON pm_component(component_type_id, parts_batch);
CREATE TABLE pm_signal_type (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, unit TEXT NOT NULL
) STRICT;
CREATE TABLE pm_component_signal (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  signal_type_id TEXT NOT NULL REFERENCES pm_signal_type(id),
  issue_group TEXT NOT NULL,
  is_required INTEGER NOT NULL DEFAULT 1 CHECK (is_required IN (0,1)),
  UNIQUE (component_id, signal_type_id)
) STRICT;
CREATE TABLE pm_freshness_rule (
  id TEXT PRIMARY KEY,
  signal_type_id TEXT REFERENCES pm_signal_type(id),
  asset_class TEXT,
  max_age_min INTEGER NOT NULL CHECK (max_age_min > 0),
  CHECK (signal_type_id IS NOT NULL OR asset_class IS NOT NULL)
) STRICT;
CREATE UNIQUE INDEX ux_freshness_rule ON pm_freshness_rule(ifnull(signal_type_id,''), ifnull(asset_class,''));

CREATE TABLE pm_operating_condition (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  match_json TEXT NOT NULL CHECK (json_valid(match_json)),
  priority INTEGER NOT NULL UNIQUE
) STRICT;
CREATE TABLE pm_expected_profile (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  signal_type_id TEXT NOT NULL REFERENCES pm_signal_type(id),
  operating_condition_id TEXT NOT NULL REFERENCES pm_operating_condition(id),
  expected_low REAL NOT NULL,
  expected_high REAL NOT NULL,
  version_no INTEGER NOT NULL DEFAULT 1,
  UNIQUE (component_type_id, signal_type_id, operating_condition_id, version_no),
  CHECK (expected_high > expected_low)
) STRICT;
CREATE TABLE pm_maintenance_threshold (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  signal_type_id TEXT NOT NULL REFERENCES pm_signal_type(id),
  operating_condition_id TEXT NOT NULL REFERENCES pm_operating_condition(id),
  threshold REAL NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('above','below')),
  lead_time_days INTEGER NOT NULL CHECK (lead_time_days >= 0),
  version_no INTEGER NOT NULL DEFAULT 1,
  UNIQUE (component_type_id, signal_type_id, operating_condition_id, version_no)
) STRICT;

CREATE TABLE pm_observation (
  id INTEGER PRIMARY KEY,
  component_signal_id TEXT NOT NULL REFERENCES pm_component_signal(id),
  observed_at INTEGER NOT NULL,
  received_at INTEGER NOT NULL,
  value REAL NOT NULL,
  usage_reading REAL,
  operating_condition_id TEXT REFERENCES pm_operating_condition(id),
  context_json TEXT CHECK (context_json IS NULL OR json_valid(context_json)),
  import_batch_id TEXT REFERENCES core_import_batch(id),
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic'),
  UNIQUE (component_signal_id, observed_at)
) STRICT;

CREATE TABLE pm_availability_record (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  status TEXT NOT NULL CHECK (status IN ('known_available','known_unavailable','unknown')),
  note TEXT,
  observed_at INTEGER NOT NULL,
  received_at INTEGER NOT NULL,
  recorded_by TEXT REFERENCES core_user(id)
) STRICT;
CREATE INDEX ix_availability_asset ON pm_availability_record(asset_id, observed_at DESC);
CREATE TABLE pm_assessment (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  assessed_at INTEGER NOT NULL,
  condition TEXT NOT NULL CHECK (condition IN ('healthy','watch','critical','unassessed')),
  basis TEXT NOT NULL CHECK (basis IN ('current','last_known')),
  is_incomplete INTEGER NOT NULL CHECK (is_incomplete IN (0,1)),
  signals_json TEXT NOT NULL CHECK (json_valid(signals_json))
) STRICT;
CREATE INDEX ix_assessment_component ON pm_assessment(component_id, assessed_at DESC);
CREATE TABLE pm_asset_state (               -- projection
  asset_id TEXT PRIMARY KEY REFERENCES pm_asset(id),
  condition TEXT NOT NULL CHECK (condition IN ('healthy','watch','critical','unassessed')),
  driving_component_id TEXT REFERENCES pm_component(id),
  is_incomplete INTEGER NOT NULL CHECK (is_incomplete IN (0,1)),
  assessed_at INTEGER,
  availability TEXT NOT NULL CHECK (availability IN ('known_available','known_unavailable','unknown')),
  availability_observed_at INTEGER
) STRICT;

CREATE TABLE pm_model_version (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  version_no INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'registered' CHECK (status IN ('registered','active','retired')),
  trained_at INTEGER NOT NULL,
  training_json TEXT NOT NULL CHECK (json_valid(training_json)),   -- seeds, settings, parents in each set, library versions
  data_sha256 TEXT NOT NULL,
  input_version TEXT NOT NULL,
  file_name TEXT NOT NULL,
  file_sha256 TEXT NOT NULL,
  warning_level REAL NOT NULL CHECK (warning_level > 0 AND warning_level < 1),
  model_accuracy_json TEXT NOT NULL CHECK (json_valid(model_accuracy_json)),
  formula_accuracy_json TEXT NOT NULL CHECK (json_valid(formula_accuracy_json)),
  targets_met INTEGER NOT NULL CHECK (targets_met IN (0,1)),
  activated_by TEXT REFERENCES core_user(id),
  activated_at INTEGER,
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic'),
  UNIQUE (component_type_id, version_no),
  CHECK (status <> 'active' OR (targets_met = 1 AND activated_at IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX ux_model_active ON pm_model_version(component_type_id) WHERE status = 'active';
CREATE TABLE pm_model_result (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  assessed_at INTEGER NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('model','formula')),
  backup_reason TEXT,
  model_version_id TEXT REFERENCES pm_model_version(id),
  problem_class TEXT CHECK (problem_class IN ('normal','bearing_wear','seal_leak')),
  score REAL CHECK (score BETWEEN 0 AND 1),
  remaining_early REAL, remaining_expected REAL, remaining_late REAL,
  explanation_json TEXT CHECK (explanation_json IS NULL OR json_valid(explanation_json)),
  inputs_json TEXT NOT NULL CHECK (json_valid(inputs_json)),
  formula_json TEXT NOT NULL CHECK (json_valid(formula_json)),     -- the formula's result, always stored
  CHECK (method = 'formula' OR (model_version_id IS NOT NULL AND score IS NOT NULL AND explanation_json IS NOT NULL)),
  CHECK (method = 'model' OR backup_reason IS NOT NULL)
) STRICT;
CREATE INDEX ix_model_result ON pm_model_result(component_id, assessed_at DESC);

CREATE TABLE pm_anomaly (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  issue_group TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('active','inactive','resolved')),
  severity TEXT NOT NULL CHECK (severity IN ('watch','critical')),
  change_began_at INTEGER NOT NULL,
  detected_at INTEGER NOT NULL,
  deviation REAL NOT NULL,
  signals_json TEXT NOT NULL CHECK (json_valid(signals_json)),
  operating_condition_id TEXT NOT NULL REFERENCES pm_operating_condition(id),
  method TEXT NOT NULL CHECK (method IN ('model','formula')),
  model_result_id TEXT NOT NULL REFERENCES pm_model_result(id),   -- result that first raised it
  resolved_at INTEGER
) STRICT;
CREATE UNIQUE INDEX ux_anomaly_unresolved ON pm_anomaly(component_id, issue_group) WHERE status <> 'resolved';
CREATE TABLE pm_anomaly_history (
  id TEXT PRIMARY KEY,
  anomaly_id TEXT NOT NULL REFERENCES pm_anomaly(id),
  occurred_at INTEGER NOT NULL,
  change TEXT NOT NULL CHECK (change IN ('opened','worsened','improved','inactive','reactivated','resolved')),
  severity TEXT NOT NULL,
  deviation REAL NOT NULL,
  signals_json TEXT NOT NULL CHECK (json_valid(signals_json))
) STRICT;
CREATE INDEX ix_anomaly_history ON pm_anomaly_history(anomaly_id, occurred_at);

CREATE TABLE pm_usage_plan (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  from_date TEXT NOT NULL,
  to_date TEXT NOT NULL,
  daily_usage REAL NOT NULL CHECK (daily_usage >= 0),
  is_reliable INTEGER NOT NULL CHECK (is_reliable IN (0,1)),
  entered_by TEXT NOT NULL REFERENCES core_user(id),
  entered_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (to_date >= from_date)
) STRICT;
CREATE INDEX ix_usage_asset ON pm_usage_plan(asset_id, from_date);
CREATE TABLE pm_forecast (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  version_no INTEGER NOT NULL,
  issued_at INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('available','unavailable')),
  unavailable_reason TEXT,
  next_review_action TEXT,
  threshold_id TEXT REFERENCES pm_maintenance_threshold(id),
  issued_usage REAL,
  remaining_early REAL, remaining_expected REAL, remaining_late REAL,
  early_date TEXT, expected_date TEXT, late_date TEXT,
  act_by_date TEXT,
  usage_assumption_json TEXT CHECK (usage_assumption_json IS NULL OR json_valid(usage_assumption_json)),
  uncertainty_json TEXT NOT NULL CHECK (json_valid(uncertainty_json)),
  change_cause TEXT NOT NULL CHECK (change_cause IN ('first','condition','usage','threshold','work_completed','method')),
  method TEXT CHECK (method IN ('model','formula')),
  model_result_id TEXT REFERENCES pm_model_result(id),
  UNIQUE (component_id, version_no),
  CHECK (status = 'available' OR (unavailable_reason IS NOT NULL AND next_review_action IS NOT NULL)),
  CHECK (status = 'unavailable' OR (method IS NOT NULL AND model_result_id IS NOT NULL)),
  CHECK (status = 'unavailable' OR (remaining_early <= remaining_expected AND remaining_expected <= remaining_late))
) STRICT;
CREATE INDEX ix_forecast_dates ON pm_forecast(early_date, act_by_date);

CREATE TABLE pm_failure_mode (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  issue_group TEXT NOT NULL,
  pattern_json TEXT NOT NULL CHECK (json_valid(pattern_json)),
  suspected_condition TEXT NOT NULL,
  confirmation_check TEXT NOT NULL,
  version_no INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE TABLE pm_action_option (
  id TEXT PRIMARY KEY,
  failure_mode_id TEXT REFERENCES pm_failure_mode(id),   -- NULL: general inspection
  name TEXT NOT NULL,
  duration_min INTEGER NOT NULL CHECK (duration_min > 0),
  interruption_min INTEGER NOT NULL CHECK (interruption_min >= 0),
  implications TEXT NOT NULL,
  compatibility_group TEXT,
  usual_parts_json TEXT NOT NULL CHECK (json_valid(usual_parts_json)),
  usual_skills_json TEXT NOT NULL CHECK (json_valid(usual_skills_json))
) STRICT;

CREATE TABLE pm_local_record (              -- site warnings and findings, imported later
  id TEXT PRIMARY KEY,
  external_ref TEXT NOT NULL UNIQUE,
  reporting_group_id TEXT NOT NULL REFERENCES pm_reporting_group(id),
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  kind TEXT NOT NULL CHECK (kind IN ('warning','finding')),
  body TEXT NOT NULL,
  occurred_at INTEGER NOT NULL,
  visible_at INTEGER NOT NULL,
  import_batch_id TEXT NOT NULL REFERENCES core_import_batch(id)
) STRICT;

CREATE TABLE pm_alert (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  anomaly_id TEXT REFERENCES pm_anomaly(id),
  local_record_id TEXT REFERENCES pm_local_record(id),
  forecast_id TEXT REFERENCES pm_forecast(id),
  state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','acknowledged','planned','closed')),
  urgency TEXT NOT NULL CHECK (urgency IN ('urgent','high','medium','low')),
  urgency_score INTEGER NOT NULL,
  urgency_reasons_json TEXT NOT NULL CHECK (json_valid(urgency_reasons_json)),
  owner_user_id TEXT REFERENCES core_user(id),
  next_action TEXT,
  review_date TEXT,
  act_by_date TEXT,
  first_overdue_act_by_date TEXT,          -- kept visible once missed
  first_identified_at INTEGER NOT NULL,
  visible_at INTEGER NOT NULL,
  closed_at INTEGER,
  closure_reason TEXT CHECK (closure_reason IN ('confirmed_resolution','expected_behaviour','duplicate','other')),
  closure_note TEXT,
  duplicate_of_id TEXT REFERENCES pm_alert(id),
  previous_alert_id TEXT REFERENCES pm_alert(id),
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (anomaly_id IS NOT NULL OR local_record_id IS NOT NULL),
  CHECK ((state = 'closed') = (closure_reason IS NOT NULL)),
  CHECK ((closure_reason IS 'duplicate') = (duplicate_of_id IS NOT NULL)),
  CHECK (closure_reason IS NOT 'other' OR closure_note IS NOT NULL),
  CHECK (duplicate_of_id IS NULL OR duplicate_of_id <> id)
) STRICT;
CREATE UNIQUE INDEX ux_alert_anomaly ON pm_alert(anomaly_id) WHERE state <> 'closed';
CREATE INDEX ix_alert_worklist ON pm_alert(state, urgency_score DESC, act_by_date);
CREATE INDEX ix_alert_asset ON pm_alert(asset_id);
CREATE INDEX ix_alert_owner ON pm_alert(owner_user_id, state);
CREATE TABLE pm_alert_history (
  id TEXT PRIMARY KEY,
  alert_id TEXT NOT NULL REFERENCES pm_alert(id),
  occurred_at INTEGER NOT NULL,
  actor_user_id TEXT REFERENCES core_user(id),
  change TEXT NOT NULL,
  snapshot_json TEXT NOT NULL CHECK (json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_alert_history ON pm_alert_history(alert_id, occurred_at);

CREATE TABLE pm_recommendation (
  id TEXT PRIMARY KEY,
  alert_id TEXT NOT NULL REFERENCES pm_alert(id),
  version_no INTEGER NOT NULL,
  what_changed_json TEXT NOT NULL CHECK (json_valid(what_changed_json)),
  failure_mode_id TEXT REFERENCES pm_failure_mode(id),
  evidence_gaps_json TEXT NOT NULL CHECK (json_valid(evidence_gaps_json)),
  action_option_id TEXT NOT NULL REFERENCES pm_action_option(id),
  alternatives_json TEXT NOT NULL CHECK (json_valid(alternatives_json)),
  timing_reason TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE (alert_id, version_no)
) STRICT;
CREATE TABLE pm_recommendation_evidence (
  recommendation_id TEXT NOT NULL REFERENCES pm_recommendation(id),
  observation_id INTEGER NOT NULL REFERENCES pm_observation(id),
  PRIMARY KEY (recommendation_id, observation_id)
) STRICT;
CREATE TABLE pm_action_decision (
  id TEXT PRIMARY KEY,
  recommendation_id TEXT NOT NULL REFERENCES pm_recommendation(id),
  action_option_id TEXT NOT NULL REFERENCES pm_action_option(id),
  is_override INTEGER NOT NULL CHECK (is_override IN (0,1)),
  reason TEXT,
  snapshot_json TEXT NOT NULL CHECK (json_valid(snapshot_json)),
  decided_by TEXT NOT NULL REFERENCES core_user(id),
  decided_at INTEGER NOT NULL,
  CHECK (is_override = 0 OR reason IS NOT NULL)
) STRICT;

CREATE TABLE pm_job (
  id TEXT PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  alert_id TEXT NOT NULL REFERENCES pm_alert(id),
  action_decision_id TEXT NOT NULL REFERENCES pm_action_decision(id),
  owner_user_id TEXT NOT NULL REFERENCES core_user(id),
  technician_user_id TEXT REFERENCES core_user(id),
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','in_progress','completed')),
  duration_min INTEGER NOT NULL CHECK (duration_min > 0),
  started_at INTEGER,
  completed_at INTEGER,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE INDEX ix_job_asset ON pm_job(asset_id, status);
CREATE INDEX ix_job_alert ON pm_job(alert_id);
CREATE INDEX ix_job_technician ON pm_job(technician_user_id, status);

CREATE TABLE pm_service_window (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  note TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at)
) STRICT;
CREATE INDEX ix_window_asset ON pm_service_window(asset_id, start_at);
CREATE TABLE pm_downtime (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  reason TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at)
) STRICT;
CREATE INDEX ix_downtime_asset ON pm_downtime(asset_id, start_at);
CREATE TABLE pm_minimum_requirement (
  id TEXT PRIMARY KEY,
  asset_group_id TEXT REFERENCES pm_asset_group(id),
  site_id TEXT REFERENCES pm_site(id),
  fleet_id TEXT REFERENCES pm_fleet(id),
  equipment_type_id TEXT REFERENCES pm_equipment_type(id),
  min_available INTEGER NOT NULL CHECK (min_available >= 0),
  from_date TEXT NOT NULL,
  to_date TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK ((asset_group_id IS NOT NULL) + (site_id IS NOT NULL) + (fleet_id IS NOT NULL)
         + (equipment_type_id IS NOT NULL) = 1)
) STRICT;
CREATE TABLE pm_commitment (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  asset_id TEXT REFERENCES pm_asset(id),   -- NULL: any assets of the group
  required_assets INTEGER NOT NULL CHECK (required_assets > 0),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at)
) STRICT;

CREATE TABLE pm_schedule_evaluation (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  evaluated_at INTEGER NOT NULL,
  result TEXT NOT NULL CHECK (result IN ('recommended','provisional','unresolved')),
  candidates_json TEXT NOT NULL CHECK (json_valid(candidates_json))
) STRICT;
CREATE INDEX ix_schedule_job ON pm_schedule_evaluation(job_id, evaluated_at DESC);
CREATE TABLE pm_shared_stop (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL
) STRICT;
CREATE TABLE pm_booking (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL UNIQUE REFERENCES pm_job(id),
  shared_stop_id TEXT REFERENCES pm_shared_stop(id),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  confirmed_by TEXT NOT NULL REFERENCES core_user(id),
  confirmed_at INTEGER NOT NULL,
  exception_reason TEXT,
  review_required INTEGER NOT NULL DEFAULT 0 CHECK (review_required IN (0,1)),
  review_causes_json TEXT CHECK (review_causes_json IS NULL OR json_valid(review_causes_json)),
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at),
  CHECK (review_required = 0 OR review_causes_json IS NOT NULL)
) STRICT;
CREATE INDEX ix_booking_period ON pm_booking(start_at, end_at);
CREATE INDEX ix_booking_review ON pm_booking(review_required) WHERE review_required = 1;
CREATE TABLE pm_booking_revision (
  id TEXT PRIMARY KEY,
  booking_id TEXT NOT NULL REFERENCES pm_booking(id),
  revision_no INTEGER NOT NULL,
  old_start_at INTEGER, old_end_at INTEGER,
  new_start_at INTEGER NOT NULL, new_end_at INTEGER NOT NULL,
  actor_user_id TEXT NOT NULL REFERENCES core_user(id),
  occurred_at INTEGER NOT NULL,
  reason TEXT,
  UNIQUE (booking_id, revision_no),
  CHECK (revision_no = 1 OR reason IS NOT NULL)
) STRICT;

CREATE TABLE pm_job_completion (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  finding TEXT NOT NULL CHECK (finding IN
    ('suspected_confirmed','different_condition','no_issue_found','not_verified')),
  finding_detail TEXT,
  work_performed TEXT NOT NULL,
  downtime_start_at INTEGER NOT NULL,
  downtime_end_at INTEGER NOT NULL,
  recorded_by TEXT NOT NULL REFERENCES core_user(id),
  recorded_at INTEGER NOT NULL,
  supersedes_id TEXT UNIQUE REFERENCES pm_job_completion(id),
  correction_reason TEXT,
  CHECK (downtime_end_at >= downtime_start_at),
  CHECK ((supersedes_id IS NULL) = (correction_reason IS NULL))
) STRICT;
CREATE INDEX ix_completion_job ON pm_job_completion(job_id);
CREATE TABLE pm_cost_line (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES pm_job(id),
  shared_stop_id TEXT REFERENCES pm_shared_stop(id),
  kind TEXT NOT NULL CHECK (kind IN ('labour','parts','other')),
  labour_min INTEGER,
  amount_minor INTEGER,                    -- NULL: not recorded
  currency TEXT NOT NULL,
  recorded_by TEXT NOT NULL REFERENCES core_user(id),
  recorded_at INTEGER NOT NULL,
  CHECK ((job_id IS NULL) <> (shared_stop_id IS NULL))
) STRICT;
CREATE TABLE pm_outcome (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  status TEXT NOT NULL CHECK (status IN ('resolved','awaiting_evidence','follow_up_required')),
  basis_json TEXT NOT NULL CHECK (json_valid(basis_json)),
  assessed_at INTEGER NOT NULL,
  overridden_by TEXT REFERENCES core_user(id),
  override_reason TEXT,
  CHECK ((overridden_by IS NULL) = (override_reason IS NULL))
) STRICT;
CREATE INDEX ix_outcome_job ON pm_outcome(job_id, assessed_at DESC);

CREATE TABLE pm_cost_assumption_set (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  version_no INTEGER NOT NULL,
  equipment_type_id TEXT NOT NULL REFERENCES pm_equipment_type(id),
  alternative TEXT NOT NULL CHECK (alternative IN ('breakdown','fixed_interval')),
  interval_days INTEGER,
  downtime_min INTEGER NOT NULL CHECK (downtime_min >= 0),
  labour_min INTEGER,
  labour_rate_minor INTEGER,
  parts_minor INTEGER,
  hourly_downtime_minor INTEGER,
  other_json TEXT CHECK (other_json IS NULL OR json_valid(other_json)),
  currency TEXT NOT NULL,
  reason TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL,
  UNIQUE (name, version_no),
  CHECK (alternative = 'breakdown' OR interval_days > 0)
) STRICT;
CREATE TABLE pm_cost_comparison (
  id TEXT PRIMARY KEY,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  assumption_set_id TEXT NOT NULL REFERENCES pm_cost_assumption_set(id),
  scope_json TEXT NOT NULL CHECK (json_valid(scope_json)),
  from_date TEXT NOT NULL, to_date TEXT NOT NULL,
  result_json TEXT NOT NULL CHECK (json_valid(result_json)),
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL
) STRICT;
CREATE TABLE pm_plan_option (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  from_date TEXT NOT NULL, to_date TEXT NOT NULL,
  changes_json TEXT NOT NULL CHECK (json_valid(changes_json)),
  result_json TEXT CHECK (result_json IS NULL OR json_valid(result_json)),
  inputs_sha256 TEXT,
  evaluated_at INTEGER,
  applied_at INTEGER,
  applied_by TEXT REFERENCES core_user(id),
  created_by TEXT NOT NULL REFERENCES core_user(id),
  version INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE pm_comparison_group (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  operating_condition_id TEXT REFERENCES pm_operating_condition(id),
  parts_batch TEXT,
  from_date TEXT NOT NULL, to_date TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES core_user(id)
) STRICT;
CREATE TABLE pm_shared_finding (
  id TEXT PRIMARY KEY,
  comparison_group_id TEXT NOT NULL REFERENCES pm_comparison_group(id),
  issue_group TEXT NOT NULL,
  pattern_json TEXT NOT NULL CHECK (json_valid(pattern_json)),
  status TEXT NOT NULL DEFAULT 'to_be_checked' CHECK (status IN ('to_be_checked','checked')),
  check_note TEXT,
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE TABLE pm_shared_finding_asset (
  shared_finding_id TEXT NOT NULL REFERENCES pm_shared_finding(id),
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  result TEXT NOT NULL CHECK (result IN ('affected','not_affected','unassessed')),
  evidence_json TEXT NOT NULL CHECK (json_valid(evidence_json)),
  PRIMARY KEY (shared_finding_id, asset_id)
) STRICT;
CREATE TABLE pm_group_followup (
  id TEXT PRIMARY KEY,
  shared_finding_id TEXT NOT NULL REFERENCES pm_shared_finding(id),
  action TEXT NOT NULL,
  owner_user_id TEXT NOT NULL REFERENCES core_user(id),
  due_date TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL
) STRICT;

CREATE TABLE pm_part (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  lead_time_days INTEGER CHECK (lead_time_days >= 0),
  lead_time_reliable INTEGER NOT NULL DEFAULT 0 CHECK (lead_time_reliable IN (0,1)),
  CHECK (lead_time_reliable = 0 OR lead_time_days IS NOT NULL)
) STRICT;
CREATE TABLE pm_part_stock (
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
  as_of_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (part_id, site_id)
) STRICT;
CREATE TABLE pm_part_delivery (
  id TEXT PRIMARY KEY,
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  expected_date TEXT NOT NULL,
  received_at INTEGER,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE INDEX ix_delivery_part ON pm_part_delivery(part_id, site_id, expected_date);
CREATE TABLE pm_skill (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_crew_capacity (
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  skill_id TEXT NOT NULL REFERENCES pm_skill(id),
  capacity_date TEXT NOT NULL,
  capacity_min INTEGER NOT NULL CHECK (capacity_min >= 0),
  version INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (site_id, skill_id, capacity_date)
) STRICT;
CREATE TABLE pm_job_part (
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  PRIMARY KEY (job_id, part_id)
) STRICT;
CREATE TABLE pm_job_skill (
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  skill_id TEXT NOT NULL REFERENCES pm_skill(id),
  crew_min INTEGER NOT NULL CHECK (crew_min > 0),
  PRIMARY KEY (job_id, skill_id)
) STRICT;
CREATE TABLE pm_part_allocation (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  delivery_id TEXT REFERENCES pm_part_delivery(id),    -- NULL: from stock on hand
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  confirmed_by TEXT NOT NULL REFERENCES core_user(id),
  confirmed_at INTEGER NOT NULL,
  released_at INTEGER
) STRICT;
CREATE INDEX ix_part_allocation ON pm_part_allocation(part_id, site_id) WHERE released_at IS NULL;
CREATE TABLE pm_crew_allocation (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  skill_id TEXT NOT NULL REFERENCES pm_skill(id),
  capacity_date TEXT NOT NULL,
  minutes INTEGER NOT NULL CHECK (minutes > 0),
  released_at INTEGER
) STRICT;
CREATE INDEX ix_crew_allocation ON pm_crew_allocation(site_id, skill_id, capacity_date) WHERE released_at IS NULL;

CREATE TABLE pm_independent_fault (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  description TEXT NOT NULL,
  occurred_at INTEGER NOT NULL,
  prior_alert_id TEXT REFERENCES pm_alert(id),         -- NULL: missed warning
  recorded_by TEXT NOT NULL REFERENCES core_user(id),
  recorded_at INTEGER NOT NULL
) STRICT;
CREATE TABLE pm_prediction_review (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  alert_id TEXT REFERENCES pm_alert(id),
  forecast_id TEXT REFERENCES pm_forecast(id),
  job_completion_id TEXT REFERENCES pm_job_completion(id),
  warning_result TEXT CHECK (warning_result IN ('confirmed','different_or_absent','awaiting')),
  crossing_observed_at INTEGER,
  crossing_usage REAL,
  forecast_result TEXT CHECK (forecast_result IN ('before','within','after','unverified')),
  recorded_at INTEGER NOT NULL,
  recorded_by TEXT REFERENCES core_user(id),
  supersedes_id TEXT UNIQUE REFERENCES pm_prediction_review(id),
  correction_reason TEXT,
  CHECK (alert_id IS NOT NULL OR forecast_id IS NOT NULL),
  CHECK (forecast_result IS NULL OR forecast_result = 'unverified' OR crossing_usage IS NOT NULL),
  CHECK ((supersedes_id IS NULL) = (correction_reason IS NULL))
) STRICT;
