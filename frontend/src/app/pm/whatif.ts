import { PageRefreshDirective } from "../shared/page-refresh";
import { DecimalPipe, NgTemplateOutlet } from "@angular/common";
import {
  afterNextRender,
  Component,
  computed,
  inject,
  Injectable,
  Injector,
  input,
  signal,
} from "@angular/core";
import { ReactiveFormsModule, Validators } from "@angular/forms";
import { MAT_DIALOG_DATA, MatDialogModule } from "@angular/material/dialog";
import { MatSelectModule } from "@angular/material/select";
import { RouterLink } from "@angular/router";
import { takeUntilDestroyed } from "@angular/core/rxjs-interop";
import { ApiClient, HealthStore, ProblemHandler } from "../core/api";
import { Types } from "../core/session";
import {
  BasisLabelComponent,
  DataTableComponent,
  DurationPipe,
  FieldErrorComponent,
  MoneyPipe,
  SiteDatePipe,
} from "../shared/display";
import { decide } from "../shared/dialog";
import { confirmPermission } from "./job-service";
import { planningTopics, resourceTopics } from "./schedule-service";
import {
  EditStatusComponent,
  EditTarget,
  live,
  ReadOptions,
  required,
  siteInput,
  siteTime,
  toInstant,
  WorkEditor,
  WorkPage,
  WorkStatusComponent,
} from "./work";

type Option = Types["OptionView"];
type Change = Types["PlanInput"]["changes"][number];
type Commitment = Extract<Change, { kind: "commitment" }>;
type Group = Types["PlanningGroup"];
type Library = Types["OptionPage"];
const permission = "pm.plan.edit";

@Injectable({ providedIn: "root" })
export class PmPlanService {
  private readonly api = inject(ApiClient);
  async list(opts: ReadOptions) {
    const library = await this.api.get("/api/v1/pm/plan-options", opts);
    while (library.next_cursor) {
      const page = await this.api.get("/api/v1/pm/plan-options", {
        ...opts,
        query: { cursor: library.next_cursor },
      });
      library.items.push(...page.items);
      library.next_cursor = page.next_cursor;
    }
    return library;
  }
  save(input: Types["PlanInput"], key: string, option?: Option) {
    if (!option)
      return this.api.post("/api/v1/pm/plan-options", input, { key });
    const { name, from_date, to_date, assumption_ids, changes } = input;
    return this.api.patch(
      "/api/v1/pm/plan-options/{id}",
      { name, from_date, to_date, assumption_ids, changes },
      { key, id: option.id, version: option.version },
    );
  }
  evaluate({ id, version }: Option, key: string) {
    return this.api.post(
      "/api/v1/pm/plan-options/{id}/evaluate",
      {},
      { id, version, key },
    );
  }
  apply(
    { id, version }: Option,
    key: string,
    approved_job_ids: string[],
    reason: string,
  ) {
    return this.api.post(
      "/api/v1/pm/plan-options/{id}/apply",
      { approved_job_ids, reason },
      { id, version, key },
    );
  }
}

// Plan dates are calendar days. Keep the same dates in every browser time zone.
const planDates = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

function planPeriod({ from_date, to_date }: Pick<Option, "from_date" | "to_date">) {
  return planDates.formatRange(new Date(from_date), new Date(to_date));
}

export function explain(
  change: Change,
  group: Group | undefined,
  skills: Types["Choice"][],
) {
  const clock = new SiteDatePipe();
  switch (change.kind) {
    case "job_date": {
      const job = group?.jobs.find((j) => j.id === change.job_id);
      return (
        "Move " +
        (job?.label ?? "maintenance job") +
        " to " +
        (job?.windows.find((w) => w.id === change.candidate_id)?.label ??
          "the proposed service window")
      );
    }
    case "minimum":
      return `Minimum ${change.min_available} ${change.min_available === 1 ? "asset" : "assets"} · ${planPeriod(change)}`;
    case "crew":
      return (
        (group?.sites.find((s) => s.id === change.site_id)?.label ??
          "Site unavailable") +
        " · " +
        (skills.find((s) => s.id === change.skill_id)?.label ??
          "Skill unavailable") +
        " · " +
        change.capacity_min +
        " min · " +
        planDates.format(new Date(change.capacity_date))
      );
    case "commitment":
      return (
        change.name +
        " · " +
        (group?.assets.find((a) => a.id === change.asset_id)?.label ??
          change.required_assets + " assets") +
        " · " +
        clock.transform(change.start_at) +
        " to " +
        clock.transform(change.end_at)
      );
  }
}

