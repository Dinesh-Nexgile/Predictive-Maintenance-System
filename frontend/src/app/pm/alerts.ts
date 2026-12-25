import { Component, computed, inject, Injectable, input, signal } from '@angular/core';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { RouterLink } from '@angular/router';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';
import {
  BasisLabelComponent,
  DataTableComponent,
  FieldErrorComponent,
  LoadStateComponent,
  SiteDatePipe,
} from '../shared/display';
import { Asset, PmAssetService, ScopedQuery, words } from './assets';
import { EquipmentEvidenceComponent } from './equipment-evidence';
import { EvidencePeriod } from './forecast-service';
import { display, measure } from './model-metrics';
import {
  AlertTarget,
  ApprovalDialogComponent,
  PmRecommendationService,
  RecommendationCompareComponent,
} from './recommendations';
import {
  collect,
  EditStatusComponent,
  live,
  Queue,
  ReadOptions,
  required,
  WorkEditor,
  WorkPage,
  WorkStatusComponent,
} from './work';

type Alert = Types['Alert'];
type Detail = Types['AlertDetail'];
type RelatedJob = Pick<Types['Job'], 'id' | 'code' | 'status'>;
type Change = { change: string; occurred_at: string; snapshot: Alert };
const manage = 'pm.alert.manage';
const approve = 'pm.action.approve';
const topics = ['alert', 'recommendation', 'job', 'action_decision'];

@Injectable({ providedIn: 'root' })
export class PmAlertService {
  private readonly api = inject(ApiClient);
  private readonly revisions = inject(PmRecommendationService);
  list(query: Record<string, string>, options: ReadOptions) {
    return this.api.get('/api/v1/pm/alerts', { query, ...options });
  }
  async detail(id: string, options: ReadOptions) {
    const detail = await this.api.get('/api/v1/pm/alerts/{id}', { id, ...options });
    if (detail.recommendations.length >= 50)
      detail.recommendations = await this.revisions.versions(id, options);
    return detail;
  }
  assign(id: string, body: Types['AssignAlert'], version: number, key: string) {
    return this.api.patch('/api/v1/pm/alerts/{id}', body, { id, version, key });
  }
  close(id: string, body: Types['CloseAlert'], version: number, key: string) {
    return this.api.post('/api/v1/pm/alerts/{id}/close', body, { id, version, key });
  }
}

@Component({
  selector: 'app-urgency-reason',
  imports: [BasisLabelComponent, SiteDatePipe],
  styles: [
    `
      .urgent {
        color: #862234;
        background: #ffeff1;
      }
      .high {
        color: #75460a;
        background: #fff1cc;
      }
      .medium {
        color: #174e6a;
        background: #e6f4fa;
      }
      .flag-text {
        color: #862234;
        font-weight: 600;
      }
    `,
  ],
  template: `
    @let row = alert(); @let reason = row.urgency_reasons;
    <span [class]="'tag ' + row.urgency">{{ words(row.urgency) }} · {{ row.urgency_score }}</span>
    @for (flag of row.flags; track flag) {
      <small class="flag-text">{{ words(flag) }}</small>
    }
    <details [open]="expanded()">
      <summary>Ranking reasons</summary>
      <p>Time {{ display(reason['T']) }} · {{ reason['time'] }}</p>
      <p>Availability {{ display(reason['A']) }} · {{ reason['availability'] }}</p>
      <p>Importance {{ display(reason['I']) }} · {{ reason['importance'] }}</p>
      <p><app-basis-label basis="projected" /> Uncertainty · {{ display(reason['uncertainty']) }}</p>
      <p>Evidence age · {{ measure(reason['age_hours'], 'h') }}</p>
      @if (row.first_overdue_act_by_date) {
        <p>First overdue · {{ row.first_overdue_act_by_date | siteDate }}</p>
      }
    </details>
  `,
})
export class UrgencyReasonComponent {
  readonly alert = input.required<Alert>();
  readonly expanded = input(false);
  readonly words = words;
  readonly display = display;
  readonly measure = measure;
}

