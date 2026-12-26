import { afterNextRender, Component, inject, Injector } from '@angular/core';
import { ReactiveFormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Types } from '../core/session';
import {
  DataTableComponent,
  EmptyStateComponent,
  FieldErrorComponent,
  LoadStateComponent,
  SiteDatePipe,
} from '../shared/display';
import {
  assetTopics,
  available,
  compact,
  ConditionBadgeComponent,
  driver,
  PmAssetService,
  ScopedQuery,
} from './assets';
import { FeedControlComponent, FeedService } from './feed';
import { ReportActionComponent } from './reports';
import { PmUpdateService } from './updates';

@Component({
  selector: 'app-asset-list',
  imports: [
    ReactiveFormsModule,
    RouterLink,
    LoadStateComponent,
    DataTableComponent,
    ConditionBadgeComponent,
    SiteDatePipe,
    FieldErrorComponent,
    EmptyStateComponent,
    FeedControlComponent,
    ReportActionComponent,
  ],
  providers: [PmUpdateService, FeedService],
  template: `
    <p class="eyebrow">Fleet monitoring</p>
    <div class="line">
      <h1>Equipment</h1>
      <button (click)="refresh()" [disabled]="result.loading()">Refresh</button>
    </div>
    <app-feed-control />
    <app-report-action hostPage="assets" [groupId]="assets.filters.controls.group.value" />
    <form class="panel" [formGroup]="assets.filters" (ngSubmit)="search()">
      <h2>Find equipment</h2>
      <div class="pm-fields">
        <label>Asset tag<input type="search" formControlName="tag" /></label>
        @for (f of selections; track f.key) {
          <label
            >{{ f.label }}
            <select [formControlName]="f.key">
              <option value="">All</option>
              @for (option of result.data()?.[f.options]; track option.id) {
                <option [value]="option.id">{{ option.name }} · {{ option.code }}</option>
              }
            </select>
          </label>
        }
      </div>
      <details [open]="expanded" (toggle)="expanded = advanced.open" #advanced>
        <summary>Component and profile filters</summary>
        <div class="pm-fields">
          @for (f of extra; track f.key) {
            <div>
              <label>{{ f.label }}<input [formControlName]="f.key" /></label>
              <app-field-error
                [control]="assets.filters.controls[f.key]"
                message="Use a positive whole number up to 2147483647."
              />
            </div>
          }
        </div>
      </details>
      <div class="actions">
        <button type="submit" class="primary">Search</button>
        <button type="button" (click)="reset()">Clear filters</button>
        <ng-content select="[exportActions]" />
      </div>
    </form>
    <app-load-state [state]="result" />
    @if (result.data(); as page) {
      @if (page.items.length) {
        <section class="panel">
          <div class="line">
            <h2>Matching equipment</h2>
            <span class="tag">{{ page.total }} total</span>
          </div>
          <app-data-table label="Equipment results">
            <table class="pm-table">
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Site / group</th>
                  <th>Condition</th>
                  <th>Driving component</th>
                  <th>Assessed</th>
                  <th>Availability</th>
                </tr>
              </thead>
              <tbody>
                @for (row of page.items; track row.id) {
                  <tr [class.pm-changed]="updates.changed().has(row.id)">
                    <td>
                      <a [routerLink]="['/pm/assets', row.id]" (click)="remember()"
                        ><strong>{{ row.tag }}</strong></a
                      ><small>{{ row.name }} · {{ row.equipment_type.name }}</small>
                    </td>
                    <td>
                      {{ row.site.name }}<small>{{ row.group.name }}</small>
                    </td>
                    <td>
                      <app-condition-badge [item]="row" />
                      @if (row.reassessment_status) {
                        <small class="warning">{{ row.reassessment_status }}</small>
                      }
                    </td>
                    <td>{{ driver(row) }}</td>
                    <td>{{ row.assessed_at | siteDate }}</td>
                    <td>
                      {{ available(row.availability)
                      }}<small>{{ row.availability_observed_at | siteDate }}</small>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </app-data-table>
          <div class="actions">
            <button [disabled]="!assets.previous.length || result.loading()" (click)="back()">
              Previous
            </button>
            <span>Page {{ assets.previous.length + 1 }}</span>
            <button [disabled]="!page.next_cursor || result.loading()" (click)="next(page.next_cursor)">
              Next
            </button>
          </div>
        </section>
      } @else {
        <app-empty-state title="No matching equipment"
          >Check your filters or clear them to see all accessible equipment.</app-empty-state
        >
      }
    }
  `,
})
export class AssetListPageComponent {
  readonly selections = [
    { label: 'Group', key: 'group', options: 'groups' },
    { label: 'Site', key: 'site', options: 'sites' },
    { label: 'Equipment type', key: 'equipment_type', options: 'equipment_types' },
  ] as const;
  readonly extra = [
    { label: 'Domain', key: 'domain' },
    { label: 'Parent', key: 'parent' },
    { label: 'Component', key: 'component' },
    { label: 'Profile', key: 'profile' },
    { label: 'Revision', key: 'revision' },
    { label: 'Method', key: 'method' },
  ] as const;
  readonly assets = inject(PmAssetService);
  readonly result = new ScopedQuery<Types['AssetPage']>();
  readonly updates = inject(PmUpdateService);
  private readonly injector = inject(Injector);
  expanded = this.extra.some((f) => !!this.assets.filters.controls[f.key].value);
  readonly driver = driver;
  readonly available = available;
  constructor() {
    this.updates.subscribe({
      topics: assetTopics,
      refetch: () => this.refresh(true),
      clear: () => this.result.clear(),
    });
    void this.refresh();
  }
  remember() {
    this.assets.position = window.scrollY;
  }
  async refresh(background = false) {
    const ok = await this.result.read((signal) => this.assets.page(signal, background));
    if (ok && this.assets.position) {
      const top = this.assets.position;
      this.assets.position = 0;
      afterNextRender(() => window.scrollTo({ top }), { injector: this.injector });
    }
    return ok;
  }
  search() {
    const filters = this.assets.filters;
    if (filters.invalid) {
      filters.markAllAsTouched();
      return;
    }
    this.assets.query = compact(filters.getRawValue());
    this.assets.previous = [];
    this.result.clear();
    void this.refresh();
  }
  reset() {
    this.assets.reset();
    this.expanded = false;
    this.search();
  }
  next(cursor: string | null) {
    if (!cursor) return;
    this.assets.previous.push(this.assets.query['cursor'] ?? '');
    this.assets.query = { ...this.assets.query, cursor };
    this.result.clear();
    void this.refresh();
  }
  back() {
    const cursor = this.assets.previous.pop();
    this.assets.query = compact({ ...this.assets.query, cursor: cursor ?? '' });
    this.result.clear();
    void this.refresh();
  }
}