interface Editor extends EditTarget {
  option?: Option;
  library: () => Library | null;
}

@Component({
  selector: "app-change-editor",
  imports: [
    MatDialogModule,
    MatSelectModule,
    ReactiveFormsModule,
    EditStatusComponent,
    FieldErrorComponent,
    BasisLabelComponent,
    SiteDatePipe,
  ],
  template: ` <form [formGroup]="form" (ngSubmit)="save()">
    <h2 mat-dialog-title>
      {{ data.option ? "Edit option" : "Create option" }}
    </h2>
    <mat-dialog-content>
      <app-edit-status [editor]="this" [reviewable]="false"
        >Reopen this option to use the latest version.</app-edit-status
      >
      @for (issue of problem()?.errors ?? []; track $index) {
        <p class="field-error">{{ issue.message }}</p>
      }
      <label
        >Option name<input formControlName="name" required maxlength="500"
      /></label>
      <app-field-error [control]="c.name" message="Enter an option name." />
      <label
        >Equipment group
        @if (data.option || c.changes.value.length) {
          <strong>{{ group()?.label }}</strong>
        } @else {
          <select
            formControlName="asset_group_id"
            required
            (change)="clearScope()"
          >
            @for (g of data.library()?.groups; track g.id) {
              <option [value]="g.id">{{ g.label }}</option>
            }
          </select>
        }
      </label>
      <div class="actions">
        <label
          >From<input formControlName="from_date" type="date" required
        /></label>
        <label
          >Through<input formControlName="to_date" type="date" required
        /></label>
      </div>
      <app-field-error
        [control]="c.to_date"
        message="Select a valid period of up to 366 days."
      />
      @if (group()?.assumptions?.length) {
        <div class="select-field">
          <app-basis-label id="option-assumptions" basis="assumed">
            Cost assumptions · at most one version per equipment type
          </app-basis-label>
          <mat-select formControlName="assumption_ids" multiple disableOptionCentering
            aria-labelledby="option-assumptions" placeholder="Choose assumptions">
            @for (a of group()?.assumptions; track a.id) {
              <mat-option [value]="a.id">{{ a.label }}</mat-option>
            }
          </mat-select>
        </div>
      }
      <h3>Proposed changes</h3>
      @for (ch of c.changes.value; track $index) {
        <div class="line">
          <span [class.time-text]="ch.kind === 'commitment'">{{ describe(ch) }}</span>
          <div class="actions">
            @if (ch.kind === "commitment") {
              <button type="button" (click)="editCommitment($index, ch)">Edit commitment</button>
            }
            <button type="button" (click)="remove($index)">Remove</button>
          </div>
        </div>
        @if (ch.kind === "commitment" && commitmentPeriodProblem(ch); as issue) {
          <p class="field-error">{{ issue }}</p>
        }
      } @empty {
        <p>
          Complete a change to save this option. Use Add change to include more than one.
        </p>
      }
      <app-field-error
        [control]="c.changes"
        message="Add one or more changes."
      />
      <label
        >Change type
        <select [formControl]="kind" (change)="changeKind()">
          <option value="job_date" [disabled]="!movableJobs().length">Job date</option>
          <option value="minimum">Minimum available</option>
          <option value="commitment">Equipment commitment</option>
          <option value="crew">Crew capacity</option>
        </select>
      </label>
      @if (group() && !movableJobs().length) {
        <p>No booked jobs with a different window in this group. Choose another change type.</p>
      }
      @switch (kind.value) {
        @case ("job_date") {
          <div [formGroup]="move">
            <label
              >Booked job<select
                formControlName="job_id"
                (change)="move.controls.candidate_id.reset()"
                required
              >
                <option value="">Choose a job</option>
                @for (j of movableJobs(); track j.id) {
                  <option [value]="j.id">
                    {{ j.label }} · {{ j.start_at | siteDate }}
                  </option>
                }
              </select></label
            >
            <label
              >Proposed window<select formControlName="candidate_id" required>
                <option value="">Choose a window</option>
                @for (w of job()?.windows; track w.id) {
                  <option [value]="w.id">{{ w.label }}</option>
                }
              </select></label
            >
          </div>
        }
        @case ("minimum") {
          <div [formGroup]="minimum">
            <label
              >Minimum from<input formControlName="from_date" type="date" required
            /></label>
            <label
              >Minimum through<input formControlName="to_date" type="date" required
            /></label>
            <label
              >Minimum assets<input
                formControlName="min_available"
                type="number"
                min="0"
                required
            /></label>
          </div>
        }
        @case ("commitment") {
          <div [formGroup]="commitment">
            <label
              >Commitment<select formControlName="commitment_id">
                <option value="">New commitment</option>
                @for (a of group()?.commitments; track a.id) {
                  <option [value]="a.id">{{ a.label }}</option>
                }
              </select></label
            >
            <label
              >Name<input formControlName="name" required maxlength="500"
            /></label>
            <label
              >Equipment<select formControlName="asset_id">
                <option value="">Any equipment in group</option>
                @for (a of group()?.assets; track a.id) {
                  <option [value]="a.id">{{ a.label }}</option>
                }
              </select></label
            >
            <label
              >Required assets<input
                formControlName="required_assets"
                type="number"
                min="1"
                required
            /></label>
            <label
              >Start · IST<input
                formControlName="start_at"
                type="datetime-local"
                step="1"
                required
            /></label>
            <label
              >End · IST<input
                formControlName="end_at"
                type="datetime-local"
                step="1"
                required
                [attr.aria-invalid]="commitmentError() ? 'true' : null"
                [attr.aria-describedby]="commitmentError() ? 'commitment-period-error' : null"
            /></label>
            @if (commitmentError()) {
              <p id="commitment-period-error" class="field-error" role="alert">{{ commitmentError() }}</p>
            }
          </div>
        }
        @case ("crew") {
          <div [formGroup]="crew">
            <label
              >Site<select formControlName="site_id" required>
                <option value="">Choose a site</option>
                @for (s of group()?.sites; track s.id) {
                  <option [value]="s.id">{{ s.label }}</option>
                }
              </select></label
            >
            <label
              >Skill<select formControlName="skill_id" required>
                <option value="">Choose a skill</option>
                @for (s of data.library()?.skills; track s.id) {
                  <option [value]="s.id">{{ s.label }}</option>
                }
              </select></label
            >
            <label
              >Date<input formControlName="capacity_date" type="date" required
            /></label>
            <label
              >Available minutes<input
                formControlName="capacity_min"
                type="number"
                min="0"
                required
            /></label>
          </div>
        }
      }
      @if (message()) {
        <p class="notice" role="alert">{{ message() }}</p>
      }
      <div class="actions">
        <button type="button" (click)="add()">{{ editingCommitment() === null ? 'Add change' : 'Update change' }}</button>
        @if (editingCommitment() !== null) {
          <button type="button" (click)="cancelCommitmentEdit()">Cancel edit</button>
        }
      </div>
    </mat-dialog-content>
    <mat-dialog-actions>
      <button type="button" mat-dialog-close [disabled]="busy()">Cancel</button>
      <button class="primary" [disabled]="blocked()">Save option</button>
    </mat-dialog-actions>
  </form>`,
})
export class ChangeEditorComponent extends WorkEditor {
  readonly data = inject<Editor>(MAT_DIALOG_DATA);
  private readonly service = inject(PmPlanService);
  private readonly injector = inject(Injector);
  private readonly today = siteInput(
    inject(HealthStore).status()?.synthetic_at,
  ).slice(0, 10);
  readonly form = this.fb.group({
    name: [this.data.option?.name ?? "", required],
    asset_group_id: [
      this.data.option?.asset_group_id ??
        this.data.library()?.groups[0]?.id ??
        "",
      required,
    ],
    from_date: [this.data.option?.from_date ?? this.today, required],
    to_date: [this.data.option?.to_date ?? this.today, required],
    changes: this.fb.control<Change[]>(
      this.data.option?.changes ?? [],
      Validators.required,
    ),
    assumption_ids: this.fb.control<string[]>(
      this.data.option?.assumption_ids ?? [],
    ),
  });
  readonly c = this.form.controls;
  readonly kind = this.fb.control<Change["kind"]>("job_date");
  readonly move = this.fb.group({
    job_id: ["", required],
    candidate_id: ["", required],
  });
  readonly minimum = this.fb.group({
    from_date: ["", required],
    to_date: ["", required],
    min_available: this.fb.control<number | null>(null, [Validators.required, Validators.min(0)]),
  });
  readonly crew = this.fb.group({
    site_id: ["", required],
    skill_id: ["", required],
    capacity_date: ["", required],
    capacity_min: [0, [Validators.required, Validators.min(0)]],
  });
  readonly commitment = this.fb.group({
    commitment_id: "",
    asset_id: "",
    name: ["", required],
    required_assets: [1, [Validators.required, Validators.min(1)]],
    start_at: ["", [Validators.required, siteTime]],
    end_at: ["", [Validators.required, siteTime]],
  });
  readonly message = signal("");
  readonly commitmentError = signal("");
  readonly editingCommitment = signal<number | null>(null);
  constructor() {
    super();
    this.track(this.data, this.form);
    if (!this.movableJobs().length) this.kind.setValue("minimum");
    this.syncMinimumPeriod();
    for (const date of [this.c.from_date, this.c.to_date]) {
      date.valueChanges.pipe(takeUntilDestroyed(this.owner)).subscribe(() => {
        this.syncMinimumPeriod();
        this.commitmentError.set("");
      });
    }
    this.commitment.valueChanges.pipe(takeUntilDestroyed(this.owner)).subscribe(() => this.commitmentError.set(""));
  }
  group() {
    return this.data
      .library()
      ?.groups.find((g) => g.id === this.c.asset_group_id.value);
  }
  job() {
    return this.movableJobs().find(
      (j) => j.id === this.move.controls.job_id.value,
    );
  }
  movableJobs() {
    return this.group()?.jobs.filter((job) => job.windows.length) ?? [];
  }
  private syncMinimumPeriod() {
    const { from_date: from, to_date: to } = this.minimum.controls;
    if (!from.dirty) from.setValue(this.c.from_date.value);
    if (!to.dirty) to.setValue(this.c.to_date.value);
  }
  clearScope() {
    this.move.reset();
    this.crew.reset();
    this.commitment.reset();
    this.c.assumption_ids.setValue([]);
    if (this.kind.value === "job_date" && !this.movableJobs().length) this.kind.setValue("minimum");
    this.message.set("");
  }
  describe(item: Change) {
    return explain(item, this.group(), this.data.library()?.skills ?? []);
  }
  commitmentPeriodProblem(change: Commitment) {
    const end = Date.parse(change.end_at);
    if (end <= Date.parse(change.start_at)) return "Commitment end must be after its start.";
    const from = this.c.from_date.value;
    const to = this.c.to_date.value;
    const firstDay = siteInput(change.start_at).slice(0, 10);
    const lastDay = siteInput(new Date(end - 1).toISOString()).slice(0, 10);
    if ((from && firstDay < from) || (to && lastDay > to)) {
      return "Commitment dates must be within the option’s From and Through dates.";
    }
    return "";
  }
  private focusCommitmentEnd() {
    this.host.nativeElement.querySelector<HTMLInputElement>('input[formcontrolname="end_at"]')?.focus();
  }
  editCommitment(index: number, change: Commitment) {
    this.kind.setValue("commitment");
    this.commitment.reset({
      commitment_id: change.commitment_id ?? "",
      asset_id: change.asset_id ?? "",
      name: change.name,
      start_at: siteInput(change.start_at),
      end_at: siteInput(change.end_at),
      required_assets: change.required_assets,
    });
    this.editingCommitment.set(index);
    this.message.set("");
    this.problem.set(null);
    afterNextRender(() => this.focusCommitmentEnd(), { injector: this.injector });
  }
  cancelCommitmentEdit() {
    this.editingCommitment.set(null);
    this.commitment.reset();
  }
  changeKind() {
    if (this.editingCommitment() !== null) this.cancelCommitmentEdit();
    this.message.set("");
  }
  remove(i: number) {
    this.c.changes.setValue(this.c.changes.value.filter((_, n) => n !== i));
    const editing = this.editingCommitment();
    if (editing === i) this.cancelCommitmentEdit();
    else if (editing !== null && editing > i) this.editingCommitment.set(editing - 1);
    this.problem.set(null);
  }
  private incomplete(message: string) {
    this.message.set(message);
    return false;
  }
  add(): boolean {
    let change: Change;
    if (!this.group()) return this.incomplete("Choose an equipment group first.");
    this.message.set("");
    switch (this.kind.value) {
      case "job_date": {
        const move = this.move.getRawValue();
        if (!this.job()?.windows.some((window) => window.id === move.candidate_id)) {
          return this.incomplete("Choose a booked job and a proposed window.");
        }
        change = { kind: "job_date", ...move };
        this.move.reset();
        break;
      }
      case "minimum": {
        const minimum = this.minimum.getRawValue();
        if (this.minimum.invalid || minimum.min_available === null || !Number.isInteger(minimum.min_available)) {
          return this.incomplete("Enter the minimum asset count and its dates.");
        }
        if (minimum.from_date < this.c.from_date.value || minimum.to_date > this.c.to_date.value ||
            minimum.from_date > minimum.to_date) {
          return this.incomplete("Choose minimum dates within the option period.");
        }
        change = { kind: "minimum", ...minimum, min_available: minimum.min_available };
        this.minimum.reset();
        this.syncMinimumPeriod();
        break;
      }
      case "crew":
        if (this.crew.invalid) return this.incomplete("Choose a site, skill, date and available minutes.");
        change = { kind: "crew", ...this.crew.getRawValue() };
        this.crew.reset();
        break;
      case "commitment": {
        if (this.commitment.invalid) return this.incomplete("Enter the commitment name, asset count and times.");
        const v = this.commitment.getRawValue();
        change = {
          kind: "commitment",
          ...v,
          commitment_id: v.commitment_id || null,
          asset_id: v.asset_id || null,
          start_at: toInstant(v.start_at),
          end_at: toInstant(v.end_at),
        };
        const issue = this.commitmentPeriodProblem(change);
        this.commitmentError.set(issue);
        if (issue) {
          this.focusCommitmentEnd();
          return false;
        }
        this.commitment.reset();
      }
    }
    const editing = this.editingCommitment();
    const changes = this.c.changes.value;
    this.c.changes.setValue(editing === null
      ? [...changes, change]
      : changes.map((item, index) => index === editing ? change : item));
    this.editingCommitment.set(null);
    this.problem.set(null);
    return true;
  }
  save() {
    const { from_date, to_date } = this.form.getRawValue();
    const n = Date.parse(to_date) - Date.parse(from_date);
    if (n < 0 || n >= 366 * 86400000) this.c.to_date.setErrors({ range: true });
    if (this.blocked() || this.c.name.invalid || this.c.asset_group_id.invalid ||
        this.c.from_date.invalid || this.c.to_date.invalid) {
      this.valid();
      return;
    }
    if ((this.editingCommitment() !== null || !this.c.changes.value.length) && !this.add()) return;
    if (!this.valid()) return;
    const v = this.form.getRawValue();
    for (const [index, change] of v.changes.entries()) {
      if (change.kind !== "commitment") continue;
      const issue = this.commitmentPeriodProblem(change);
      if (issue) {
        this.editCommitment(index, change);
        this.commitmentError.set(issue);
        return;
      }
    }
    void this.commit(v, (key) => this.service.save(v, key, this.data.option));
  }
}