@Component({
  selector: 'app-alert-worklist',
  imports: [
    ReactiveFormsModule,
    RouterLink,
    WorkStatusComponent,
    DataTableComponent,
    UrgencyReasonComponent,
    SiteDatePipe,
    BasisLabelComponent,
  ],
  providers: live,
  template: `
    <div class="line">
      <h1>Alerts</h1>
      <button (click)="refresh()" [disabled]="state.loading()">Refresh</button>
    </div>
    <form class="panel" [formGroup]="filters" (ngSubmit)="apply()">
      <h2>Ranked worklist</h2>
      <div class="pm-fields">
        <label>Group code<input formControlName="group" maxlength="120" /></label>
        <label
          >Urgency<select formControlName="urgency">
            <option value="">All levels</option>
            @for (level of ['urgent', 'high', 'medium', 'low']; track level) {
              <option [value]="level">{{ words(level) }}</option>
            }
          </select></label
        >
        <label
          >Owner<select formControlName="owner">
            <option value="">Anyone</option>
            <option value="me">Me</option>
            <option value="unassigned">Unassigned</option>
          </select></label
        >
        <label
          >State<select formControlName="state">
            <option value="">All active</option>
            @for (value of ['open', 'acknowledged', 'planned', 'closed']; track value) {
              <option [value]="value">{{ words(value) }}</option>
            }
          </select></label
        >
      </div>
      <div class="actions">
        <button type="submit" class="primary">Apply filters</button>
        <button type="button" (click)="filters.reset(); apply()">Clear filters</button>
      </div>
    </form>
    <app-work-status [page]="this" />
    @if (data(); as list) {
      <section class="panel">
        <h2>{{ list.total }} alerts</h2>
        @if (list.items.length) {
          <app-data-table label="Ranked alerts"
            ><table class="pm-table">
              <thead>
                <tr>
                  <th>Priority</th>
                  <th>Equipment</th>
                  <th>Owner and review</th>
                  <th>Next action</th>
                  <th>State</th>
                </tr>
              </thead>
              <tbody>
                @for (row of list.items; track row.id) {
                  <tr [class.pm-changed]="updates.changed().has(row.id)">
                    <td><app-urgency-reason [alert]="row" /></td>
                    <td>
                      <a [routerLink]="['/pm/alerts', row.id]" queryParamsHandling="preserve"
                        >{{ row.tag }} · {{ row.component_name }}</a
                      >
                      <small>{{ row.group }} · {{ words(row.issue_group || 'unclassified') }}</small>
                    </td>
                    <td>
                      {{ row.owner_name || 'Unassigned' }}
                      <small>Review · {{ row.review_date | siteDate }}</small>
                    </td>
                    <td>
                      {{ row.next_action || 'Not recorded'
                      }}<small
                        ><app-basis-label basis="projected" /> Act by {{ row.act_by_date | siteDate }}</small
                      >
                    </td>
                    <td>{{ words(row.state) }}</td>
                  </tr>
                }
              </tbody>
            </table></app-data-table
          >
        } @else {
          <p>No alerts match these filters.</p>
        }
        <div class="actions">
          @if (query['cursor']) {
            <button (click)="apply()">First page</button>
          }
          @if (list.next_cursor) {
            <button (click)="apply(list.next_cursor)">Next alerts</button>
          }
        </div>
      </section>
    }
  `,
})
export class AlertWorklistPageComponent extends Queue<Alert> {
  private readonly service = inject(PmAlertService);
  readonly words = words;
  readonly filters = this.formBuilder.group({ group: '', urgency: '', owner: '', state: '' });
  constructor() {
    super();
    this.start(this.filters, topics, (query, opts) => this.service.list(query, opts));
  }
}

