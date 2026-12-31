import { PageRefreshDirective } from "../shared/page-refresh";
import { Metric, MetricBarsComponent } from '../shared/metrics';
import { ReportActionComponent } from './reports';
import {
  Component,
  Injectable,
  computed,
  inject,
  input,
  output,
  signal,
} from "@angular/core";
import {
  FormsModule,
  ReactiveFormsModule,
  FormBuilder,
  Validators,
} from "@angular/forms";
import { RouterLink } from "@angular/router";
import { ApiClient, ProblemHandler } from "../core/api";
import { Types } from "../core/session";
import { recordLabel } from "../shared/record-label";
import {
  BasisLabelComponent,
  DataTableComponent,
  SiteDatePipe,
} from "../shared/display";
import {
  granted,
  live,
  WorkPage,
  WorkStatusComponent,
  ReadOptions,
  required,
} from "./work";

type Version = Types["CostVersion"];
type Body = Types["CostRequest"];
type Quote = Types["CostResult"];
interface Asset {
  id: string;
  tag: string;
  group_id: string;
  group_name: string;
  equipment_type_id: string;
  equipment_type: string;
}
interface Book {
  items: Version[];
  assets: Asset[];
  saved: Quote[];
}
type Basis = "recorded" | "estimated" | "assumed" | "projected";
interface Line {
  kind: string;
  basis: Basis;
  labour_min?: number | null;
  amount_minor: number | null;
  job_id?: string | null;
  shared_stop_id?: string | null;
}
interface Side {
  basis: Basis;
  lines: Line[];
  total_minor: number;
  status: string;
  missing: string[];
  downtime_min: number;
  observed_min?: number;
  projected_min?: number;
  events?: number;
  shared_stops?: string[];
}
interface Figures {
  planned: Side;
  alternative: Side;
  difference: {
    minutes: number;
    amount_minor: number | null;
    message: string | null;
  };
}
export const money = (minor: number | null | undefined) =>
  minor == null
    ? "Not available"
    : new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
      }).format(minor / 100);

@Injectable({ providedIn: "root" })
export class PmCostService {
  private readonly api = inject(ApiClient);
  async library(options: ReadOptions): Promise<Book> {
    const [sets, saved] = await Promise.all([
      this.api.get("/api/v1/pm/cost-assumptions", options),
      this.api.get("/api/v1/pm/cost-comparisons", options),
    ]);
    return {
      items: sets.items,
      assets: sets.assets as unknown as Asset[],
      saved: saved.items,
    };
  }
  save(data: Types["Assumption"], key: string) {
    return this.api.post("/api/v1/pm/cost-assumptions", data, { key });
  }
  compare(data: Body, key: string, options?: ReadOptions) {
    return this.api.post("/api/v1/pm/cost-comparisons", data, {
      key,
      ...options,
    });
  }
}

