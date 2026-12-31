import { Component, computed, inject, Injectable, input, signal } from '@angular/core';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';
import {
  BasisLabelComponent,
  DurationPipe,
  FieldErrorComponent,
  SiteDatePipe,
  QuantityPipe,
} from '../shared/display';
import { context } from './assets';
import { around } from './forecast-service';
import { EvaluationTableComponent } from './model-metrics';
import { collect, EditStatusComponent, EditTarget, ReadOptions, required, WorkEditor } from './work';

type Revision = Types['Recommendation'];
type Option = Revision['options'][number];
interface Evidence {
  signals: {
    code: string;
    signal_id: string;
    value: number | null;
    unit: string;
    low: number | null;
    high: number | null;
    observed_at: string | null;
    freshness: string;
  }[];
  operating_condition: string | null;
  alternatives: string[];
  conflicts: string[];
  explanation: Record<string, unknown>;
}
export interface AlertTarget extends EditTarget {
  alert: () => Types['AlertDetail'];
}

@Injectable({ providedIn: 'root' })
export class PmRecommendationService {
  private readonly api = inject(ApiClient);
  versions(id: string, options: ReadOptions) {
    return collect((query) =>
      this.api.get('/api/v1/pm/alerts/{id}/recommendations', { id, ...options, query }),
    );
  }
  approve(id: string, body: Types['Approve'], key: string) {
    return this.api.post('/api/v1/pm/recommendations/{id}/decisions', body, { id, key });
  }
}

@Component({
  selector: 'app-evidence-link',
  imports: [RouterLink, SiteDatePipe, QuantityPipe, BasisLabelComponent],
  template: `
    @let row = point();
    <strong>{{ row.code }}</strong> · <app-basis-label basis="recorded" />
    {{ row.value | quantity: row.unit }}
    <p>
      Expected {{ row.low ?? 'Unknown' }} – {{ row.high ?? 'Unknown' }} {{ row.unit }} · {{ row.freshness }}
    </p>
    @if (row.observed_at) {
      <a [routerLink]="['/pm/assets', alert().asset_id]" [queryParams]="query()"
        >Open {{ row.code }} readings · <time [attr.datetime]="row.observed_at">{{ row.observed_at | siteDate }}</time></a
      >
    } @else {
      No observation recorded
    }
  `,
})
export class EvidenceLinkComponent {
  readonly alert = input.required<Types['Alert']>();
  readonly point = input.required<Evidence['signals'][number]>();
  readonly query = computed(() => ({
    component: this.alert().component_id,
    signal: this.point().signal_id,
    ...around(this.point().observed_at!),
  }));
}

@Component({
  selector: 'app-action-options',
  imports: [DurationPipe, BasisLabelComponent],
  template: `
    @for (option of revision().options; track option.id) {
      <article class="work-item">
        <div class="line">
          <h3>{{ option.name }}</h3>
          @if (option.id === revision().action_option_id) {
            <span class="tag">Recommended</span>
          }
        </div>
        <p>{{ option.implications }}</p>
        <p>
          <app-basis-label basis="estimated" /> Duration {{ option.duration_min | minutes }} · Interruption
          {{ option.interruption_min | minutes }}
        </p>
        <small>Parts · {{ needs(option.parts) }} · Skills · {{ needs(option.skills) }}</small>
      </article>
    }
  `,
})
export class ActionOptionsComponent {
  readonly revision = input.required<Revision>();
  needs(values: Record<string, unknown>) {
    return Object.keys(values).length ? context(values) : 'None listed';
  }
}

@Component({
  selector: 'app-recommendation-panel',
  imports: [
    EvidenceLinkComponent,
    ActionOptionsComponent,
    EvaluationTableComponent,
    SiteDatePipe,
    BasisLabelComponent,
  ],
  template: `
    @let row = revision();
    <h3>{{ heading() }} · v{{ row.version_no }}</h3>
    <small
      ><time [attr.datetime]="row.created_at">{{ row.created_at | siteDate }}</time>
      @if (row.decision_id) {
        · Used for approval
      }
    </small>
    <p>
      @if (row.provisional) {
        <span class="tag warning">Provisional</span>
      }
      {{ row.suspected_condition }}
    </p>
    <p><strong>Confirmation check</strong> · {{ row.confirmation_check }}</p>
    <p><app-basis-label basis="projected" /> {{ row.timing_reason }}</p>
    @for (gap of row.evidence_gaps; track $index) {
      <p class="warning">Evidence gap · {{ gap }}</p>
    }
    @for (conflict of evidence().conflicts; track $index) {
      <p class="warning">{{ conflict }}</p>
    }
    @if (evidence().alternatives?.length) {
      <p>Other hypotheses · {{ evidence().alternatives.join(', ') }}</p>
    }
    <app-action-options [revision]="row" />
    <h3>Evidence at this revision</h3>
    <p>Operating condition · {{ evidence().operating_condition || 'Unknown' }}</p>
    @for (point of evidence().signals; track point.signal_id) {
      <div class="work-item"><app-evidence-link [point]="point" [alert]="alert()" /></div>
    } @empty {
      <p>No linked readings.</p>
    }
    @if (evidence().explanation) {
      <details>
        <summary>Model evidence at approval or review</summary>
        <app-evaluation-table title="Pattern and signal effects" [data]="evidence().explanation" />
      </details>
    }
  `,
})
export class RecommendationPanelComponent {
  readonly revision = input.required<Revision>();
  readonly alert = input.required<Types['Alert']>();
  readonly heading = input('Current');
  readonly evidence = computed(() => this.revision().what_changed as unknown as Evidence);
}

