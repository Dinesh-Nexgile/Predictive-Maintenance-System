CREATE TABLE core_user (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL COLLATE NOCASE UNIQUE,
  display_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  must_change_password INTEGER NOT NULL DEFAULT 1 CHECK (must_change_password IN (0,1)),
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
  failed_login_count INTEGER NOT NULL DEFAULT 0,
  locked_until_at INTEGER,
  created_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE core_session (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES core_user(id),
  csrf_hash TEXT NOT NULL,
  client_address TEXT,
  created_at INTEGER NOT NULL,
  last_seen_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked_at INTEGER
) STRICT;
CREATE INDEX ix_session_user ON core_session(user_id) WHERE revoked_at IS NULL;

CREATE TABLE core_role (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  scope_kind TEXT NOT NULL CHECK (scope_kind IN ('global','asset_group'))
) STRICT;
CREATE TABLE core_permission (code TEXT PRIMARY KEY, description TEXT NOT NULL) STRICT;
CREATE TABLE core_role_permission (
  role_code TEXT NOT NULL REFERENCES core_role(code),
  permission_code TEXT NOT NULL REFERENCES core_permission(code),
  PRIMARY KEY (role_code, permission_code)
) STRICT;

CREATE TABLE core_role_assignment (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES core_user(id),
  role_code TEXT NOT NULL REFERENCES core_role(code),
  asset_group_id TEXT REFERENCES pm_asset_group(id),
  granted_by TEXT REFERENCES core_user(id),
  granted_at INTEGER NOT NULL,
  revoked_by TEXT REFERENCES core_user(id),
  revoked_at INTEGER,
  revoke_reason TEXT,
  CHECK ((revoked_at IS NULL) = (revoke_reason IS NULL))
) STRICT;
CREATE UNIQUE INDEX ux_role_assignment ON core_role_assignment
  (user_id, role_code, ifnull(asset_group_id,'')) WHERE revoked_at IS NULL;

CREATE TABLE core_audit_event (           -- decision history
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  occurred_at INTEGER NOT NULL,            -- real time
  synthetic_at INTEGER,
  actor_user_id TEXT REFERENCES core_user(id),   -- NULL means the system
  action TEXT NOT NULL,
  object_type TEXT NOT NULL,
  object_id TEXT NOT NULL,
  asset_group_id TEXT REFERENCES pm_asset_group(id),
  reason TEXT,
  previous_json TEXT CHECK (previous_json IS NULL OR json_valid(previous_json)),
  new_json TEXT CHECK (new_json IS NULL OR json_valid(new_json)),
  correlation_id TEXT NOT NULL,
  client_address TEXT
) STRICT;
CREATE INDEX ix_audit_object ON core_audit_event(object_type, object_id, seq);
CREATE INDEX ix_audit_group ON core_audit_event(asset_group_id, seq);

CREATE TABLE core_change_event (          -- tells open pages what changed; pruned after 24 hours
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  occurred_at INTEGER NOT NULL,
  topic TEXT NOT NULL,
  object_id TEXT NOT NULL,
  asset_group_id TEXT REFERENCES pm_asset_group(id)
) STRICT;
CREATE INDEX ix_change_group ON core_change_event(asset_group_id, seq);

CREATE TABLE core_task (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  dedupe_key TEXT,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  not_before_at INTEGER NOT NULL,
  lease_until_at INTEGER,
  error TEXT,
  created_at INTEGER NOT NULL,
  finished_at INTEGER
) STRICT;
CREATE INDEX ix_task_queue ON core_task(status, not_before_at);
CREATE UNIQUE INDEX ux_task_dedupe ON core_task(dedupe_key)
  WHERE dedupe_key IS NOT NULL AND status = 'queued';

CREATE TABLE core_idempotency (
  user_id TEXT NOT NULL REFERENCES core_user(id),
  key TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  response_status INTEGER NOT NULL,
  response_json TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (user_id, key)
) STRICT;

CREATE TABLE core_import_batch (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('pm_readings','pm_site')),
  file_name TEXT,
  sha256 TEXT NOT NULL,
  accepted_count INTEGER NOT NULL,
  rejected_count INTEGER NOT NULL,
  problems_json TEXT NOT NULL CHECK (json_valid(problems_json)),
  imported_by TEXT NOT NULL REFERENCES core_user(id),
  imported_at INTEGER NOT NULL,
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic')
) STRICT;

CREATE TABLE core_feed (                  -- one row: state of the synthetic data feed
  id INTEGER PRIMARY KEY CHECK (id = 1),
  scenario_code TEXT NOT NULL,
  scenario_seed INTEGER NOT NULL,
  run_no INTEGER NOT NULL DEFAULT 1,       -- one more after each reset
  state TEXT NOT NULL DEFAULT 'paused' CHECK (state IN ('paused','running')),
  speed INTEGER NOT NULL DEFAULT 1 CHECK (speed IN (1,2,4)),
  batch_no INTEGER NOT NULL DEFAULT 0,
  batch_from_at INTEGER NOT NULL,          -- synthetic time covered by the batch
  batch_to_at INTEGER NOT NULL,            -- this is the synthetic clock
  batch_confirmed INTEGER NOT NULL DEFAULT 1 CHECK (batch_confirmed IN (0,1)),
  items_sent INTEGER NOT NULL DEFAULT 0,
  pause_points_on INTEGER NOT NULL DEFAULT 1 CHECK (pause_points_on IN (0,1)),
  last_contact_real_at INTEGER,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (batch_to_at >= batch_from_at)
) STRICT;

CREATE TABLE core_setting (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL CHECK (json_valid(value_json)),
  updated_by TEXT REFERENCES core_user(id),
  updated_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