const costCategories = new Map([
  ["labour", "Labour"],
  ["parts", "Parts"],
  ["downtime", "Downtime"],
  ["other", "Other costs"],
]);

function lowestAvailability(side: Types["PlanSide"]) {
  return side.days.length ? Math.min(...side.days.map(day => day.available)) : null;
}

export function planBars({ approved, proposed }: Types["Comparison"]) {
  const widths = (a: number | null, b: number | null) => {
    if (a == null || b == null || a < 0 || b < 0) return null;
    const max = Math.max(a, b);
    return max ? [100 * a / max, 100 * b / max] : [0, 0];
  };
  const available = [lowestAvailability(approved), lowestAvailability(proposed)];
  return {
    available,
    readiness: widths(available[0], available[1]),
    duration: widths(approved.downtime_min, proposed.downtime_min),
    amount: approved.currency === proposed.currency && !approved.missing.length && !proposed.missing.length
      ? widths(approved.cost_minor, proposed.cost_minor) : null,
  };
}

export function planImpact({approved,proposed}: Types["Comparison"], fleetSize:number) {
  const matching = approved.days.length > 0 && approved.days.length===proposed.days.length &&
    approved.days.every((day,i)=>day.date===proposed.days[i].date);
  const availability = (side:Types["PlanSide"]) => {
    if (!matching || !Number.isInteger(fleetSize) || fleetSize<=0 ||
        side.days.some(d=>!Number.isInteger(d.available)||d.available<0||d.available>fleetSize)) return null;
    return 100*side.days.reduce((sum,d)=>sum+d.available,0)/(side.days.length*fleetSize);
  };
  const a=availability(approved), b=availability(proposed);
  const rates=a!=null && b!=null ? [a,b] : null;
  const saving=approved.cost_minor!=null && proposed.cost_minor!=null &&
    approved.currency===proposed.currency && !approved.missing.length && !proposed.missing.length
    ? approved.cost_minor-proposed.cost_minor : null;
  return {
    rates,
    points:rates ? rates[1]-rates[0] : null,
    minutes:approved.downtime_min-proposed.downtime_min,
    saving,
    percent:saving!=null && approved.cost_minor!=null && approved.cost_minor>0
      ? Math.abs(saving)*100/approved.cost_minor : null,
  };
}