@Component({
  selector: "app-assumption-form",
  imports: [ReactiveFormsModule],
  styles: `
    .assumption-fields {
      align-items: end;
      gap: 0.6rem 0.8rem;
    }
    .assumption-fields > label { margin-block-end: 0; }
    .assumption-actions {
      gap: var(--cost-action-gap, 0.65rem);
      margin-block-start: 0.75rem;
    }
  `,
  template: `<form [formGroup]="form" (ngSubmit)="save()">
    <h2>{{ base() ? "Revise assumptions" : "New assumptions" }}</h2>
    <p>
      Enter minutes and INR minor units (paise). Blank amounts are unknown. A
      recorded zero is a known amount.
    </p>
    <div class="actions assumption-fields">
      <label
        >Name<input
          formControlName="name"
          required
          maxlength="120"
          [readOnly]="!!base()"
      /></label>
      <label
        >Equipment type<select formControlName="asset" required>
          @for (a of types(); track a.id) {
            <option [value]="a.id">
              {{ a.group_name }} · {{ a.equipment_type }}
            </option>
          }
        </select></label
      >
      <label
        >Alternative<select formControlName="alternative">
          <option value="breakdown">Breakdown</option>
          <option value="fixed_interval">Fixed interval</option>
        </select></label
      >
      @if (form.controls.alternative.value === "fixed_interval") {
        <label
          >Interval days<input
            formControlName="interval"
            type="number"
            min="1"
            required
        /></label>
      }
    </div>
    <p>
      One breakdown per parent, or fixed service from the first day and every
      interval thereafter.
    </p>
    <div class="actions assumption-fields">
      @for (f of fields; track f.id) {
        <label
          >{{ f.label
          }}<input
            [formControlName]="f.id"
            type="number"
            min="0"
            step="1"
            [required]="f.id === 'minutes'"
        /></label>
      }
    </div>
    <label
      >Reason for version<input
        formControlName="reason"
        required
        maxlength="1000"
    /></label>
    @if (form.invalid && form.touched) {
      <p role="alert">
        Check the name, equipment, reason and whole nonnegative values.
      </p>
    }
    <div class="actions assumption-actions">
      <button type="submit" class="primary" [disabled]="busy()">Save assumption version</button>
      <button type="button" (click)="cancel.emit()">Cancel</button>
    </div>
  </form>`,
})
export class AssumptionFormComponent {
  readonly assets = input.required<Asset[]>();
  readonly busy = input(false);
  readonly base = input<Version | null>(null);
  readonly submitVersion = output<Types["Assumption"]>();
  readonly cancel = output<void>();
  readonly types = computed(() =>
    this.assets().filter(
      (a, i, rows) =>
        rows.findIndex(
          (x) =>
            x.group_id === a.group_id &&
            x.equipment_type_id === a.equipment_type_id,
        ) === i,
    ),
  );
  readonly fields = [
    { id: "minutes", label: "Alternative downtime (min)" },
    { id: "hours", label: "Alternative labour (min)" },
    { id: "rate", label: "Labour per hour" },
    { id: "parts", label: "Alternative parts" },
    { id: "hourly", label: "Downtime per hour" },
    { id: "other", label: "Alternative other" },
    { id: "plannedLabour", label: "Forecast labour (min)" },
    { id: "plannedParts", label: "Forecast parts" },
    { id: "plannedOther", label: "Forecast other" },
  ];
  private readonly fb = inject(FormBuilder);
  private number(min = 0) {
    return this.fb.control<number | null>(null, [
      Validators.min(min),
      Validators.pattern(/^\d+$/),
    ]);
  }
  readonly form = this.fb.group({
    name: ["", required],
    asset: ["", Validators.required],
    reason: ["", required],
    alternative:
      this.fb.nonNullable.control<Version["alternative"]>("breakdown"),
    interval: this.number(1),
    minutes: this.number(),
    hours: this.number(),
    rate: this.number(),
    parts: this.number(),
    hourly: this.number(),
    other: this.number(),
    plannedLabour: this.number(),
    plannedParts: this.number(),
    plannedOther: this.number(),
  });
  ngOnInit() {
    const v = this.base();
    this.form.patchValue({
      asset:
        this.types().find(
          (a) =>
            !v ||
            (a.equipment_type_id === v.equipment_type_id &&
              a.group_id === v.group_id),
        )?.id ?? "",
    });
    if (v)
      this.form.patchValue({
        name: v.name,
        alternative: v.alternative,
        interval: v.interval_days ?? null,
        minutes: v.downtime_min,
        hours: v.labour_min ?? null,
        rate: v.labour_rate_minor ?? null,
        parts: v.parts_minor ?? null,
        hourly: v.hourly_downtime_minor ?? null,
        other: v.other_minor ?? null,
        plannedLabour: v.projected?.labour_min ?? null,
        plannedParts: v.projected?.parts_minor ?? null,
        plannedOther: v.projected?.other_minor ?? null,
      });
  }
  save() {
    this.form.markAllAsTouched();
    const v = this.form.getRawValue(),
      asset = this.types().find((a) => a.id === v.asset);
    if (!asset || this.form.invalid || v.minutes == null || this.busy()) return;
    this.submitVersion.emit({
      name: v.name!.trim(),
      group_id: asset.group_id,
      equipment_type_id: asset.equipment_type_id,
      reason: v.reason!.trim(),
      prior_id: this.base()?.id ?? null,
      alternative: v.alternative,
      interval_days: v.alternative === "fixed_interval" ? v.interval : null,
      currency: "INR",
      downtime_min: v.minutes,
      labour_min: v.hours,
      labour_rate_minor: v.rate,
      parts_minor: v.parts,
      hourly_downtime_minor: v.hourly,
      other_minor: v.other,
      projected: {
        labour_min: v.plannedLabour,
        parts_minor: v.plannedParts,
        other_minor: v.plannedOther,
      },
    });
  }
}

