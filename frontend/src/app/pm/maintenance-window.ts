import type { Schedule } from './schedule-service';
import type { Forecast } from './forecast-service';

const day = 86400000;
const localOffset = 330 * 60000;
export type Interval = { start_at: string; end_at: string };
export type WindowSources = { calendar: Schedule; slots: Interval[] | null };
export type ServicePeriod = { title: string; start: number; end: number; detail: string };
export type Recommendation = { period?: ServicePeriod; message?: string };

export function actBy(row: Forecast) {
  return (
    [row.first_overdue_act_by_date, row.act_by_date, row.formula_act_by_date]
      .filter((d): d is string => !!d)
      .sort()[0] ?? null
  );
}

export function maintenanceWindow(
  row: Forecast,
  sources: WindowSources | undefined,
  clock: string | null,
  archived: boolean,
): Recommendation {
  if (row.observed_limit || row.status !== 'available') return {};
  const cutoff = actBy(row);
  const asOf = Date.parse((archived ? row.revised_at : clock) ?? '');
  const finish = Date.parse(row.conservative_finish_at ?? '');
  const lastStart = Date.parse(cutoff ?? '') + day - localOffset;
  if (row.unconfirmed || !cutoff || !Number.isFinite(finish) || !Number.isFinite(asOf))
    return { message: 'Start and finish deadlines must be confirmed before recommending a window.' };
  if (asOf >= finish || asOf >= lastStart)
    return { message: 'The service deadline has passed. Review the schedule now.' };
  if (!sources) return {};
  const { calendar, slots } = sources;
  const jobs = calendar.jobs.filter(
    (job) =>
      job.component_id === row.component_id && (!job.completed_at || Date.parse(job.completed_at) > asOf),
  );
  const matching = calendar.bookings
    .filter(
      (b) =>
        jobs.some((j) => j.id === b.job_id && j.asset_id === b.asset_id) &&
        Date.parse(b.confirmed_at) <= asOf &&
        Date.parse(b.end_at) > asOf,
    )
    .sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at));
  const fits = (start: number, end: number) => start < lastStart && end <= finish && end > start;
  const booked = matching[0];
  if (booked) {
    const start = Date.parse(booked.start_at),
      end = Date.parse(booked.end_at);
    const review = booked.review_required || !fits(start, end) || !!booked.exception_reason;
    return {
      period: {
        title: review ? 'Booking needs review' : 'Confirmed service window',
        start,
        end,
        detail: review
          ? 'Check the booking and its timing constraints in Schedule.'
          : 'Reserved for this component.',
      },
    };
  }

  // Only expose a recommendation as checked when the scheduler actually
  // evaluated the current forecast and selected a passing candidate.
  const evaluations = calendar.evaluations
    .filter(
      (e) =>
        jobs.some((j) => j.id === e.job_id && j.asset_id === e.asset_id) &&
        Date.parse(e.evaluated_at) <= asOf &&
        Date.parse(e.evaluated_at) >= Date.parse(row.revised_at),
    )
    .sort((a, b) => Date.parse(b.evaluated_at) - Date.parse(a.evaluated_at));
  const checked = new Set<string>();
  for (const evaluation of evaluations) {
    if (checked.has(evaluation.job_id)) continue;
    checked.add(evaluation.job_id);
    const candidate = evaluation.candidates.find((c) => c.id === evaluation.selected_id);
    if (evaluation.result !== 'recommended' || candidate?.status !== 'pass') continue;
    const start = Date.parse(candidate.start_at),
      end = Date.parse(candidate.end_at);
    if (start >= asOf && fits(start, end))
      return {
        period: {
          title: 'Recommended service window',
          start,
          end,
          detail: 'Passed the schedule checks. Confirm before work begins.',
        },
      };
  }
  if (evaluations.length)
    return { message: 'No current window passed scheduling checks. Review the job in Schedule.' };
  if (archived) return { message: 'No confirmed service window was recorded for this assessment.' };
  if (row.lead_time_days == null || slots == null)
    return { message: 'Review preparation and available windows in Schedule.' };
  const ready = asOf + row.lead_time_days * day;
  const duration = Math.max(0, ...jobs.map((job) => job.duration_min)) * 60000;
  const proposed = slots
    .map((slot) => ({ start: Date.parse(slot.start_at), end: Date.parse(slot.end_at) }))
    .filter((slot) => slot.start >= ready && slot.end > slot.start)
    .sort((a, b) => a.start - b.start)
    .find(
      (slot) =>
        fits(slot.start, duration ? slot.start + duration : slot.end) &&
        (!duration || slot.end - slot.start >= duration),
    );
  if (!proposed)
    return {
      message: 'No posted window fits the preparation time and deadlines. Review scheduling options.',
    };
  return {
    period: {
      title: 'Suggested service window',
      start: proposed.start,
      end: duration ? proposed.start + duration : proposed.end,
      detail: 'Earliest matching asset window. Check crew, parts, conflicts and job duration before booking.',
    },
  };
}
