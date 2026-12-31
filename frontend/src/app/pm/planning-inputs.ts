import { PageRefreshDirective } from '../shared/page-refresh';
import { NgTemplateOutlet } from '@angular/common';
import { GlyphComponent } from '../core/login-machine';
import { Component, computed, inject, signal } from '@angular/core';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { RouterLink } from '@angular/router';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';
import {
  BasisLabelComponent,
  FieldErrorComponent,
  LoadStateComponent,
  SiteDatePipe,
  SITE_ZONE,
} from '../shared/display';
import { Asset, ScopedQuery, words } from './assets';
import { PmForecastService } from './forecast-service';
import { planningTopics, planPermission } from './schedule-service';
import { canPlan, UsagePlanData, UsagePlanDialogComponent } from './usage-plan';
import {
  collect,
  EditStatusComponent,
  EditTarget,
  live,
  required,
  siteInput,
  siteTime,
  toInstant,
  WorkEditor,
  WorkPage,
  WorkStatusComponent,
} from './work';

const kinds = ['windows', 'downtime', 'commitments', 'minimums'] as const;
type Kind = (typeof kinds)[number];
type Item = Types['Window'] | Types['Downtime'] | Types['Commitment'] | Types['Minimum'];
type Row = Types['PlanningEdit'] & Partial<Types['Minimum']> & { asset_id?: string; version: number };
interface Target extends EditTarget {
  kind: Kind;
  row: () => Row | undefined;
  assets: Asset[];
}
const clock = new SiteDatePipe();
function targetName(row: Row, assets: Asset[]) {
  return row.asset_id
    ? assets.find((a) => a.id === row.asset_id)?.tag
    : row.asset_group_id
      ? assets.find((a) => a.group.id === row.asset_group_id)?.group.name
      : row.site_id
        ? assets.find((a) => a.site.id === row.site_id)?.site.name
        : row.equipment_type_id
          ? assets.find((a) => a.equipment_type.id === row.equipment_type_id)?.equipment_type.name
          : row.fleet_id;
}