@Component({
  selector: 'app-recommendation-compare',
  imports: [RecommendationPanelComponent, SiteDatePipe],
  template: `
    @let list = alert().recommendations;
    @if (list.length > 1) {
      <label
        >Compare current version with
        <select (change)="choose($event)" [value]="previous()?.id">
          @for (row of list.slice(1); track row.id) {
            <option [value]="row.id" [selected]="previous()?.id === row.id">
              v{{ row.version_no }} · {{ row.created_at | siteDate
              }}{{ row.decision_id ? ' · Used for approval' : '' }}
            </option>
          }
        </select>
      </label>
    }
    <div [class.columns]="!!previous()">
      @if (list[0]) {
        <app-recommendation-panel class="work-item" [revision]="list[0]" [alert]="alert()" />
      }
      @if (previous(); as item) {
        <app-recommendation-panel class="work-item" heading="Earlier" [revision]="item" [alert]="alert()" />
      }
    </div>
  `,
})
export class RecommendationCompareComponent {
  readonly alert = input.required<Types['AlertDetail']>();
  readonly selected = signal('');
  readonly previous = computed(() => {
    const older = this.alert().recommendations.slice(1);
    return (
      older.find((row) => row.id === this.selected()) ?? older.find((row) => row.decision_id) ?? older[0]
    );
  });
  choose(event: Event) {
    this.selected.set((event.target as HTMLSelectElement).value);
  }
}

@Component({
  selector: 'app-approve',
  imports: [
    MatDialogModule,
    ReactiveFormsModule,
    EditStatusComponent,
    FieldErrorComponent,
    DurationPipe,
    RecommendationPanelComponent,
  ],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>Approve work · {{ data.alert().tag }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this">
          Compare the reviewed action with the latest recommendation. Choose an action again.
          <app-recommendation-panel heading="Reviewed" [revision]="reviewed()" [alert]="data.alert()" />
          <app-recommendation-panel [revision]="current()" [alert]="data.alert()" />
        </app-edit-status>
        <p>Recommendation v{{ reviewed().version_no }} · {{ reviewed().suspected_condition }}</p>
        <label
          >Job owner<select formControlName="owner_user_id" required>
            <option value="">Select owner</option>
            @for (person of data.alert().owners; track person.id) {
              <option [value]="person.id">{{ person.name }}</option>
            }
          </select></label
        ><app-field-error [control]="form.controls.owner_user_id" />
        <label
          >Action<select formControlName="action_option_id" required>
            <option value="">Select an action</option>
            @for (option of reviewed().options; track option.id) {
              <option [value]="option.id">
                {{ option.name }}{{ option.id === reviewed().action_option_id ? ' · Recommended' : '' }}
              </option>
            }
          </select></label
        ><app-field-error [control]="form.controls.action_option_id" />
        @if (choice(); as chosen) {
          <p>{{ chosen.implications }} · {{ chosen.duration_min | minutes }}</p>
          @if (chosen.id !== reviewed().action_option_id) {
            <label
              >Override reason<textarea formControlName="reason" maxlength="2000" required></textarea>
            </label>
            <app-field-error [control]="form.controls.reason" message="Explain why this action is needed." />
          }
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button type="submit" class="primary" [disabled]="blocked()">
          Approve {{ choice()?.name ?? 'action' }}
        </button>
      </mat-dialog-actions>
    </form>
  `,
})
export class ApprovalDialogComponent extends WorkEditor {
  readonly data = inject<AlertTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmRecommendationService);
  readonly current = computed(() => this.data.alert().recommendations[0]);
  readonly reviewed = signal(this.current());
  readonly form = this.fb.group({
    owner_user_id: [this.data.alert().owner_user_id ?? '', Validators.required],
    action_option_id: [this.current().action_option_id, Validators.required],
    reason: ['', Validators.pattern(/\S/)],
  });
  constructor() {
    super();
    this.track(this.data, this.form);
    this.reviewed.set(
      this.data.alert().recommendations.find((row) => row.id === this.baseline()) ?? this.current(),
    );
  }
  choice(): Option | undefined {
    return this.reviewed().options.find((row) => row.id === this.form.controls.action_option_id.value);
  }
  override review() {
    this.reviewed.set(this.current());
    this.form.controls.action_option_id.reset('');
    super.review();
  }
  save() {
    const { owner_user_id, action_option_id, reason } = this.form.getRawValue();
    const override = action_option_id !== this.reviewed().action_option_id;
    this.form.controls.reason.setValidators(override ? required : []);
    this.form.controls.reason.updateValueAndValidity();
    if (!this.choice()) this.form.controls.action_option_id.setErrors({ required: true });
    const body = { owner_user_id, action_option_id, ...(override ? { reason: reason.trim() } : {}) };
    void this.commit(body, (key) => this.service.approve(this.reviewed().id, body, key));
  }
}
