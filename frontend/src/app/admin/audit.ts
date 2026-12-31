import { PageRefreshDirective } from '../shared/page-refresh';
import { Component, computed, inject, signal } from '@angular/core';
import { JsonPipe } from '@angular/common';
import { FormBuilder, ReactiveFormsModule } from '@angular/forms';
import { Types } from '../core/session';
import { AdminPage } from './page';
import { LoadStateComponent, EmptyStateComponent, SiteDatePipe } from '../shared/display';
import { RecordLabelPipe } from '../shared/record-label';

@Component({
  selector: 'app-audit',
  imports: [PageRefreshDirective, ReactiveFormsModule, LoadStateComponent, EmptyStateComponent, JsonPipe, SiteDatePipe, RecordLabelPipe],
  template: `
    <header class="page-header">
      <div class="page-header-heading">
        <p class="eyebrow">Security</p>
        <h1>Audit trail</h1>
      </div>
      <div class="page-header-actions">
        <span class="tag">Read only</span>
        <button type="button" appPageRefresh>Refresh</button>
      </div>
    </header>
    <form class="panel" [formGroup]="filters" (ngSubmit)="search()">
      <div class="columns">
        <label>Actor username or ID<input formControlName="actor" maxlength="120" /></label>
        <label>Action<input formControlName="action" maxlength="120" /></label>
      </div>
      <div class="actions">
        <button class="primary" [disabled]="result.loading()">Search</button
        ><button type="button" (click)="filters.reset(); search()">Clear filters</button>
      </div>
    </form>
    <app-load-state [state]="result" />
    @if (result.data(); as page) {
      <h2>{{ page.items.length }} {{ page.items.length === 1 ? 'event' : 'events' }} shown</h2>
      @for (event of page.items; track event.seq) {
        <details class="panel">
          <summary>
            #{{ event.seq }} · {{ event.action }} · {{ event.actor || 'System' }} ·
            <time [attr.datetime]="event.occurred_at">{{ event.occurred_at | siteDate }}</time>
          </summary>
          <hr />
          <p>Record · {{ event.object_type.replaceAll('_', ' ') }}</p>
          <p>Client · {{ event.client_address || 'Not recorded' }}</p>
          <p>Synthetic time · <time [attr.datetime]="event.synthetic_at">{{ event.synthetic_at | siteDate }}</time></p>
          <p>Reason · {{ event.reason || 'Not recorded' }}</p>
          <div class="columns">
            <div>
              <h3>Previous values</h3>
              <pre>{{ event.previous ? (event.previous | json | recordLabel) : 'Not recorded' }}</pre>
            </div>
            <div>
              <h3>New values</h3>
              <pre>{{ event.new ? (event.new | json | recordLabel) : 'Not recorded' }}</pre>
            </div>
          </div>
        </details>
      } @empty {
        <app-empty-state title="No matching events" />
      }
      @if (page.items.length || pageNumber() > 1) {
        <div class="actions" role="group" aria-label="Audit trail pagination">
          <span role="status">Page {{ pageNumber() }}</span>
          @if (pageNumber() > 2) {
            <button type="button" (click)="firstPage()" [disabled]="result.loading()">First page</button>
          }
          <button type="button" (click)="previousPage()" [disabled]="pageNumber() === 1 || result.loading()">
            Previous
          </button>
          <button type="button" (click)="nextPage(page.next_cursor)" [disabled]="!page.next_cursor || result.loading()">
            Next
          </button>
        </div>
      }
    }
  `,
})
export class AuditPageComponent extends AdminPage<Types['AuditPage']> {
  readonly filters = inject(FormBuilder).nonNullable.group({ actor: '', action: '' });
  private readonly pageSize = 10;
  private readonly cursors = signal<readonly string[]>(['']);
  readonly pageNumber = computed(() => this.cursors().length);
  private query: Record<string, string> = {};
  constructor() {
    super('core.audit.read');
    void this.search();
  }
  search() {
    this.query = Object.fromEntries(Object.entries(this.filters.getRawValue()).filter(([, v]) => v));
    this.cursors.set(['']);
    this.result.clear();
    return this.firstPage();
  }
  firstPage() {
    return this.loadPage(['']);
  }
  previousPage() {
    if (this.pageNumber() > 1) void this.loadPage(this.cursors().slice(0, -1));
  }
  nextPage(cursor: string | null) {
    if (cursor) void this.loadPage([...this.cursors(), cursor]);
  }
  private async loadPage(cursors: readonly string[]) {
    if (this.result.loading()) return;
    const cursor = cursors.at(-1);
    const query = { ...this.query, limit: String(this.pageSize), ...(cursor ? { cursor } : {}) };
    if (await this.load(() => this.api.get('/api/v1/admin/audit', { query }))) {
      this.cursors.set(cursors);
    }
  }
}
