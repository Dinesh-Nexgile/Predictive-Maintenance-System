import { inject, Injectable } from '@angular/core';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';
import { Job, PmJobService } from './job-service';
import { collect, ReadOptions } from './work';

export type Candidate = Types['Candidate'];
export type Evaluation = Types['ScheduleView'];
export type Booking = Types['BookingView'];
export type Schedule = { jobs: Job[]; bookings: Booking[]; evaluations: Evaluation[] };
export const planPermission = 'pm.planning.manage';
export const planningTopics = ['windows', 'downtime', 'commitments', 'minimums', 'usage_plan'];
export const resourceTopics = ['parts', 'skills', 'stock', 'crew', 'deliveries', 'allocation'];

@Injectable({ providedIn: 'root' })
export class PmScheduleService {
  private readonly api = inject(ApiClient);
  private readonly jobs = inject(PmJobService);
  bookings(opts: ReadOptions) {
    return collect((query) => this.api.get('/api/v1/pm/bookings', { ...opts, query }));
  }
  async calendar(opts: ReadOptions): Promise<Schedule> {
    const [jobs, bookings, evaluations] = await Promise.all([
      collect((query) => this.jobs.list(query, opts)),
      this.bookings(opts),
      collect((query) => this.api.get('/api/v1/pm/schedule-evaluations', { ...opts, query })),
    ]);
    return { jobs, bookings, evaluations };
  }
  evaluate(id: string, key: string) {
    return this.api.post('/api/v1/pm/jobs/{jid}/schedule-evaluations', {}, { id, key });
  }
  options(id: string, opts: ReadOptions) {
    return collect((query) =>
      this.api.get('/api/v1/pm/assets/{aid}/shared-stop-options', { ...opts, id, query }),
    );
  }
  shared(body: Types['Shared'], key: string) {
    return this.api.post('/api/v1/pm/shared-stops', body, { key });
  }
  book({ id, version }: Job, body: Types['Confirm'], key: string) {
    return this.api.post('/api/v1/pm/jobs/{jid}/booking', body, { id, version, key });
  }
  move({ id, version }: Booking, body: Types['Move'], key: string) {
    return this.api.post('/api/v1/pm/bookings/{bid}/reschedule', body, { id, version, key });
  }
  reserve({ id, version }: Job, start_at: string, key: string) {
    return this.api.post('/api/v1/pm/jobs/{jid}/allocations', { start_at }, { id, version, key });
  }
}
