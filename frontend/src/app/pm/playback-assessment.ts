import type { Anomaly, Forecast } from './forecast-service';
import type { Recording } from './playback-recording';

// Plot the affected sensor around the event, independent of the monitor's playhead.
export function detectionTrace(data: Recording, anomaly: Anomaly) {
  const detected = Date.parse(anomaly.detected_at);
  const series = data.series.find(item => anomaly.signal_ids.includes(item.id));
  if (!series || data.component !== anomaly.component_id || !Number.isFinite(detected)) return null;
  const samples = data.frames.filter(frame => Math.abs(frame.time - detected) <= 12 * 3600000
    && frame.points.has(series.id)).map(frame => ({ time: frame.time, value: frame.points.get(series.id)?.value }));
  const points = samples.filter((p): p is { time: number; value: number } =>
    p.value != null && Number.isFinite(p.value));
  const start = points[0]?.time;
  const end = points.at(-1)?.time;
  if (end == null || start == null || end <= start || detected < start || detected > end) return null;
  const low = Math.min(...points.map(p => p.value));
  const high = Math.max(...points.map(p => p.value));
  const x = (t: number) => (t - start) / (end - start) * 320;
  const y = (v: number) => high === low ? 28 : 5 + (high - v) / (high - low) * 44;
  let line = '';
  let fill = '';
  const maxGap = series.reduced ? Infinity : series.interval_min * 60000 * 1.5;
  let previous: number | undefined;
  // Missing sensor intervals must break both the line and the shaded area.
  for (const { time, value } of samples) {
    if (value == null || !Number.isFinite(value)) {
      if (previous != null) fill += 'V56Z';
      previous = undefined;
      continue;
    }
    const connected = previous != null && time - previous <= maxGap;
    const point = x(time) + ' ' + y(value);
    line += (connected ? 'L' : 'M') + point;
    if (!connected) {
      if (previous != null) fill += 'V56Z';
      fill += 'M' + x(time) + ' 56';
    }
    fill += 'L' + point;
    previous = time;
  }
  if (previous != null) fill += 'V56Z';
  const value = points.find(point => point.time === detected)?.value;
  return { line, fill, start, end, x: x(detected), y: value == null ? null : y(value),
    value, name: series.name, unit: series.unit };
}

export function lifeReading(row: Forecast, historical = false) {
  const expected = row.remaining_expected;
  if (row.observed_limit || row.status !== 'available' || expected == null || !Number.isFinite(expected) || expected < 0)
    return null;
  // Usage is measured as of now. Historical estimates retain their original values.
  const usage = historical ? null : row.consumed_usage;
  const atIssue = usage == null || !Number.isFinite(usage) || usage < 0;
  const remaining = (value: number) => Math.max(0, value - (atIssue ? 0 : usage));
  const hours = remaining(expected);
  const early = row.remaining_early;
  const late = row.remaining_late;
  const range = early != null && late != null && early >= 0 && early <= expected && late >= expected
    && Number.isFinite(late) && remaining(late) > remaining(early)
    ? { early: remaining(early), late: remaining(late),
        position: 100 * (hours - remaining(early)) / (remaining(late) - remaining(early)) }
    : null;
  return { hours, expected, atIssue, percent: atIssue || expected === 0 ? null : 100 * hours / expected, range };
}