function title(row: Row, assets: Asset[]) {
  const range = row.start_at
    ? clock.transform(row.start_at) + ' to ' + clock.transform(row.end_at)
    : row.from_date + ' to ' + (row.to_date || 'open end');
  return [
    targetName(row, assets) || 'Unknown equipment',
    range,
    row.note || row.reason || row.name,
    row.min_available != null ? 'Minimum available ' + row.min_available : '',
    row.required_assets != null ? 'Required assets ' + row.required_assets : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

@Component({
  selector: 'app-planning-editor',
  imports: [ReactiveFormsModule, MatDialogModule, FieldErrorComponent, EditStatusComponent],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>{{ original ? 'Edit' : 'Add' }} · {{ words(kind) }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this">
          @if (data.row(); as current) {
            <p [class.time-text]="current.start_at">{{ title(current, data.assets) }}</p>
          }
        </app-edit-status>
        <p>Use Asia/Kolkata time. Changes can flag existing bookings for review.</p>
        @if (original) {
          <p [class.time-text]="original.start_at">{{ title(original, data.assets) }}</p>
        } @else {
          @if (kind === 'minimums') {
            <label
              >Minimum applies to<select formControlName="dimension" (change)="c.scope.reset('')">
                <option value="asset_group_id">Group</option>
                <option value="site_id">Site</option>
                <option value="equipment_type_id">Equipment type</option>
              </select></label
            >
          }
          @if (kind === 'minimums' || kind === 'commitments') {
            <label
              >Scope<select required formControlName="scope" (change)="c.asset_id.reset('')">
                <option value="">Choose scope</option>
                @for (target of scopes(); track target.id) {
                  <option [value]="target.id">{{ target.name }}</option>
                }
              </select></label
            ><app-field-error [control]="c.scope" />
          }
          @if (kind !== 'minimums') {
            <label
              >Equipment<select formControlName="asset_id" [required]="kind !== 'commitments'">
                <option value="">
                  {{ kind === 'commitments' ? 'Any in the group' : 'Choose equipment' }}
                </option>
                @for (item of data.assets; track item.id) {
                  @if (kind !== 'commitments' || c.scope.value === item.group.id) {
                    <option [value]="item.id">{{ item.tag }} · {{ item.name }}</option>
                  }
                }
              </select></label
            ><app-field-error [control]="c.asset_id" />
          }
        }
        @if (kind === 'minimums') {
          <label
            >Minimum available<input required type="number" min="0" step="1" formControlName="min_available"
          /></label>
          <app-field-error [control]="c.min_available" message="Use a whole number from zero." />
          <label>From date<input required type="date" formControlName="from_date" /></label
          ><app-field-error [control]="c.from_date" />
          <label>Through date (optional)<input type="date" formControlName="to_date" /></label>
          <app-field-error [control]="c.to_date" message="End cannot precede the start." />
        } @else {
          <label>Start time<input required type="datetime-local" step="1" formControlName="start_at" /></label
          ><app-field-error [control]="c.start_at" />
          <label>End time<input required type="datetime-local" step="1" formControlName="end_at" /></label>
          <app-field-error [control]="c.end_at" message="End must be after start." />
          @switch (kind) {
            @case ('windows') {
              <label>Note (optional)<textarea formControlName="note" maxlength="500"></textarea></label
              ><app-field-error [control]="c.note" />
            }
            @case ('downtime') {
              <label>Reason<textarea required formControlName="reason" maxlength="500"></textarea></label
              ><app-field-error [control]="c.reason" />
            }
            @case ('commitments') {
              <label>Commitment name<input required formControlName="name" maxlength="500" /></label
              ><app-field-error [control]="c.name" />
              <label
                >Required assets<input
                  type="number"
                  required
                  min="1"
                  step="1"
                  formControlName="required_assets"
              /></label>
              <app-field-error
                [control]="c.required_assets"
                message="Use a positive whole number, or one for a named asset."
              />
            }
          }
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked()">Save planning input</button>
      </mat-dialog-actions>
    </form>
  `,
})
export class PlanningInputDialogComponent extends WorkEditor {
  private readonly api = inject(ApiClient);
  readonly data = inject<Target>(MAT_DIALOG_DATA);
  readonly title = title;
  readonly words = words;
  readonly kind = this.data.kind;
  readonly original = this.data.row();
  readonly form = this.fb.group({
    start_at: [siteInput(this.original?.start_at), siteTime],
    end_at: [siteInput(this.original?.end_at), siteTime],
    dimension: 'asset_group_id',
    scope: '',
    asset_id: this.original?.asset_id ?? '',
    from_date: this.original?.from_date ?? '',
    to_date: this.original?.to_date ?? '',
    min_available: this.fb.control<number | null>(this.original?.min_available ?? null, [
      Validators.pattern(/^\d+$/),
      Validators.max(2147483647),
    ]),
    required_assets: this.fb.control<number | null>(this.original?.required_assets ?? null, [
      Validators.pattern(/^\d+$/),
      Validators.max(2147483647),
    ]),
    note: this.original?.note ?? '',
    reason: [this.original?.reason ?? '', this.kind === 'downtime' ? required : []],
    name: [this.original?.name ?? '', this.kind === 'commitments' ? required : []],
  });
  readonly c = this.form.controls;
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  scopes() {
    const dimension = this.c.dimension.value;
    const rows = this.data.assets.map((row) =>
      dimension === 'site_id' ? row.site : dimension === 'equipment_type_id' ? row.equipment_type : row.group,
    );
    return [...new Map(rows.map((row) => [row.id, row])).values()];
  }
  save() {
    const v = this.form.getRawValue();
    if (v.end_at && v.end_at <= v.start_at) this.c.end_at.setErrors({ range: true });
    if (v.to_date && v.to_date < v.from_date) this.c.to_date.setErrors({ range: true });
    if (this.kind === 'commitments' && v.asset_id && v.required_assets !== 1)
      this.c.required_assets.setErrors({ count: true });
    if (!this.valid()) return;
    const row = this.data.row();
    const changes =
      this.kind === 'minimums'
        ? { from_date: v.from_date, to_date: v.to_date || null, min_available: v.min_available! }
        : {
            start_at: toInstant(v.start_at),
            end_at: toInstant(v.end_at),
            ...(this.kind === 'windows'
              ? { note: v.note.trim() || null }
              : this.kind === 'downtime'
                ? { reason: v.reason.trim() }
                : { name: v.name.trim(), required_assets: v.required_assets! }),
          };
    const id = this.kind;
    if (row) {
      const payload: Types['PlanningEdit'] = { ...changes, id: row.id };
      void this.commit(payload, (key) =>
        this.api.patch('/api/v1/pm/planning/{resource}', payload, { id, version: row.version, key }),
      );
    } else {
      const scope =
        id === 'minimums'
          ? { [v.dimension]: v.scope }
          : id === 'commitments'
            ? { asset_group_id: v.scope, asset_id: v.asset_id || null }
            : { asset_id: v.asset_id };
      const payload = { ...scope, ...changes } as Item;
      void this.commit(payload, (key) =>
        this.api.post('/api/v1/pm/planning/{resource}', payload, { id, key }),
      );
    }
  }
}

const inputDate = new Intl.DateTimeFormat('en-GB', { timeZone: SITE_ZONE, dateStyle: 'medium' });
function formatDate(value: string | null | undefined) {
  return value ? inputDate.format(new Date(value)) : 'Open end';
}

function formatTime(value: string) {
  const time = siteInput(value).slice(11);
  return time.endsWith(':00') ? time.slice(0, 5) : time;
}

function duration(start: string, end: string) {
  const seconds = Math.round((Date.parse(end) - Date.parse(start)) / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  return [hours && hours + ' h', minutes && minutes + ' min', seconds % 60 && seconds % 60 + ' s']
    .filter(Boolean).join(' ') || '0 min';
}

function planningPages<T>(source: () => readonly T[]) {
  const size = 5;
  const rows = computed(source);
  const requested = signal(1);
  const total = computed(() => rows().length);
  const count = computed(() => Math.ceil(total() / size));
  const current = computed(() => Math.max(1, Math.min(requested(), count())));
  const start = computed(() => (current() - 1) * size);
  const items = computed(() => rows().slice(start(), start() + size));
  const numbers = computed(() => Array.from({ length: count() }, (_, index) => index + 1));
  return { total, count, current, start, items, numbers, requested };
}

@Component({
  selector: 'app-planning-inputs',
  providers: live,
  imports: [NgTemplateOutlet, GlyphComponent, PageRefreshDirective, RouterLink, WorkStatusComponent, LoadStateComponent, BasisLabelComponent],
  templateUrl: './planning-inputs.html',
  styleUrl: './planning-inputs.css',
})
export class PlanningInputsPageComponent extends WorkPage<Record<Kind, Row[]> & { assets: Asset[] }> {
  readonly zone = SITE_ZONE;
  readonly formatDate = formatDate;
  readonly descriptionLabel = { windows: 'Note', downtime: 'Reason', commitments: 'Commitment', minimums: '' };
  readonly words = words;
  readonly kind = signal<Kind>('windows');
  readonly kinds = kinds;
  readonly versions = new ScopedQuery<Types['ForecastPage']>(planPermission);
  readonly constraints = planningPages(() => this.data()?.[this.kind()] ?? []);
  readonly usagePlans = planningPages(() => this.versions.data()?.plans ?? []);
  readonly visibleInputs = computed(() => {
    const assets = this.data()?.assets ?? [];
    return this.constraints.items().map(row => {
      const asset = row.asset_id ? assets.find(a => a.id === row.asset_id) : undefined;
      let label = asset?.name ?? targetName(row, assets) ?? 'Unknown equipment';
      if (asset && label.endsWith(' ' + asset.tag)) label = label.slice(0, -asset.tag.length).trimEnd();
      const start = row.start_at;
      const end = row.end_at;
      if (!start || !end) return { row, asset, label };
      const first = formatDate(start);
      const last = formatDate(end);
      return {
        row, asset, label,
        dates: first === last ? first : first + ' – ' + last,
        times: formatTime(start) + ' – ' + formatTime(end),
        duration: duration(start, end),
      };
    });
  });
  readonly assetId = signal('');
  readonly asset = computed(() => this.data()?.assets.find((item) => item.id === this.assetId()));
  readonly unavailable = computed(() => !this.ready() || !this.versions.data() || !!this.versions.problem());
  private readonly api = inject(ApiClient);
  private readonly service = inject(PmForecastService);
  constructor() {
    super();
    this.watch([...planningTopics, 'asset', 'usage'], async (opts) => {
      const [assets, lists] = await Promise.all([
        collect((query) => this.api.get('/api/v1/pm/assets', { ...opts, query })),
        Promise.all(
          kinds.map((id) =>
            collect((query) => this.api.get('/api/v1/pm/planning/{resource}', { ...opts, id, query })),
          ),
        ),
      ]);
      const [windows, downtime, commitments, minimums] = lists as unknown as Row[][];
      return {
        assets: assets.filter((a) => canPlan(this.session, a.group.id)),
        windows,
        downtime,
        commitments,
        minimums,
      };
    });
    this.owner.onDestroy(() => this.versions.clear());
    void this.refresh();
  }
  override async refresh(background = false) {
    const ok = await super.refresh(background);
    if (!this.data()) this.versions.clear();
    return ok && this.asset() ? this.loadPlans(background) : ok;
  }
  chooseKind(kind: Kind) {
    if (kind === this.kind()) return;
    this.kind.set(kind);
    this.constraints.requested.set(1);
  }
  edit(item?: Row) {
    const rows = this.data(),
      kind = this.kind();
    if (!rows || !this.ready()) return;
    const row = () => this.data()?.[kind].find((entry) => entry.id === item?.id);
    const data: Target = {
      kind,
      row,
      assets: rows.assets,
      permission: planPermission,
      draftId: 'planning' + kind + (item?.id ?? ''),
      refresh: () => this.refresh(),
      version: () => row()?.version ?? 0,
      available: () => this.ready() && this.session.can(planPermission) && (!item || !!row()),
    };
    this.dialog
      .open(PlanningInputDialogComponent, { data, width: '34rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed) {
          this.notice.set('Planning input saved. Check the schedule for affected bookings.');
          void this.refresh();
        }
      });
  }
  select(event: Event) {
    this.usagePlans.requested.set(1);
    this.assetId.set((event.target as HTMLSelectElement).value);
    this.versions.clear();
    if (this.asset()) void this.loadPlans();
  }
  loadPlans(background = false) {
    const id = this.asset()?.components[0]?.id;
    return id
      ? this.versions.read((signal) => this.service.versions(id, signal, background))
      : Promise.resolve(false);
  }
  usage() {
    const asset = this.asset();
    if (!asset || this.unavailable()) return;
    const data: UsagePlanData = {
      assetId: asset.id,
      groupId: asset.group.id,
      label: asset.tag,
      zone: this.versions.data()!.timezone,
      plans: computed(() => this.versions.data()?.plans ?? []),
      unavailable: this.unavailable,
      refresh: () => this.loadPlans(),
    };
    this.dialog
      .open(UsagePlanDialogComponent, { data, width: '37rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed) {
          this.notice.set('Usage plan accepted.');
          void this.refresh();
        }
      });
  }
}
