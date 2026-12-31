import { describe, expect, it } from 'vitest';
import { crossingPaths, historyOptions, historyPrediction } from './history';
import { actBy, predictionScale } from './prediction-scale';
import type { Types } from '../core/session';
import { sensorChanges } from './model-explanation';
import type { Decision } from './model-service';
import { planBars, planImpact } from './whatif';
import { maintenanceWindow, type WindowSources } from './maintenance-window';
import { partCondition } from './equipment-parts';
import { measuredLife } from './reviews';
import { fleetOutlook } from './planner-dashboard';

const clock = '2026-06-06T03:30:00.000Z';
const row = {
  issued_at: clock,
  revised_at: clock,
  component_id: 'motor',
  signal_id: 't',
  unit: '°C',
  threshold: 90,
  early_date: '2026-06-10',
  expected_date: '2026-06-14',
  late_date: '2026-06-22',
  status: 'available',
  act_by_date: '2026-06-09',
  formula_act_by_date: '2026-06-08',
  method: 'model',
  consumed_usage: 1,
  remaining_early: 30,
  remaining_expected: 60,
  remaining_late: 90,
} as Types['ForecastView'];
const history = {
  component_id: 'motor',
  events: [],
  series: [{ id: 't', interval_min: 60, unit: '°C', points: [{ observed_at: clock, value: 65 }] }],
} as unknown as Types['HistoryView'];

