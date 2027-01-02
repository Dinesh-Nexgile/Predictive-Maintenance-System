import { Component, DestroyRef, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiClient } from '../core/api';
import type { Types } from '../core/session';
import { liveDeadline } from './live-time';

type Fleet = Types['LiveStatus'];
type Assignment = { key: string; name: string; task: string; status: string; priority: string; deadline: string };
const activeStages = new Set<Types['LiveCase']['stage']>(['assigned', 'working', 'verifying', 'follow_up', 'ready']);

function assignment(fleet: Fleet, key: string): Assignment | null {
  const detail = fleet.detail;
  const unit = fleet.units?.find(row => row.key === key);
  const workflow = detail?.workflow;
  if (!fleet.technician || detail?.key !== key || !unit?.job || !workflow?.assignment || !activeStages.has(workflow.stage)) return null;
  return {
    key, name: unit.name, status: unit.job,
    task: workflow.assignment.task === 'inspection' ? 'Inspect equipment' : detail.task,
    priority: workflow.assignment.priority,
    deadline: workflow.due_at != null && (workflow.stage === 'assigned' || workflow.stage === 'working')
      ? liveDeadline(workflow.due_at, fleet.hour) : '',
  };
}

@Component({
  selector: 'app-live-assignments',
  imports: [RouterLink],
  styles: `
    .assignment-list {
      display: grid;
      gap: 0.55rem;
      padding: 0;
      margin: 0;
      list-style: none;
    }
    .assignment-list li {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.6rem 1rem;
      padding: 0.7rem 0.85rem;
      border: 1px solid var(--line);
      border-radius: 0.6rem;
      background: var(--surface-muted);
    }
    .assignment-equipment {
      display: grid;
      flex: 1 1 12rem;
      gap: 0.15rem;
      min-width: 0;
    }
    .assignment-equipment small { color: var(--slate); }
  `,
  template: `
    <section class="panel" aria-labelledby="live-assignments-title">
      <h2 id="live-assignments-title">Live assignments</h2>
      @if (status() === 'loading') {
        <p role="status">Checking for live assignments…</p>
      } @else if (status() === 'reconnecting') {
        <p role="status">Reconnecting to the live feed.</p>
      } @else if (!rows().length) {
        <p>Live jobs appear here when the planner assigns them to you.</p>
      }
      @if (rows().length) {
        <ul class="assignment-list" role="list">
          @for (row of rows(); track row.key) {
            <li>
              <div class="assignment-equipment">
                <strong>{{ row.key }} · {{ row.name }}</strong>
                <small>{{ row.task }}</small>
                <small>{{ row.priority }} priority @if (row.deadline) { · {{ row.deadline }} }</small>
              </div>
              <span class="tag" [class.warning]="row.status === 'Assigned'">{{ row.status }}</span>
              <a
                class="secondary"
                [routerLink]="['/pm/jobs/live', row.key]"
                [attr.aria-label]="'Open assignment for ' + row.key"
              >Open assignment</a>
            </li>
          }
        </ul>
      }
    </section>
  `,
})
export class LiveAssignmentsComponent {
  private readonly api = inject(ApiClient);
  protected readonly rows = signal<Assignment[]>([]);
  protected readonly status = signal<'loading' | 'online' | 'reconnecting'>('loading');

  constructor() {
    const owner = inject(DestroyRef);
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const options = { background: true, signal: controller.signal };
    const poll = async () => {
      try {
        if (document.hidden) return;
        const fleet = await this.api.get('/api/v1/pm/live', options);
        if (fleet.status !== 'online' && fleet.status !== 'empty') {
          this.status.set('reconnecting');
          return;
        }
        const candidates = (fleet.units ?? []).filter(unit => unit.workflow && activeStages.has(unit.workflow));
        const assignments = await Promise.all(candidates.map(async ({ key }) => {
          const view = fleet.detail?.key === key ? fleet
            : await this.api.get('/api/v1/pm/live', { ...options, query: { unit: key } });
          if (view.status !== 'online') throw new Error('Live feed unavailable');
          return assignment(view, key);
        }));
        if (!controller.signal.aborted) {
          this.rows.set(assignments.filter(row => row !== null));
          this.status.set('online');
        }
      } catch {
        if (!controller.signal.aborted) this.status.set('reconnecting');
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(() => void poll(), 4000);
      }
    };
    void poll();
    owner.onDestroy(() => {
      controller.abort();
      clearTimeout(timer);
    });
  }
}
