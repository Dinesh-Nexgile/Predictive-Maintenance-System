import type { Types } from '../core/session';
import type { Anomaly, Forecast } from './forecast-service';

export type Series = Types['SignalSeries'];
type Sample = Types['HistoryPoint'];
export type Moment = { time: number; points: Map<string, Sample> };
export type Mark = { index: number; time: number; label: string; detail: string; kind: string };
export interface Recording {
  component: string;
  clock: number;
  currentMode?: number | null;
  frames: Moment[];
  series: Series[];
  marks: Mark[];
  versions: Forecast[];
  anomalies: Anomaly[];
}

// Match observations by time, never by array position. Keep holes in the middle
// of a recording, but exclude unreported intervals at either end.
export function recording(
  history: Types['HistoryView'], versions: Forecast[], anomalies: Anomaly[], clock: number,
  currentMode?: number | null,
): Recording {
  const byTime = new Map<number, Moment>();
  for (const signal of history.series) {
    for (const point of signal.points) {
      const time = Date.parse(point.observed_at);
      if (!Number.isFinite(time) || time > clock) continue;
      if (!byTime.has(time)) byTime.set(time, { time, points: new Map() });
      byTime.get(time)!.points.set(signal.id, point);
    }
  }
  const sorted = [...byTime.values()].sort((a, b) => a.time - b.time);
  const reported = (frame: Moment) => [...frame.points.values()].some(p => p.value != null);
  const first = sorted.findIndex(reported);
  const frames = first === -1 ? [] : sorted.slice(first, sorted.findLastIndex(reported) + 1);
  const marks: Mark[] = [];
  function mark(at: string, label: string, detail: string, kind: string) {
    const timestamp = Date.parse(at);
    if (!frames.length || !Number.isFinite(timestamp) || timestamp < frames[0].time || timestamp > clock) return;
    const match = frames.findIndex(frame => frame.time >= timestamp);
    const index = match < 0 ? frames.length - 1 : match;
    if (!marks.some(m => m.index === index && m.kind === kind))
      marks.push({ index, time: timestamp, label, detail, kind });
  }
  for (const event of history.events) {
    const label = event.kind === 'repair' ? 'Repair' : event.kind === 'alert' ? 'Alert raised'
      : event.kind === 'inspection' ? 'Inspection' : event.label;
    mark(event.at, label, event.label, event.kind);
  }
  for (const row of anomalies) {
    mark(row.detected_at, 'Anomaly detected', row.issue_group.replaceAll('_', ' '), 'alert');
    for (const event of row.history) {
      if (event.change === 'resolved') mark(event.occurred_at, 'Resolved', 'Anomaly resolved', 'resolved');
    }
  }
  // The API returns revisions newest first, including revisions with identical issue times.
  const lastEstimate = versions.find(row => row.status === 'available' && row.remaining_expected != null
    && !row.observed_limit && Date.parse(row.revised_at) <= clock && Date.parse(row.issued_at) <= clock);
  if (lastEstimate) mark(lastEstimate.revised_at, 'Last estimate', 'Most recent life estimate', 'estimate');
  marks.sort((a, b) => a.time - b.time);
  return { component: history.component_id, clock, currentMode, frames, series: history.series, marks, versions, anomalies };
}

export function outside(point: Sample | undefined) {
  return point?.value != null && ((point.expected_low != null && point.value < point.expected_low)
    || (point.expected_high != null && point.value > point.expected_high));
}

function anomalyAt(anomaly: Anomaly, time: number) {
  if (Date.parse(anomaly.detected_at) > time) return null;
  const changes = anomaly.history.filter(event => Date.parse(event.occurred_at) <= time);
  const last = changes.sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at))[0];
  if (last && ['inactive', 'resolved'].includes(last.change)) return null;
  return last ?? anomaly;
}

export function inspect(data: Recording, index: number) {
  const frame = data.frames[index];
  const latest = index === data.frames.length - 1;
  const time = latest ? data.clock : frame.time;
  const readings = data.series.map(series => {
    const sample = frame.points.get(series.id);
    return { series, sample, outside: outside(sample) };
  });
  const active = data.anomalies.map(item => anomalyAt(item, time)).filter(item => item !== null);
  const issue = active.find(item => item.severity === 'critical') ?? active[0];
  const repair = data.marks.findLast(mark => mark.kind === 'repair' && mark.index <= index);
  const resolved = data.marks.findLast(mark => mark.kind === 'resolved' && mark.index <= index);
  // A saved point shows the method in use then. Never carry its estimate into a different live mode.
  const version = data.versions.find(row => Date.parse(row.revised_at) <= time && Date.parse(row.issued_at) <= time
    && (!latest || data.currentMode == null || row.demo_mode_version === data.currentMode));
  // An estimate made before replacement cannot be carried into the new service period.
  const life = version && (!repair || Date.parse(version.issued_at) >= repair.time)
    ? version : undefined;
  const limit = !!life?.observed_limit;
  const valid = life?.status === 'available' && !limit;
  // consumed_usage belongs to the current clock. Historical values are always shown as issued.
  const used = latest ? life?.consumed_usage : null;
  const hours = (n?: number | null) => !valid || n == null ? null : Math.max(0, n - (used ?? 0));
  const date = valid && life ? [life.act_by_date, life.formula_act_by_date,
    ...(latest ? [life.first_overdue_act_by_date] : [])].filter((d): d is string => !!d).sort()[0] : null;
  const change = readings.find(row => row.outside);
  const missing = readings.every(row => row.sample?.value == null);
  const affected = readings.find(r => issue?.signal_ids.includes(r.series.id));
  const afterRepair = !!repair && (!resolved || resolved.time < repair.time);
  const service = latest && !!(life?.overdue || life?.first_overdue_act_by_date || life?.timing_review);
  const status = limit ? 'Operating limit reached' : service && issue?.severity !== 'critical' ? 'Maintenance required'
    : issue && afterRepair ? 'Repaired · Alert open'
    : issue ? (affected ? affected.series.name + ' alert open' : 'Anomaly detected') : missing ? 'No readings'
    : change ? 'Outside expected range' : resolved && (!repair || resolved.index >= repair.index)
      ? 'Anomaly resolved' : repair ? 'After repair' : 'No active anomaly';
  const tone = limit || issue?.severity === 'critical' ? 'critical' : service ? 'service' : issue || change ? 'warning'
    : missing ? 'neutral' : 'normal';
  const signal = affected ?? change
    ?? readings.find(r => r.series.id === life?.signal_id)
    ?? readings.find(r => r.series.code === 'V') ?? readings[0];
  return {
    frame, readings, latest, signal, status, tone, limit, life, date, repair, issue,
    atIssue: used == null, early: hours(life?.remaining_early), expected: hours(life?.remaining_expected),
    late: hours(life?.remaining_late),
  };
}