@Component({
  selector: 'app-alert-assign',
  imports: [MatDialogModule, ReactiveFormsModule, EditStatusComponent, FieldErrorComponent],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>Manage alert · {{ data.alert().tag }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this">
          <p>
            Current state · {{ data.alert().state }} · {{ data.alert().owner_name || 'Unassigned' }} ·
            {{ data.alert().review_date || 'No review date' }} · {{ data.alert().next_action }}
          </p>
        </app-edit-status>
        <label
          >Alert owner<select formControlName="owner_user_id">
            <option value="">Unassigned</option>
            @for (person of data.alert().owners; track person.id) {
              <option [value]="person.id">{{ person.name }}</option>
            }
          </select></label
        ><app-field-error [control]="form.controls.owner_user_id" />
        <label>Review date<input type="date" formControlName="review_date" /></label
        ><app-field-error [control]="form.controls.review_date" />
        <label>Next action<textarea formControlName="next_action" maxlength="2000"></textarea></label
        ><app-field-error [control]="form.controls.next_action" />
        @if (data.alert().state === 'open') {
          <label><input type="checkbox" formControlName="acknowledge" /> Acknowledge alert</label>
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked()">Save alert</button>
      </mat-dialog-actions>
    </form>
  `,
})
export class AlertAssignDialogComponent extends WorkEditor {
  readonly data = inject<AlertTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmAlertService);
  readonly form = this.fb.group({
    owner_user_id: this.data.alert().owner_user_id ?? '',
    review_date: this.data.alert().review_date ?? '',
    next_action: [this.data.alert().next_action ?? '', Validators.pattern(/\S/)],
    acknowledge: false,
  });
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  save() {
    const { owner_user_id, review_date, next_action, acknowledge } = this.form.getRawValue();
    const row = this.data.alert();
    const body: Types['AssignAlert'] = {
      owner_user_id: owner_user_id || null,
      review_date: review_date || null,
      next_action: next_action.trim() || null,
      ...(acknowledge && row.state === 'open' ? { state: 'acknowledged' } : {}),
    };
    void this.commit(body, (key) => this.service.assign(row.id, body, row.version, key));
  }
}

@Component({
  selector: 'app-alert-close',
  imports: [
    MatDialogModule,
    ReactiveFormsModule,
    EditStatusComponent,
    FieldErrorComponent,
    LoadStateComponent,
    SiteDatePipe,
  ],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>Close alert · {{ data.alert().tag }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this">
          <p>
            Current state · {{ data.alert().state }} · {{ data.alert().next_action }} ·
            {{ data.alert().urgency }}
          </p>
        </app-edit-status>
        <p>Closing this alert also resolves its anomaly.</p>
        <label
          >Closure reason<select required formControlName="reason" (change)="loadTargets()">
            <option value="">Choose a reason</option>
            @for (reason of reasons; track reason) {
              <option [value]="reason">{{ words(reason) }}</option>
            }
          </select></label
        ><app-field-error [control]="form.controls.reason" />
        @if (form.controls.reason.value === 'duplicate') {
          <app-load-state [state]="targets" />
          <label
            >Original alert<select formControlName="duplicate_of_id" required>
              <option value="">Choose another alert</option>
              @for (row of targets.data(); track row.id) {
                <option [value]="row.id">
                  {{ row.tag }} · {{ row.component_name }} · {{ row.first_identified_at | siteDate }} ·
                  {{ row.state }}
                </option>
              }
            </select></label
          ><app-field-error
            [control]="form.controls.duplicate_of_id"
            message="Choose a distinct original alert."
          />
          @if (targets.data()?.length === 0) {
            <p>No eligible original alerts in this group.</p>
          }
        }
        <label
          >Note{{ form.controls.reason.value === 'other' ? ' (required)' : ''
          }}<textarea formControlName="note" maxlength="2000"></textarea>
        </label>
        <app-field-error [control]="form.controls.note" message="Add an explanation." />
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="danger" [disabled]="blocked()">Confirm closure</button>
      </mat-dialog-actions>
    </form>
  `,
})
export class AlertCloseDialogComponent extends WorkEditor {
  readonly data = inject<AlertTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmAlertService);
  readonly words = words;
  readonly reasons: Types['CloseAlert']['reason'][] = [
    'confirmed_resolution',
    'expected_behaviour',
    'duplicate',
    'other',
  ];
  readonly form = this.fb.group({
    reason: this.fb.control<Types['CloseAlert']['reason'] | ''>('', Validators.required),
    note: '',
    duplicate_of_id: '',
  });
  readonly targets = new ScopedQuery<Alert[]>();
  constructor() {
    super();
    this.track(this.data, this.form);
    this.loadTargets();
    this.owner.onDestroy(() => this.targets.clear());
  }
  loadTargets() {
    if (this.form.controls.reason.value !== 'duplicate') return;
    const row = this.data.alert();
    void this.targets.read(async (signal) => {
      const lists = await Promise.all(
        [{}, { state: 'closed' }].map((state) =>
          collect((query) =>
            this.service.list({ ...query, group: row.group, ...state } as Record<string, string>, {
              signal,
              background: false,
            }),
          ),
        ),
      );
      return lists.flat().filter((a) => a.id !== row.id && !a.duplicate_of_id);
    });
  }
  save() {
    const { reason, note, duplicate_of_id } = this.form.getRawValue();
    const { note: description, duplicate_of_id: duplicate } = this.form.controls;
    description.setValidators(reason === 'other' ? required : []);
    description.updateValueAndValidity();
    duplicate.setErrors(
      reason === 'duplicate' && !this.targets.data()?.some((row) => row.id === duplicate_of_id)
        ? { original: true }
        : null,
    );
    if (!this.valid() || !reason) return;
    const row = this.data.alert();
    const body = {
      reason,
      note: note.trim() || null,
      duplicate_of_id: reason === 'duplicate' ? duplicate_of_id : null,
    };
    void this.commit(body, (key) => this.service.close(row.id, body, row.version, key));
  }
}

@Component({
  selector: 'app-alert-detail',
  imports: [
    RouterLink,
    WorkStatusComponent,
    SiteDatePipe,
    UrgencyReasonComponent,
    BasisLabelComponent,
    RecommendationCompareComponent,
    EquipmentEvidenceComponent,
    LoadStateComponent,
  ],
  providers: live,
  template: `
    <p><a routerLink="/pm/alerts" queryParamsHandling="preserve">‹ Back to alerts</a></p>
    <div class="line">
      <h1>{{ data()?.tag || 'Alert' }} · Alert details</h1>
      <button (click)="refresh()" [disabled]="state.loading()">Refresh</button>
    </div>
    <app-work-status [page]="this" />
    @if (data(); as row) {
      <section class="panel">
        <div class="line">
          <h2>{{ row.component_name }} · {{ row.group }}</h2>
          <span class="tag">{{ words(row.state) }}</span>
        </div>
        <p>
          <a [routerLink]="['/pm/assets', row.asset_id]" [queryParams]="{ component: row.component_id }"
            >View equipment</a
          >
          · {{ words(row.issue_group || 'unclassified') }} · {{ row.method || 'Unknown method' }}
        </p>
        <div class="columns">
          <app-urgency-reason [alert]="row" [expanded]="true" />
          <div>
            <h3>Next action</h3>
            <p>{{ row.next_action || 'Not recorded' }}</p>
            <p>{{ row.owner_name || 'Unassigned' }} · Review {{ row.review_date | siteDate }}</p>
            <p><app-basis-label basis="projected" /> Act by {{ row.act_by_date | siteDate }}</p>
            <p>First identified · {{ row.first_identified_at | siteDate }}</p>
            <p>Visible · {{ row.visible_at | siteDate }}</p>
          </div>
        </div>
        @if (row.previous_alert_id) {
          <a [routerLink]="['/pm/alerts', row.previous_alert_id]">Previous alert</a>
        }
        @if (row.state === 'closed') {
          <p>
            Closed · {{ row.closed_at | siteDate }} · {{ words(row.closure_reason || 'unknown') }} ·
            {{ row.closure_note }}
          </p>
          @if (row.duplicate_of_id) {
            <a [routerLink]="['/pm/alerts', row.duplicate_of_id]">Original alert</a>
          }
        } @else if (manageable()) {
          <div class="actions">
            <button (click)="edit('assign')">Manage alert</button>
            <button class="danger" (click)="edit('close')">Close alert</button>
          </div>
        }
        <hr />
        <h3>Linked work</h3>
        @for (job of jobs(); track job.id) {
          <p>
            <a [routerLink]="['/pm/jobs', job.id]">{{ job.code }}</a> · {{ words(job.status) }}
          </p>
        } @empty {
          <p>No approved jobs.</p>
        }
        <details>
          <summary>Alert history · {{ changes().length }}</summary>
          @for (event of changes(); track $index) {
            <p>
              {{ event.occurred_at | siteDate }} · {{ words(event.change) }} · {{ event.snapshot.state }} ·
              {{ event.snapshot.urgency }} · {{ event.snapshot.next_action }}
            </p>
          }
        </details>
      </section>
      <section class="panel">
        <div class="line">
          <h2>Recommendation</h2>
          @if (approvable()) {
            <button class="primary" (click)="edit('approve')">Review action</button>
          }
        </div>
        @if (row.recommendations.length) {
          <app-recommendation-compare [alert]="row" />
        } @else {
          <p>No recommendation is available yet.</p>
        }
      </section>
      <app-load-state [state]="equipment" />
      @if (part(); as component) {
        @for (active of [component]; track active.id) {
          <app-equipment-evidence
            [part]="active"
            [assetId]="row.asset_id"
            [groupId]="row.asset_group_id"
            [label]="row.tag"
            [anomalyId]="row.anomaly_id"
            [revisions]="row.recommendations"
            (inspect)="inspect(row, $event)"
          />
        }
      }
    }
  `,
})
export class AlertDetailPageComponent extends WorkPage<Detail> {
  readonly words = words;
  private readonly service = inject(PmAlertService);
  private readonly assets = inject(PmAssetService);
  private id = '';
  readonly equipment = new ScopedQuery<Asset>();
  readonly part = computed(() =>
    this.equipment.data()?.components.find((row) => row.id === this.data()?.component_id),
  );
  readonly jobs = computed(() => (this.data()?.jobs ?? []) as unknown as RelatedJob[]);
  readonly changes = computed(() => (this.data()?.history ?? []) as unknown as Change[]);
  readonly manageable = computed(
    () => this.data()?.state !== 'closed' && this.can(manage, this.data()?.asset_group_id ?? ''),
  );
  readonly approvable = computed(
    () =>
      this.data()?.state !== 'closed' &&
      !!this.data()?.recommendations.length &&
      !this.jobs().some((job) => job.status !== 'completed') &&
      this.can(approve, this.data()?.asset_group_id ?? ''),
  );
  constructor() {
    super();
    this.watch(
      topics,
      (opts) => this.service.detail(this.id, opts),
      (item) => item.topic !== 'alert' || item.object_id === this.id,
    );
    this.routeChanged(() => {
      this.id = this.route.snapshot.paramMap.get('id')!;
      this.equipment.clear();
    });
    this.owner.onDestroy(() => this.equipment.clear());
  }
  override async refresh(background = false) {
    const ok = await super.refresh(background);
    const row = this.data();
    if (!row) this.equipment.clear();
    if (!ok || !row) return false;
    if (!background || !this.equipment.data())
      return this.equipment.read((signal) => this.assets.detail(row.asset_id, signal, background));
    return true;
  }
  inspect(row: Alert, period: EvidencePeriod) {
    void this.router.navigate(['/pm/assets', row.asset_id], {
      queryParams: { component: row.component_id, ...period },
    });
  }
  edit(kind: 'assign' | 'close' | 'approve') {
    const isApproval = kind === 'approve';
    const row = this.data();
    if (!row || !(isApproval ? this.approvable() : this.manageable())) return;
    const data: AlertTarget = {
      draftId: kind + row.id,
      permission: isApproval ? approve : manage,
      version: () => (isApproval ? this.data()?.recommendations[0]?.id : this.data()?.version),
      alert: () => this.data() ?? row,
      available: () => this.data()?.id === row.id && (isApproval ? this.approvable() : this.manageable()),
      refresh: () => this.refresh(),
    };
    const component =
      kind === 'assign'
        ? AlertAssignDialogComponent
        : kind === 'close'
          ? AlertCloseDialogComponent
          : ApprovalDialogComponent;
    this.dialog
      .open<WorkEditor, AlertTarget>(component, { data, width: '36rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed) {
          this.notice.set(
            isApproval ? 'Approved. Planned job ' + saved.code + ' created.' : 'Alert updated.',
          );
          void this.refresh();
        }
      });
  }
}