describe('Maintenance outlook', () => {
  it('uses the selected signal and distinguishes a missing measurement from a healthy one', () => {
    const sensor = { id: 'v', code: 'V', name: 'vibration', unit: 'mm/s', value: 2.5, low: 1, high: 2 };
    expect(partCondition({ name: 'shaft', signal: 'V' }, [sensor]).tone).toBe('warning');
    expect(partCondition({ name: 'housing', signal: 'T' }, [sensor]).tone).toBe('neutral');
    expect(partCondition({ name: 'shaft', signal: 'V' }, [{ ...sensor, value: 1.5 }]).tone).toBe('healthy');
    expect(partCondition({ name: 'shaft', signal: 'V' }, [{ ...sensor, alert: 'critical' }]).tone).toBe(
      'critical',
    );
    expect(partCondition({ name: 'shaft', signal: 'V' }, [{ ...sensor, stale: true }]).tone).toBe('neutral');
  });
  it('caps the early and late paths at the same limit for both directions', () => {
    const rising = crossingPaths(0, 10, 14, 4, 2, 8);
    expect(rising.central.at(-1)).toEqual([4, 14]);
    expect(rising.envelope.find((p) => p[0] === 2)).toEqual([2, 11, 3]);
    expect(rising.envelope.at(-1)).toEqual([8, 14, 0]);
    const falling = crossingPaths(0, 14, 10, 4, 2, 8);
    expect(falling.envelope.find((p) => p[0] === 2)).toEqual([2, 10, 3]);
    expect(falling.central.at(-1)).toEqual([4, 10]);
    expect(crossingPaths(0, 14, 10, 4, 0, 8).envelope).toEqual([]);
  });
  it('projects available operating hours without inventing dates or using later readings', () => {
    const estimate = {
      ...row,
      early_date: null,
      expected_date: null,
      late_date: null,
      direction: 'above',
      epoch: 2,
    };
    const points = [60, 67, 80].map((value, i) => ({
      value,
      context: { state: 'steady', epoch: 2 },
      observed_at: new Date(Date.parse(clock) - (2 - i) * 3600000).toISOString(),
      received_at: new Date(Date.parse(clock) + (i - 1) * 3600000).toISOString(),
    }));
    const series = { ...history.series[0], points } as unknown as Types['SignalSeries'];
    const graph = historyPrediction({ ...history, series: [series] }, estimate, clock);
    expect(graph).toMatchObject({ origin: 0, hoursOnly: true, early: 29, expected: 59, late: 89 });
    expect(graph?.paths?.central[0]).toEqual([0, 67]);
    expect(graph?.paths?.central.at(-1)).toEqual([59, 90]);
    expect(
      historyPrediction({ ...history, series: [series] }, { ...estimate, epoch: 3 }, clock)?.paths,
    ).toBeNull();
  });
  it('checks preparation, the tighter deadline and confirmed bookings before suggesting time', () => {
    const r = { ...row, lead_time_days: 1, conservative_finish_at: '2026-06-10T02:00:00Z' };
    const slot = (day: string) => ({ start_at: day + 'T04:00:00Z', end_at: day + 'T09:00:00Z' });
    const sources: WindowSources = {
      calendar: { jobs: [], bookings: [], evaluations: [] },
      slots: [slot('2026-06-06'), slot('2026-06-09'), slot('2026-06-08')],
    };
    expect(maintenanceWindow(r, sources, clock, false).period?.start).toBe(
      Date.parse(slot('2026-06-08').start_at),
    );
    expect(maintenanceWindow(r, sources, clock, true).period).toBeUndefined();
    expect(maintenanceWindow({ ...r, unconfirmed: true }, sources, clock, false).period).toBeUndefined();
    expect(
      maintenanceWindow({ ...r, conservative_finish_at: '2026-06-08T06:00:00Z' }, sources, clock, false)
        .period,
    ).toBeUndefined();
    expect(maintenanceWindow(r, sources, '2026-06-09T00:00:00Z', false).period).toBeUndefined();
    const calendar = {
      jobs: [{ id: 'a', asset_id: 'unit', component_id: 'motor', duration_min: 60 }],
      bookings: [{ job_id: 'a', asset_id: 'unit', confirmed_at: clock, ...slot('2026-06-07') }],
      evaluations: [],
    } as unknown as WindowSources['calendar'];
    expect(maintenanceWindow(r, { calendar, slots: [] }, clock, false).period?.title).toBe(
      'Confirmed service window',
    );
    calendar.bookings[0].review_required = true;
    expect(maintenanceWindow(r, { calendar, slots: [] }, clock, false).period?.title).toBe(
      'Booking needs review',
    );
  });
  it('compares availability by asset-days, handles increased costs, and avoids a zero baseline percentage', () => {
    const side = (cost_minor: number, a: number, b: number) => ({
      days: [
        { date: '1', available: a },
        { date: '2', available: b },
      ],
      downtime_min: 60,
      cost_minor,
      currency: 'INR',
      missing: [],
    });
    const result = {
      approved: side(10000, 2, 4),
      proposed: side(7500, 4, 4),
    } as unknown as Types['Comparison'];
    expect(planImpact(result, 5)).toMatchObject({ rates: [60, 80], points: 20, saving: 2500, percent: 25 });
    expect(planImpact(result, 0).rates).toBeNull();
    expect(planImpact(result, 3).rates).toBeNull();
    result.approved.cost_minor = 0;
    expect(planImpact(result, 5)).toMatchObject({ saving: -7500, percent: null });
    result.proposed.missing = ['parts'];
    expect(planImpact(result, 5).saving).toBeNull();
  });
  it('pairs availability, time and cost on independent scales and hides incomplete costs', () => {
    const side = {
      currency: 'INR',
      days: [{ available: 3 }, { available: 2 }],
      downtime_min: 60,
      cost_minor: 120,
      missing: [],
    };
    const comparison = {
      approved: side,
      proposed: { ...side, days: [{ available: 4 }], downtime_min: 180, cost_minor: 60 },
    } as unknown as Types['Comparison'];
    expect(planBars(comparison)).toEqual({
      available: [2, 4],
      readiness: [50, 100],
      duration: [100 / 3, 100],
      amount: [100, 50],
    });
    comparison.approved.missing.push('Parts');
    expect(planBars(comparison).amount).toBeNull();
  });
  it('only measures error against a verified crossing, including a crossing at issue', () => {
    const data = { forecast_result: 'within', early: 85, expected: 120, late: 155, usage: 106 };
    expect(measuredLife(data)).toMatchObject({ difference: 14 });
    expect(measuredLife({ ...data, forecast_result: 'unverified' })).toBeNull();
    expect(measuredLife({ ...data, usage: null })).toBeNull();
    expect(measuredLife({ ...data, forecast_result: 'before', usage: 0 })?.observed).toBe(0);
    expect(measuredLife({ ...data, forecast_result: 'after', usage: 180 })?.observed).toBe(100);
  });
  it('counts each asset once and retains the earliest missed deadline even after reassessment', () => {
    const assets = ['a', 'b', 'c', 'd', 'e'].map((id) => ({ id }));
    const alert = (asset_id: string, act_by_date: string | null) => ({
      asset_id,
      act_by_date,
      forecast_id: 'issue',
    });
    const alerts = [
      alert('a', '2026-06-09'),
      { ...alert('a', null), first_overdue_act_by_date: '2026-06-04' },
      alert('b', '2026-06-13'),
      alert('c', '2026-06-14'),
      alert('d', null),
      { ...alert('e', null), forecast_id: null },
      alert('other', '2026-06-01'),
    ] as unknown as Types['Alert'][];
    const outlook = fleetOutlook(assets, alerts, clock);
    expect(outlook.first?.date).toBe('2026-06-04');
    expect(outlook.segments.map((s) => s.value)).toEqual([1, 1, 1, 1, 1]);
    expect(fleetOutlook(assets, alerts).segments.map((s) => s.value)).toEqual([0, 0, 0, 4, 1]);
  });
  it('compares received readings under the same operating conditions at the selected assessment', () => {
    const decision = {
      component_id: 'motor',
      assessed_at: clock,
      inputs: { observed_at: Date.parse(clock) },
      impacts: [],
    } as unknown as Decision;
    const points = [10, 98, 15, 30].map((value, i) => ({
      observed_at: new Date(Date.parse(clock) - (3 - i) * 60000).toISOString(),
      received_at: i === 3 ? '2026-06-06T03:32:00Z' : clock,
      value,
      context: { state: i === 1 ? 'off' : 'on' },
    }));
    expect(
      sensorChanges(decision, {
        ...history,
        series: [{ ...history.series[0], points }],
      } as unknown as Types['HistoryView']),
    ).toMatchObject([{ delta: 5 }]);
  });
  it('separates calendar dates from operating hours and respects a tighter deadline', () => {
    expect(actBy(row)).toBe('2026-06-08');
    expect(predictionScale(row)).toMatchObject({ calendar: true, low: 25, mid: 50, cutoff: 12.5 });
    expect(predictionScale({ ...row, late_date: null })).toMatchObject({
      calendar: false,
      end: 90,
      cutoff: null,
    });
    expect(predictionScale({ ...row, observed_limit: true })).toBeNull();
  });
  it('requires matching evidence, avoids projecting an old range, and never treats a lifetime as a sensor value', () => {
    expect(historyPrediction(history, { ...row, signal_id: 'v' }, clock)).toBeUndefined();
    expect(historyPrediction(history, row, '2026-06-10T00:00:00Z')).toBeUndefined();
    const trend = historyPrediction(history, row, clock);
    expect(trend).toMatchObject({ future: true, range: true, fit: null });
    const graph = historyOptions(history, undefined, history.series, trend);
    expect(graph['xAxis']).toHaveLength(2);
    expect(graph['series']).toMatchObject([{ data: [[Date.parse(clock), 65]] }, { data: [] }]);
    const fit = historyPrediction(history, { ...row, method: 'formula' }, clock, {
      signal_id: 't',
      level: 64,
      slopes: [0.2, 0.4, 0.7],
    });
    expect(fit?.fit).toBe(64.4);
  });
});
