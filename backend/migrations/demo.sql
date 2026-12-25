CREATE TABLE demo_profile (
 id TEXT PRIMARY KEY, type_id TEXT NOT NULL REFERENCES pm_component_type(id),
 revision INTEGER NOT NULL CHECK(revision>0),
 domain TEXT NOT NULL CHECK(domain IN ('land','factory','air','marine')),
 config_json TEXT NOT NULL CHECK(json_valid(config_json)),
 digest TEXT NOT NULL CHECK(length(digest)=64), UNIQUE(type_id,revision)
) STRICT;
CREATE TABLE demo_run (
 id TEXT PRIMARY KEY, seed INTEGER NOT NULL, fixture TEXT NOT NULL,
 manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
 script_digest TEXT NOT NULL CHECK(length(script_digest)=64),
 state TEXT NOT NULL CHECK(state IN ('ready','running','paused','stopped','done')),
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 mode TEXT CHECK(mode IN ('quick','standard','technical')),
 checkpoint_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(checkpoint_json)),
 started_at INTEGER NOT NULL, singleton INTEGER NOT NULL DEFAULT 1 UNIQUE CHECK(singleton=1),
 data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK(data_origin='synthetic')
) STRICT;
CREATE TABLE demo_scenario (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES demo_run(id),
 component_id TEXT NOT NULL REFERENCES pm_component(id),
 profile_id TEXT NOT NULL REFERENCES demo_profile(id),
 code TEXT NOT NULL CHECK(code IN ('S01','S02','S03','S04','S05','S06','S07','S08','S09','S10','S11','S12','S13','S14')),
 days INTEGER NOT NULL CHECK(days IN (7,14,30,60,90)),
 severity REAL NOT NULL CHECK(severity BETWEEN 0.25 AND 2),
 channels_json TEXT NOT NULL CHECK(json_valid(channels_json)), start_at INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('ready','running','paused','stopped','done')),
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0)
) STRICT;
CREATE INDEX ix_demo_component ON demo_scenario(component_id,state,start_at);
CREATE TABLE demo_batch (
 run_id TEXT NOT NULL REFERENCES demo_run(id), seq INTEGER NOT NULL CHECK(seq>0),
 import_id TEXT UNIQUE REFERENCES core_import_batch(id),
 token TEXT NOT NULL UNIQUE, digest TEXT CHECK(length(digest)=64),
 start_at INTEGER NOT NULL, end_at INTEGER NOT NULL CHECK(end_at>start_at),
 expected INTEGER NOT NULL CHECK(expected>0), received INTEGER CHECK(received>=0),
 missing INTEGER CHECK(missing>=0), payload_json TEXT CHECK(json_valid(payload_json)),
 state TEXT NOT NULL CHECK(state IN ('reserved','staged','committed')),
 PRIMARY KEY(run_id,seq),
 CHECK(state='reserved' OR (received IS NOT NULL AND missing IS NOT NULL
 AND received+missing=expected AND digest IS NOT NULL AND import_id IS NOT NULL)),
 CHECK(state<>'staged' OR payload_json IS NOT NULL)
) STRICT;
CREATE UNIQUE INDEX ux_open_batch ON demo_batch(run_id) WHERE state<>'committed';
CREATE TABLE demo_event (
 run_id TEXT NOT NULL REFERENCES demo_run(id), seq INTEGER NOT NULL CHECK(seq>0),
 event_key TEXT NOT NULL, kind TEXT NOT NULL, actor_id TEXT NOT NULL REFERENCES core_user(id),
 presenter_id TEXT REFERENCES core_user(id), synthetic_at INTEGER NOT NULL, real_at INTEGER NOT NULL,
 details_json TEXT NOT NULL CHECK(json_valid(details_json)),
 PRIMARY KEY(run_id,seq), UNIQUE(run_id,event_key)
) STRICT;
CREATE TABLE demo_report (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES demo_run(id),
 requester_id TEXT NOT NULL REFERENCES core_user(id),
 kind TEXT NOT NULL CHECK(kind IN ('health','sensors','anomalies','rul','recommendations','schedule','completion','readiness','downtime','savings','model','history','summary')),
 format TEXT NOT NULL CHECK(format IN ('pdf','csv')), as_of INTEGER NOT NULL,
 scope_json TEXT NOT NULL CHECK(json_valid(scope_json)),
 snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
 renderer TEXT NOT NULL, created_at INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','ready','failed')),
 file_bytes BLOB, digest TEXT, error_code TEXT,
 data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK(data_origin='synthetic'),
 CHECK(state<>'ready' OR (file_bytes IS NOT NULL AND length(file_bytes)>0 AND digest IS NOT NULL AND length(digest)=64)),
 CHECK(state<>'failed' OR error_code IS NOT NULL)
) STRICT;
CREATE INDEX ix_demo_exports ON demo_report(requester_id,created_at);
ALTER TABLE pm_model_result RENAME COLUMN problem_class TO legacy_class;
ALTER TABLE pm_model_result ADD COLUMN problem_class TEXT CHECK(length(trim(problem_class))>0);
ALTER TABLE pm_model_result ADD COLUMN failure_mode_id TEXT REFERENCES pm_failure_mode(id);
ALTER TABLE pm_model_version ADD COLUMN profile_id TEXT REFERENCES demo_profile(id);
ALTER TABLE core_task ADD COLUMN run_id TEXT REFERENCES demo_run(id);
CREATE TRIGGER demo_result_class BEFORE INSERT ON pm_model_result
WHEN NEW.legacy_class IS NOT NULL OR
 (NEW.method='model' AND NEW.problem_class IS NULL) OR
 (NEW.problem_class IS NOT NULL AND NEW.problem_class<>'normal' AND NOT EXISTS
 (SELECT 1 FROM pm_failure_mode f JOIN pm_component c ON c.component_type_id=f.component_type_id
 WHERE c.id=NEW.component_id AND f.id=NEW.failure_mode_id AND f.issue_group=NEW.problem_class))