@Component({
  selector: "app-plan-comparison",
  imports: [BasisLabelComponent, DataTableComponent, DurationPipe, SiteDatePipe, MoneyPipe, DecimalPipe],
  templateUrl: './plan-comparison.html',
  styleUrl: './plan-comparison.css',
})
export class PlanComparisonComponent {
  readonly fleetSize=input(0);
  readonly stale=input(false);
  readonly magnitude=Math.abs;
  readonly impact=computed(()=>planImpact(this.result(),this.fleetSize()));
  readonly result = input.required<Types["Comparison"]>();
  readonly bars = computed(() => planBars(this.result()));
  readonly sides = computed(() => [
    { label: "Approved plan", side: this.result().approved },
    { label: "Proposed plan", side: this.result().proposed },
  ]);
  readonly missingCosts = computed(() => {
    const missing = this.sides().flatMap(({ side }) => side.missing.map((entry) => {
      const category = entry.split("·").at(-1)?.trim().toLowerCase() ?? "";
      return costCategories.get(category) ?? "Additional costs";
    }));
    return [...new Set(missing)].sort();
  });
  readonly hasWorkDetails = computed(() => this.sides().some(({ side }) =>
    side.jobs.length || side.shortfall_days.length || side.late_jobs.length ||
    side.observed_min || this.showSubtotal(side),
  ));

