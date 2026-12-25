import { Component, inject } from '@angular/core';
import { JsonPipe } from '@angular/common';
import { FormBuilder, ReactiveFormsModule } from '@angular/forms';
import { Types } from '../core/session';
import { AdminPage } from './page';
import { LoadStateComponent, EmptyStateComponent, SiteDatePipe } from '../shared/display';

@Component({
  selector: 'app-audit',
  imports: [ReactiveFormsModule, LoadStateComponent, EmptyStateComponent, JsonPipe, SiteDatePipe],
  template: `
    <p class="eyebrow">Security</p>
    <div class="line">
      <h1>Audit trail</h1>
      <span class="tag">Read only</span>
    </div>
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
      <div class="line">
        <h2>{{ page.total }} events</h2>
        <button (click)="refresh()" [disabled]="result.loading()">Refresh</button>
      </div>
      @for (event of page.items; track event.seq) {
        <details class="panel">
          <summary>
            #{{ event.seq }} · {{ event.action }} · {{ event.actor || 'System' }} ·
            {{ event.occurred_at | siteDate }}
          </summary>
          <hr />
          <p>Record · {{ event.object_type }} · {{ event.object_id }}</p>
          <p>Actor ID · {{ event.actor_user_id || 'Not recorded' }}</p>
          <p>Client · {{ event.client_address || 'Not recorded' }}</p>
          <p>Synthetic time · {{ event.synthetic_at | siteDate }}</p>
          <p>Group · {{ event.asset_group_id || 'Unspecified' }}</p>
          <p>Reason · {{ event.reason || 'Not recorded' }}</p>
          <div class="columns">
            <div>
              <h3>Previous values</h3>
              <pre>{{ event.previous ? (event.previous | json) : 'Not recorded' }}</pre>
            </div>
            <div>
              <h3>New values</h3>
              <pre>{{ event.new ? (event.new | json) : 'Not recorded' }}</pre>
            </div>
          </div>
          <p>Reference · {{ event.correlation_id }}</p>
        </details>
      } @empty {
        <app-empty-state title="No matching events" />
      }
      <div class="actions">
        @if (cursor) {
          <button (click)="search()">First page</button>
        }
        @if (page.next_cursor) {
          <button (click)="refresh(page.next_cursor)" [disabled]="result.loading()">Next page</button>
        }
      </div>
    }
  `,
})
export class AuditPageComponent extends AdminPage<Types['AuditPage']> {
  readonly filters = inject(FormBuilder).nonNullable.group({ actor: '', action: '' });
  cursor = '';
  private query: Record<string, string> = {};
  constructor() {
    super('core.audit.read');
    void this.search();
  }
  search() {
    this.cursor = '';
    this.query = Object.fromEntries(Object.entries(this.filters.getRawValue()).filter(([, v]) => v));
    this.result.clear();
    return this.refresh();
  }
  async refresh(cursor = this.cursor) {
    const query = cursor ? { ...this.query, cursor } : this.query;
    if (await this.load(() => this.api.get('/api/v1/admin/audit', { query }))) {
      this.cursor = cursor;
      this.result.partial.set(!!this.result.data()?.next_cursor);
    }
  }
}