@Component({
  selector: "app-cost-breakdown",
  imports: [BasisLabelComponent, RouterLink, DataTableComponent, SiteDatePipe, MetricBarsComponent],
  template: `@if (report(); as r) {
    <section class="panel">
      <h2>
        {{ r.id ? "Saved comparison" : "Current comparison" }} ·
        {{ r.assumptions.name }} v{{ r.assumptions.version_no }}
      </h2>
      <p>
        <time [attr.datetime]="r.as_of">{{ r.as_of | siteDate }}</time> · {{ r.scope["from_date"] }} through
        {{ r.scope["to_date"] }} · {{ tags() }}
      </p>
      <p>
        {{ r.assumptions.alternative.replace("_", " ") }}
        {{
          r.assumptions.interval_days
            ? "every " + r.assumptions.interval_days + " days"
            : ""
        }}
        · {{ r.assumptions.reason }}
      </p>
      <app-basis-label basis="assumed"
        >Labour {{ fmt(r.assumptions.labour_rate_minor) }}/h · downtime
        {{ fmt(r.assumptions.hourly_downtime_minor) }}/h ·
        {{ r.assumptions.labour_min ?? "Unknown" }} labour minutes per
        alternative event</app-basis-label
      >
      <app-metric-bars label="Downtime by maintenance approach" unit="min" [values]="durationBars()" />
      <h3>Alternative minus planned</h3>
      <app-basis-label basis="estimated"
        >{{ values().difference.minutes }} min ·
        {{ fmt(values().difference.amount_minor) }}</app-basis-label
      >
      @if (values().difference.message) {
        <p class="warning">{{ values().difference.message }}</p>
      }
      @for (side of sides(); track side.label) {
        <h3>{{ side.label }} · {{ side.data.status }}</h3>
        <app-basis-label [basis]="side.data.basis"
          >{{ side.data.downtime_min }} min · {{ fmt(side.data.total_minor) }}
          {{
            side.data.missing.length ? "known subtotal" : ""
          }}</app-basis-label
        >
        @if (side.data.events) {
          <p>{{ side.data.events }} alternative events</p>
        } @else {
          <p>
            <app-basis-label basis="recorded"
              >{{ side.data.observed_min }} min</app-basis-label
            >
            ·
            <app-basis-label basis="projected"
              >{{ side.data.projected_min }} additional min</app-basis-label
            >
            · {{ side.data.shared_stops?.length }} shared stops
          </p>
        }
        @if (side.data.missing.length) {
          <p role="status">
            <app-basis-label [basis]="side.data.basis">
              Costs still needed · {{ missingCategories(side.data.missing) }}
            </app-basis-label>
          </p>
        }
        <app-data-table [label]="side.label + ' amounts'"
          ><table>
            <thead>
              <tr>
                <th>Line</th>
                <th>Source</th>
                <th>Labour min</th>
                <th>Amount · INR</th>
              </tr>
            </thead>
            <tbody>
              @for (line of side.data.lines; track $index) {
                <tr>
                  <td>{{ line.kind }}</td>
                  <td>
                    @if (line.job_id) {
                      <a [routerLink]="['/pm/jobs', line.job_id]"
                        >Open maintenance job</a
                      >
                    } @else if (line.shared_stop_id) {
                      Shared downtime · counted once
                    } @else {
                      All selected parents
                    }
                  </td>
                  <td>{{ line.labour_min ?? "—" }}</td>
                  <td>
                    <app-basis-label [basis]="line.basis">{{
                      fmt(line.amount_minor)
                    }}</app-basis-label>
                  </td>
                </tr>
              }
            </tbody>
          </table></app-data-table
        >
      }
    </section>
  }`,
})
export class CostBreakdownComponent {
  readonly report = input.required<Quote>();
  readonly assets = input.required<Asset[]>();
  readonly tags = computed(() =>
    this.assets()
      .filter((a) =>
        (this.report().scope["asset_ids"] as string[]).includes(a.id),
      )
      .map((a) => a.tag)
      .join(", "),
  );
  readonly values = computed(() => this.report().result as unknown as Figures);
  readonly durationBars = computed<Metric[]>(() => [
    { label: 'Planned (observed and projected)', value: this.values().planned.downtime_min, tone: 'info' },
    { label: 'Alternative assumption', value: this.values().alternative.downtime_min, tone: 'watch' },
  ]);
  readonly sides = computed(() => [
    { label: "Planned work", data: this.values().planned },
    { label: "Alternative", data: this.values().alternative },
  ]);
  readonly fmt = money;
  missingCategories(entries: string[]) {
    return [...new Set(entries.map((entry) => recordLabel(entry.split(" · ").at(-1) ?? entry)))].join(", ");
  }
}