  private count(value: number, hasUnknown: boolean) {
    if (!hasUnknown) return value;
    return value ? `${value} known` : "Unknown";
  }

  shortfallDays(side: Types["PlanSide"]) {
    return this.count(side.shortfall_days.length, side.days.some((day) => day.shortfall === null));
  }

  lateJobs(side: Types["PlanSide"]) {
    return this.count(side.late_jobs.length, side.jobs.some((job) => job.late === null));
  }

  showSubtotal(side: Types["PlanSide"]) {
    return side.cost_minor === null && side.missing.length > 0 &&
      (side.subtotal_minor !== 0 || side.cost_lines?.some((line) => typeof line["amount_minor"] === "number"));
  }
}

@Component({
  selector: "app-what-if",
  providers: live,
  styleUrl: "./whatif.css",
  imports: [
    NgTemplateOutlet,
    PageRefreshDirective,
    RouterLink,
    WorkStatusComponent,
    PlanComparisonComponent,
    BasisLabelComponent,
    SiteDatePipe,
  ],
  template: `
    <header class="page-header">
      <h1>What-if planning</h1>
      <div class="page-header-actions">
        <button
          class="primary"
          (click)="edit()"
          [disabled]="!ready() || !data()?.groups?.length || busy()"
        >
          New option
        </button>
        <button type="button" appPageRefresh>Refresh</button>
      </div>
    </header>
    <div [class.option-navigation]="selected()">
      @if (selected()) {
        <a class="back-link" routerLink="/pm/what-if">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12H4m7-7-7 7 7 7" /></svg>
          Back to options
        </a>
      }
      <app-work-status [page]="this" />
    </div>

    <ng-template #optionSummary let-option let-index="index">
      <svg class="option-icon" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M3 3h6v6H3zM15 3h6v6h-6zM15 15h6v6h-6zM9 6h6M6 9v6a3 3 0 0 0 3 3h6" />
      </svg>
      <div class="option-body">
        <div class="option-title">
          @if (selected()) {
            <h2 id="option-name">{{ option.name }}</h2>
          } @else {
            <a
              routerLink="/pm/what-if"
              [queryParams]="{ option: option.id }"
              [attr.aria-describedby]="'option-status-' + index + ' option-details-' + index"
            >{{ option.name }}</a>
          }
          <span
            class="option-status"
            [id]="'option-status-' + index"
            [attr.data-status]="option.status"
          >{{ status(option) }}</span>
        </div>
        <div class="option-details" [id]="'option-details-' + index">
          @if (group(option); as equipment) {
            <span>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="m12 3 10 5-10 5L2 8zM2 12.5l10 5 10-5M2 17l10 5 10-5" />
              </svg>
              {{ equipment.label }}
            </span>
          }
          <span>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7 3v4m10-4v4M3 10h18" />
            </svg>
            {{ period(option) }}
          </span>
          @if (selected()) {
            <span>Version {{ option.version }}</span>
            @if (option.evaluated_at) {
              <span>
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" />
                </svg>
                Evaluated <time [attr.datetime]="option.evaluated_at">{{ option.evaluated_at | siteDate }}</time>
              </span>
            }
          }
        </div>
      </div>
    </ng-template>

    @if (data(); as list) {
      @if (selected(); as option) {
        <section class="panel option-overview" aria-labelledby="option-name">
          <header class="option-header">
            <div class="option-summary">
              <ng-container
                [ngTemplateOutlet]="optionSummary"
                [ngTemplateOutletContext]="{ $implicit: option, index: 'current' }"
              />
            </div>
            @if (option.status !== "applied") {
              <div class="actions">
                <button [disabled]="busy() || !canEdit(option)" (click)="edit(option)">
                  Edit option
                </button>
                <button
                  class="primary"
                  [disabled]="busy() || !canEdit(option)"
                  (click)="run(option, false)"
                >
                  Evaluate
                </button>
                @if (moves(option).length) {
                  <button [disabled]="busy() || !canApply(option)" (click)="run(option, true)">
                    Apply job dates
                  </button>
                }
              </div>
            }
          </header>
          @if (option.status === "out_of_date") {
            <p class="option-warning" role="alert">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 3 2 21h20L12 3Zm0 6v5m0 3v.1" />
              </svg>
              @if (moves(option).length) {
                Evaluate again before applying job dates.
              } @else {
                Evaluate again to update the comparison.
              }
            </p>
          }
          <div class="option-changes">
            <h3>Proposed changes</h3>
            <ul role="list">
              @for (change of option.changes; track $index) {
                <li>
                  <app-basis-label [basis]="change.kind === 'job_date' ? 'projected' : 'assumed'">
                    <span [class.time-text]="change.kind === 'commitment'">{{ describe(change, option) }}</span>
                  </app-basis-label>
                </li>
              }
            </ul>
          </div>
          <p class="option-guidance">
            Only job dates can be applied. Use
            <a routerLink="/pm/planning-inputs">planning inputs</a> for minimums
            and commitments, or <a routerLink="/pm/resources">resources</a> for crew.
          </p>
        </section>
        @if (option.result) {
          <app-plan-comparison [result]="option.result" [fleetSize]="group(option)?.assets?.length ?? 0"
            [stale]="option.status==='out_of_date'" />
        }
      } @else {
        <section class="panel saved-options" aria-labelledby="saved-title">
          <h2 id="saved-title">
            Saved options
            <span aria-hidden="true">{{ list.items.length }}</span>
          </h2>
          @if (list.items.length) {
            <ul role="list">
              @for (option of list.items; track option.id) {
                <li class="option-row">
                  <ng-container
                    [ngTemplateOutlet]="optionSummary"
                    [ngTemplateOutletContext]="{ $implicit: option, index: $index }"
                  />
                  <svg class="option-arrow" viewBox="0 0 24 24" aria-hidden="true">
                    <path d="m9 5 7 7-7 7" />
                  </svg>
                </li>
              }
            </ul>
          } @else {
            <p>
              Create a scenario to compare dates and assumptions without changing
              the approved schedule.
            </p>
          }
        </section>
      }
    }
  `,
})
export class WhatIfPageComponent extends WorkPage<Library> {
  private readonly service = inject(PmPlanService);
  private readonly errors = inject(ProblemHandler);
  readonly busy = signal(false);
  readonly selectedId = signal("");
  readonly selected = computed(() =>
    this.data()?.items.find((i) => i.id === this.selectedId()),
  );
  private retry?: { body: string; key: string };
  constructor() {
    super();
    this.watch(
      [
        "plan_option",
        "booking",
        "job",
        "forecast",
        "availability",
        "cost_assumption",
        "asset",
        "alert",
        "recommendation",
        "component",
        "condition",
        ...planningTopics,
        ...resourceTopics,
      ],
      (opts) => this.service.list(opts),
    );
    this.route.queryParamMap
      .pipe(takeUntilDestroyed())
      .subscribe((p) => this.selectedId.set(p.get("option") ?? ""));
    void this.refresh();
  }
  status(option: Option) {
    return {
      draft: "Draft",
      evaluated: "Evaluated",
      out_of_date: "Out of date",
      applied: "Applied",
    }[option.status];
  }
  readonly period = planPeriod;
  group(option: Option) {
    return this.data()?.groups.find((g) => g.id === option.asset_group_id);
  }
  describe(change: Change, option: Option) {
    return explain(change, this.group(option), this.data()?.skills ?? []);
  }
  moves(option: Option) {
    return option.changes.filter((m) => m.kind === "job_date");
  }
  canEdit(o: Option) {
    return this.can(permission, o.asset_group_id);
  }
  canApply(o: Option) {
    return (
      this.can(confirmPermission, o.asset_group_id) &&
      o.status === "evaluated" &&
      !!this.moves(o).length
    );
  }
  edit(option?: Option) {
    const data: Editor = {
      option,
      library: () => {
        const library = this.data();
        if (!library) return null;
        const grants = this.session.current()?.scopes[permission] ?? [];
        return {
          ...library,
          groups: library.groups.filter((g) => grants.includes(g.id)),
        };
      },
      permission,
      draftId: "option" + (option?.id ?? ""),
      available: () => this.ready() && (!option || this.canEdit(option)),
      version: () =>
        option
          ? this.data()?.items.find((i) => i.id === option.id)?.version
          : 0,
      refresh: () => this.refresh(),
    };
    this.dialog
      .open<ChangeEditorComponent, Editor, Option>(ChangeEditorComponent, {
        data,
        width: "42rem",
      })
      .afterClosed()
      .subscribe(async (saved) => {
        if (!saved || this.owner.destroyed) return;
        this.notice.set("Option saved. Evaluate it to compare plans.");
        await this.router.navigate([], {
          relativeTo: this.route,
          queryParams: { option: saved.id },
        });
        await this.refresh();
      });
  }
  async run(option: Option, apply: boolean) {
    if (this.busy() || !(apply ? this.canApply(option) : this.canEdit(option)))
      return;
    const jobs = this.moves(option).map((m) => m.job_id);
    let reason = "";
    if (apply) {
      const clock = new SiteDatePipe();
      const lines = option.result?.proposed.jobs
        .filter((j) => jobs.includes(j.job_id))
        .map((j) => {
          const approved = option.result?.approved.jobs.find(
            (old) => old.job_id === j.job_id,
          );
          return (
            j.tag +
            " · " +
            j.job_code +
            " · " +
            clock.transform(approved?.start_at) +
            " → " +
            clock.transform(j.start_at)
          );
        });
      const answer = await decide(this.dialog, {
        action: "Confirm job dates",
        timedSummary: true,
        summary:
          option.name +
          "\n" +
          lines?.join("\n") +
          "\nMinimums, commitments and crew will not change.",
        reason: true,
      });
      const current = this.selected();
      if (
        typeof answer !== "string" ||
        this.owner.destroyed ||
        !current ||
        !this.canApply(current) ||
        current.version !== option.version ||
        current.id !== option.id
      )
        return;
      reason = answer;
    }
    this.busy.set(true);
    const body = JSON.stringify([
      option.id,
      option.version,
      apply,
      jobs,
      reason,
    ]);
    if (this.retry?.body !== body)
      this.retry = { body, key: crypto.randomUUID() };
    try {
      if (apply) await this.service.apply(option, this.retry.key, jobs, reason);
      else await this.service.evaluate(option, this.retry.key);
      this.notice.set(
        apply
          ? "Approved job dates updated."
          : "Comparison ready. Approved bookings are unchanged.",
      );
    } catch (error) {
      const problem = this.errors.show(error);
      this.notice.set(
        problem.title +
          (problem.status === 409
            ? " Review the latest approved dates and evaluate again."
            : ""),
      );
    } finally {
      if (!this.owner.destroyed) await this.refresh();
      this.busy.set(false);
    }
  }
}