BEGIN SELECT RAISE(ABORT,'CLASS_PROFILE_MISMATCH'); END;
CREATE TRIGGER pm_forecast_bounds BEFORE INSERT ON pm_forecast
WHEN (NEW.status='available' OR NEW.remaining_early IS NOT NULL OR NEW.remaining_expected IS NOT NULL OR NEW.remaining_late IS NOT NULL)
 AND (NEW.remaining_early IS NULL OR NEW.remaining_expected IS NULL OR NEW.remaining_late IS NULL
 OR NEW.remaining_early<0 OR NEW.remaining_expected<NEW.remaining_early OR NEW.remaining_late<NEW.remaining_expected
 OR NEW.remaining_late>1.7976931348623157e308)
BEGIN SELECT RAISE(ABORT,'INVALID_RUL'); END;
CREATE TRIGGER pm_model_result_bounds BEFORE INSERT ON pm_model_result
WHEN (NEW.remaining_early IS NOT NULL OR NEW.remaining_expected IS NOT NULL OR NEW.remaining_late IS NOT NULL)
 AND (NEW.remaining_early IS NULL OR NEW.remaining_expected IS NULL OR NEW.remaining_late IS NULL
 OR NEW.remaining_early<0 OR NEW.remaining_expected<NEW.remaining_early OR NEW.remaining_late<NEW.remaining_expected
 OR NEW.remaining_late>1.7976931348623157e308)
BEGIN SELECT RAISE(ABORT,'INVALID_RUL'); END;
CREATE TRIGGER demo_event_no_update BEFORE UPDATE ON demo_event
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_event_no_delete BEFORE DELETE ON demo_event
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_profile_no_update BEFORE UPDATE ON demo_profile
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_profile_no_delete BEFORE DELETE ON demo_profile
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_batch_no_update BEFORE UPDATE ON demo_batch WHEN OLD.state='committed'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_batch_no_delete BEFORE DELETE ON demo_batch WHEN OLD.state='committed'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_report_no_update BEFORE UPDATE ON demo_report WHEN OLD.state='ready'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_report_no_delete BEFORE DELETE ON demo_report WHEN OLD.state='ready'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
PRAGMA user_version=3;