@Component({
  selector: "app-costs-page",
  imports: [
    PageRefreshDirective,
    ReportActionComponent,
    FormsModule,
    WorkStatusComponent,
    AssumptionFormComponent,
    CostBreakdownComponent,
    SiteDatePipe,
  ],
  providers: live,
  styleUrl: './costs.css',
  template: `
    <header class="page-header cost-header">
      <h1>Cost impact</h1>
      <app-report-action hostPage="costs" />
      @if (editing()) {
        <button type="button" class="cost-refresh page-refresh" (click)="refresh()" [disabled]="busy()">Refresh</button>
      } @else {
        <button type="button" class="cost-refresh" appPageRefresh>Refresh</button>
      }
    </header>
    <app-work-status [page]="this" />
    @if (data(); as book) {
      @if (permitted().length && !editing()) {
        <div class="actions cost-actions">
          <button type="button" (click)="edit(null)">New assumptions</button>
          @if (chosen() && writable()) {
            <button type="button" (click)="edit(chosen())">Revise selected version</button>
          }
        </div>
      }
      @if (editing() && permitted().length) {
        <section class="panel">
          <app-assumption-form
            [assets]="permitted()"
            [base]="base()"
            [busy]="busy() || !ready()"
            (cancel)="editing.set(false)"
            (submitVersion)="save($event)"
          />
        </section>
      }
      @if (book.items.length) {
        <section class="panel">
          <h2>Compare the same parents and period</h2>
          <label class="comparison-version"
            >Assumption version<select
              [ngModel]="selected()"
              (ngModelChange)="select($event)"
            >
              <option value="">Choose assumptions</option>
              @for (v of book.items; track v.id) {
                <option [value]="v.id">
                  {{ v.name }} v{{ v.version_no }} ·
                  {{ v.alternative.replace("_", " ") }}
                </option>
              }
            </select></label
          >
          @if (chosen(); as v) {
            <fieldset class="comparison-scope">
              <legend>Parents</legend>
              <div class="comparison-assets">
                @for (a of book.assets; track a.id) {
                  @if (
                    a.group_id === v.group_id &&
                    a.equipment_type_id === v.equipment_type_id
                  ) {
                    <label
                      ><input
                        type="checkbox"
                        [checked]="ids().includes(a.id)"
                        (change)="toggle(a.id)"
                      />{{ a.tag }}</label
                    >
                  }
                }
              </div>
            </fieldset>
            <div class="comparison-controls">
              <label
                >From<input
                  type="date"
                  [(ngModel)]="start"
                  (ngModelChange)="reset()"
              /></label>
              <label
                >Through<input
                  type="date"
                  [(ngModel)]="end"
                  (ngModelChange)="reset()"
              /></label>
              <div class="actions cost-actions comparison-actions">
                <button type="button" [disabled]="!valid()" (click)="calculate(false)">
                  Calculate
                </button>
                @if (writable()) {
                  <button type="button" [disabled]="!valid()" (click)="calculate(true)">
                    Save comparison
                  </button>
                }
              </div>
            </div>
            @if (end < start) {
              <p role="alert">The end must be on or after the start.</p>
            }
          }
        </section>
      } @else {
        <p>No assumptions have been saved for your groups.</p>
      }
      @if (book.saved.length) {
        <section class="panel saved-comparisons">
          <h2>Saved comparisons</h2>
          <div class="actions cost-actions saved-comparison-actions">
            @for (saved of book.saved; track saved.id) {
              <button type="button" (click)="open(saved)" [disabled]="busy() || !ready()">
                Open {{ saved.assumptions.name }} v{{ saved.assumptions.version_no }}
                · <time [attr.datetime]="saved.as_of">{{ saved.as_of | siteDate }}</time>
              </button>
            }
          </div>
        </section>
      }
      @if (report(); as r) {
        <app-cost-breakdown [report]="r" [assets]="book.assets" />
      }
    }
    @if (error()) {
      <p role="alert">{{ error() }}</p>
    }`,
})
export class CostsPageComponent extends WorkPage<Book> {
  private readonly api = inject(PmCostService);
  private readonly problems = inject(ProblemHandler);
  readonly selected = signal("");
  readonly ids = signal<string[]>([]);
  readonly editing = signal(false);
  readonly base = signal<Version | null>(null);
  readonly busy = signal(false);
  readonly error = signal("");
  readonly report = signal<Quote | null>(null);
  readonly permitted = computed(
    () =>
      this.data()?.assets.filter((a) =>
        granted(this.session, "pm.cost.adjust", a.group_id),
      ) ?? [],
  );
  readonly chosen = computed(
    () => this.data()?.items.find((v) => v.id === this.selected()) ?? null,
  );
  readonly writable = computed(() =>
    this.can("pm.cost.adjust", this.chosen()?.group_id ?? ""),
  );
  start = "2026-06-01";
  end = "2026-06-30";
  private current?: Body;
  private retry?: { input: string; key: string };
  constructor() {
    super();
    this.watch(
      [
        "job",
        "booking",
        "cost_assumption",
        "cost_comparison",
        "outcome",
        "shared_stop",
      ],
      async (options) => {
        const library = await this.api.library(options);
        const query = this.current;
        if (query) {
          const result = await this.api.compare(
            query,
            crypto.randomUUID(),
            options,
          );
          if (!options.signal.aborted && query === this.current)
            this.report.set(result);
        }
        return library;
      },
    );
    void this.refresh();
  }
  edit(version: Version | null) {
    this.base.set(version);
    this.editing.set(true);
    this.error.set("");
  }
  select(id: string) {
    this.selected.set(id);
    this.ids.set([]);
    this.reset();
  }
  reset() {
    this.current = undefined;
    this.report.set(null);
    this.error.set("");
  }
  open(saved: Quote) {
    if (this.busy() || !this.ready()) return;
    this.select(saved.assumptions.id);
    this.ids.set([...(saved.scope["asset_ids"] as string[])]);
    this.start = String(saved.scope["from_date"]);
    this.end = String(saved.scope["to_date"]);
    this.report.set(saved);
  }
  toggle(id: string) {
    this.ids.update((ids) =>
      ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id],
    );
    this.reset();
  }
  valid() {
    return (
      !!this.start &&
      !!this.end &&
      this.start <= this.end &&
      this.ids().length > 0 &&
      !this.busy() &&
      this.ready()
    );
  }
  key(body: unknown) {
    const input = JSON.stringify(body);
    if (this.retry?.input !== input)
      this.retry = { input, key: crypto.randomUUID() };
    return this.retry.key;
  }
  async save(body: Types["Assumption"]) {
    if (this.busy() || !this.can("pm.cost.adjust", body.group_id)) return;
    this.busy.set(true);
    this.error.set("");
    try {
      const saved = await this.api.save(body, this.key(body));
      this.retry = undefined;
      this.editing.set(false);
      await this.refresh();
      this.select(saved.id);
    } catch (e) {
      const p = this.problems.parse(e);
      this.error.set(
        p.status === 409
          ? "Version changed. Review the latest assumptions before revising."
          : p.title,
      );
      if (p.status === 409) await this.refresh();
    } finally {
      this.busy.set(false);
    }
  }
  async calculate(save: boolean) {
    if (!this.valid() || !this.chosen() || (save && !this.writable())) return;
    const body = {
      asset_ids: this.ids(),
      from_date: this.start,
      to_date: this.end,
      assumption_set_id: this.selected(),
      save,
    };
    this.busy.set(true);
    this.error.set("");
    this.current = undefined;
    try {
      const report = await this.api.compare(body, this.key(body));
      this.retry = undefined;
      if (
        body.asset_ids === this.ids() &&
        body.from_date === this.start &&
        body.to_date === this.end &&
        body.assumption_set_id === this.selected()
      ) {
        this.report.set(report);
        if (!save) this.current = body;
      }
      if (save) await this.refresh();
    } catch (e) {
      this.error.set(this.problems.parse(e).title);
    } finally {
      this.busy.set(false);
    }
  }
}
