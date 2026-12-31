import { describe, expect, it } from 'vitest';
import type { Types } from '../core/session';
import type { Forecast, Anomaly } from './forecast-service';
import { inspect, outside, recording } from './playback-recording';
import { detectionTrace, lifeReading } from './playback-assessment';

const time = (hour: number) => Date.UTC(2026, 5, 2, 0, hour * 60);
const iso = (hour: number) => new Date(time(hour)).toISOString();
const point = (hour: number, value: number | null): Types['HistoryPoint'] => ({
  observed_at: iso(hour), received_at: iso(hour), context: {}, expected_low: 1, expected_high: 2,
  value, reason: null, freshness: 'current',
});

function sample(hours: (number | null)[]): Types['HistoryView'] {
  return {
    component_id: 'bearing', data_origin: 'synthetic', events: [],
    series: [{ code: 'V', id: 'v', name: 'vibration', unit: 'mm/s', interval_min: 60, reduced: false,
      points: hours.map((value, i) => point(i, value)) }],
  };
}

function forecast(hour: number, left: number, revision = hour) {
  return {
    issued_at: iso(hour), revised_at: iso(revision), remaining_expected: left,
    remaining_early: left - 5, remaining_late: left + 5, consumed_usage: 3,
    act_by_date: '2026-06-18', formula_act_by_date: '2026-06-15', first_overdue_act_by_date: '2026-06-01',
    status: 'available', signal_id: 'v',
  } as Forecast;
}

describe('Playback recording', () => {
  it('isolates the affected signal and keeps gaps in the detection trace', () => {
    const data = recording(sample([2, 4, null, 5, 3]), [], [], time(4));
    const event = { detected_at: iso(1), component_id: 'bearing', signal_ids: ['v'] } as Anomaly;
    const plot = detectionTrace(data, event);
    expect(plot).toMatchObject({ x: 80, value: 4, unit: 'mm/s' });
    expect(plot?.line.match(/M/g)).toHaveLength(2);
    expect(plot?.fill.match(/Z/g)).toHaveLength(2);
    expect(detectionTrace(data, { ...event, detected_at: iso(2) })?.value).toBeUndefined();
    expect(detectionTrace(data, { ...event, component_id: 'motor' })).toBeNull();
    expect(detectionTrace(data, { ...event, signal_ids: ['t'] })).toBeNull();
    expect(detectionTrace(data, { ...event, detected_at: iso(5) })).toBeNull();
  });

  it('shows hours against the issued estimate only when usage is known', () => {
    const row = forecast(1, 12);
    expect(lifeReading(row)).toMatchObject({
      hours: 9, percent: 75, range: { early: 4, late: 14, position: 50 },
    });
    expect(lifeReading(row, true)).toMatchObject({
      atIssue: true, hours: 12, percent: null, range: { early: 7, late: 17 },
    });
    expect(lifeReading({ ...row, consumed_usage: null })?.percent).toBeNull();
    expect(lifeReading({ ...row, consumed_usage: 30 })).toMatchObject({ hours: 0, percent: 0, range: null });
    expect(lifeReading({ ...row, remaining_expected: 0 })?.percent).toBeNull();
    expect(lifeReading({ ...row, status: 'unavailable' })).toBeNull();
    expect(lifeReading({ ...row, observed_limit: true })).toBeNull();
  });

  it('keeps historical assessments available without displaying an older mode as live', () => {
    const data = recording(sample([1, 1, 1]), [{ ...forecast(1, 12), demo_mode_version: 3 }], [], time(2), 4);
    expect(inspect(data, 1).expected).toBe(12);
    expect(inspect(data, 2).expected).toBeNull();
  });

  it('aligns by time, keeps internal gaps, and ignores missing edges and future samples', () => {
    const history = sample([null, 1, null, 3, null, 1]);
    history.series.push({ ...history.series[0], id: 't', code: 'T', points: [point(3, 42), point(1, 40)] });
    const data = recording(history, [], [], time(4));
    expect(data.frames.map(frame => frame.time)).toEqual([time(1), time(2), time(3)]);
    expect(inspect(data, 0).readings[1].sample?.value).toBe(40);
    expect(inspect(data, 1).status).toBe('No readings');
    expect(inspect(data, 2).readings[0].outside).toBe(true);
    expect(outside(point(1, 2))).toBe(false);
    expect(recording(sample([null]), [], [], time(4)).frames).toEqual([]);
  });

  it('uses only revisions known at the playhead and subtracts current usage only at the end', () => {
    const data = recording(sample([1, 1, 1, 1]), [forecast(1, 12, 2), forecast(1, 15)], [], time(3));
    expect(inspect(data, 0).expected).toBeNull();
    expect(inspect(data, 1).expected).toBe(15);
    expect(inspect(data, 2)).toMatchObject({ expected: 12, atIssue: true, date: '2026-06-15' });
    expect(inspect(data, 3)).toMatchObject({ early: 4, expected: 9, late: 14, atIssue: false, date: '2026-06-01' });
    expect(inspect(data, 2).tone).toBe('normal');
    expect(inspect(data, 3).tone).toBe('service');
    expect(data.marks.map(mark => mark.index)).toEqual([2]);
  });

  it('keeps an alert open through repair and drops the previous life estimate', () => {
    const history = sample([1, 3, 1, 1]);
    history.events.push({ at: iso(1.5), kind: 'repair', label: 'Replace bearing' });
    const anomaly = {
      detected_at: iso(1), issue_group: 'drift', status: 'resolved', signal_ids: ['v'],
      history: [{ occurred_at: iso(1), change: 'opened', severity: 'watch', signal_ids: ['v'] },
        { occurred_at: iso(3), change: 'resolved', signal_ids: ['v'] }],
    } as Anomaly;
    const data = recording(history, [forecast(1, 24)], [anomaly], time(3));
    expect(inspect(data, 0).tone).toBe('normal');
    expect(inspect(data, 1)).toMatchObject({ tone: 'warning', expected: 24 });
    expect(inspect(data, 2)).toMatchObject({ tone: 'warning', expected: null });
    expect(inspect(data, 3)).toMatchObject({ tone: 'normal', status: 'Anomaly resolved', date: null });
    expect(data.marks.find(m => m.kind === 'repair')).toMatchObject({ index: 2, time: time(1.5) });
  });

  it('accepts a new estimate after repair and does not project beyond an observed limit', () => {
    const history = sample([1, 2, 3]);
    history.events.push({ at: iso(.5), kind: 'repair', label: 'Replace bearing' });
    const data = recording(history, [{ ...forecast(2, 0), observed_limit: true }, forecast(.75, 36)], [], time(2));
    expect(inspect(data, 1).expected).toBe(36);
    expect(inspect(data, 2)).toMatchObject({ tone: 'critical', limit: true, expected: null, date: null });
  });
});
