import {
  Component,
  computed,
  inject,
  Injectable,
  input,
  signal,
} from "@angular/core";
import { ReactiveFormsModule, Validators } from "@angular/forms";
import { MAT_DIALOG_DATA, MatDialogModule } from "@angular/material/dialog";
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
        (job?.label ?? change.job_id) +
        " to " +
        (job?.windows.find((w) => w.id === change.candidate_id)?.label ??
          change.candidate_id)
      );
    }
    case "minimum":
      return (
        "Minimum " +
        change.min_available +
        " assets · " +
        change.from_date +
        " to " +
        change.to_date
      );
    case "crew":
      return (
        (group?.sites.find((s) => s.id === change.site_id)?.label ??
          change.site_id) +
        " · " +
        (skills.find((s) => s.id === change.skill_id)?.label ??
          change.skill_id) +
        " · " +
        change.capacity_min +
        " min · " +
        change.capacity_date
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
        <label
          ><app-basis-label basis="assumed"
            >Cost assumptions · at most one version per equipment
            type</app-basis-label
          >
          <select formControlName="assumption_ids" multiple>
            @for (a of group()?.assumptions; track a.id) {
              <option [value]="a.id">{{ a.label }}</option>
            }
          </select>
        </label>
      }
      <h3>Proposed changes</h3>
      @for (ch of c.changes.value; track $index) {
        <div class="line">
          {{ describe(ch) }}
          <button type="button" (click)="remove($index)">Remove</button>
        </div>
      } @empty {
        <p>
          Add at least one change. No approved dates or planning inputs will be
          edited.
        </p>
      }
      <app-field-error
        [control]="c.changes"
        message="Add one or more changes."
      />
      <label
        >Change type
        <select [formControl]="kind">
          <option value="job_date">Job date</option>
          <option value="minimum">Minimum available</option>
          <option value="commitment">Equipment commitment</option>
          <option value="crew">Crew capacity</option>
        </select>
      </label>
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
                @for (j of group()?.jobs; track j.id) {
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
              >From<input formControlName="from_date" type="date" required
            /></label>
            <label
              >Through<input formControlName="to_date" type="date" required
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
                required
            /></label>
            <label
              >End · IST<input
                formControlName="end_at"
                type="datetime-local"
                required
            /></label>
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
      <button type="button" (click)="add()">Add change</button>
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
    to_date: [this.data.option?.to_date ?? "", required],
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
    min_available: [0, [Validators.required, Validators.min(0)]],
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
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  group() {
    return this.data
      .library()
      ?.groups.find((g) => g.id === this.c.asset_group_id.value);
  }
  job() {
    return this.group()?.jobs.find(
      (j) => j.id === this.move.controls.job_id.value,
    );
  }
  clearScope() {
    this.move.reset();
    this.crew.reset();
    this.commitment.reset();
    this.c.assumption_ids.setValue([]);
  }
  describe(item: Change) {
    return explain(item, this.group(), this.data.library()?.skills ?? []);
  }
  remove(i: number) {
    this.c.changes.setValue(this.c.changes.value.filter((_, n) => n !== i));
  }
  add() {
    let change: Change;
    this.message.set("Complete all fields for this change.");
    switch (this.kind.value) {
      case "job_date":
        if (this.move.invalid) return;
        change = { kind: "job_date", ...this.move.getRawValue() };
        this.move.reset();
        break;
      case "minimum":
        if (this.minimum.invalid) return;
        change = { kind: "minimum", ...this.minimum.getRawValue() };
        this.minimum.reset();
        break;
      case "crew":
        if (this.crew.invalid) return;
        change = { kind: "crew", ...this.crew.getRawValue() };
        this.crew.reset();
        break;
      case "commitment": {
        if (this.commitment.invalid) return;
        const v = this.commitment.getRawValue();
        change = {
          kind: "commitment",
          ...v,
          commitment_id: v.commitment_id || null,
          asset_id: v.asset_id || null,
          start_at: toInstant(v.start_at),
          end_at: toInstant(v.end_at),
        };
        this.commitment.reset();
      }
    }
    this.message.set("");
    this.c.changes.setValue([...this.c.changes.value, change]);
  }
  save() {
    const v = this.form.getRawValue();
    const n = Date.parse(v.to_date) - Date.parse(v.from_date);
    if (n < 0 || n >= 366 * 86400000) this.c.to_date.setErrors({ range: true });
    if (!this.valid()) return;
    void this.commit(v, (key) => this.service.save(v, key, this.data.option));
  }
}

@Component({
  selector: "app-plan-comparison",
  imports: [
    BasisLabelComponent,
    DataTableComponent,
    DurationPipe,
    SiteDatePipe,
    MoneyPipe,
  ],
  template: `
    @if (result(); as r) {
      <h3>
        <app-basis-label basis="projected">Daily readiness</app-basis-label>
      </h3>
      <app-data-table label="Approved versus proposed readiness">
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Approved available / minimum</th>
              <th>Proposed available / minimum</th>
              <th>Shortfall · before → after</th>
              <th>Committed · before → after</th>
            </tr>
          </thead>
          <tbody>
            @for (day of r.approved.days; track day.date; let i = $index) {
              @let other = r.proposed.days[i];
              <tr>
                <th scope="row">{{ day.date }}</th>
                <td>{{ day.available }} / {{ day.minimum ?? "Unknown" }}</td>
                <td>
                  {{ other.available }} / {{ other.minimum ?? "Unknown" }}
                </td>
                <td>
                  {{ day.shortfall ?? "Unknown" }} →
                  {{ other.shortfall ?? "Unknown" }}
                </td>
                <td>{{ day.commitments }} → {{ other.commitments }}</td>
              </tr>
            }
          </tbody>
        </table>
      </app-data-table>
      <div class="grid">
        @for (side of [r.approved, r.proposed]; track $index) {
          <section>
            <h3>{{ $index ? "Proposed" : "Approved" }}</h3>
            <p>
              Shortfall days ·
              {{ side.shortfall_days.join(", ") || "None recorded" }}
            </p>
            <p>
              Late work · {{ side.late_jobs.join(", ") || "None recorded" }}
            </p>
            <p>
              <app-basis-label basis="projected"
                >Downtime · {{ side.downtime_min | minutes }}</app-basis-label
              >
              · {{ side.observed_min | minutes }} recorded
            </p>
            <p>
              <app-basis-label basis="estimated"
                >Cost ·
                {{ side.cost_minor | money: side.currency }}</app-basis-label
              >
            </p>
            @if (side.missing.length) {
              <p>
                Partial subtotal
                {{ side.subtotal_minor | money: side.currency }} · Missing
                {{ side.missing.join(", ") }}
              </p>
            }
            @for (job of side.jobs; track job.job_id) {
              <p>
                {{ job.tag }} · {{ job.job_code }} ·
                {{ job.start_at | siteDate }} · {{ job.status }} · Act by
                {{ job.act_by ?? "Unknown" }} {{ job.late ? "· Late" : "" }}
                {{ job.conflicts.join(" ") }} {{ job.unconfirmed.join(" ") }}
              </p>
            }
          </section>
        }
      </div>
      @for (a of r.assumptions; track a.id) {
        <p>
          <app-basis-label basis="assumed"
            >{{ a.name }} · v{{ a.version_no }} ·
            {{ a.reason }}</app-basis-label
          >
        </p>
      }
    }
  `,
})
export class PlanComparisonComponent {
  readonly result = input.required<Types["Comparison"]>();
}

@Component({
  selector: "app-what-if",
  providers: live,
  imports: [
    RouterLink,
    WorkStatusComponent,
    PlanComparisonComponent,
    BasisLabelComponent,
    SiteDatePipe,
  ],
  template: `
    <div class="line">
      <h1>What-if planning</h1>
      <div class="actions">
        <button (click)="refresh()">Refresh</button>
        <button
          class="primary"
          (click)="edit()"
          [disabled]="!ready() || !data()?.groups?.length || busy()"
        >
          New option
        </button>
      </div>
    </div>
    <app-work-status [page]="this" />
    @if (data(); as list) {
      @if (selected(); as option) {
        <a routerLink="/pm/what-if">Back to options</a>
        <div class="line">
          <h2>{{ option.name }}</h2>
          <strong>{{ status(option) }}</strong>
        </div>
        <p>
          {{ group(option)?.label }} · {{ option.from_date }} through
          {{ option.to_date }} · v{{ option.version }}
        </p>
        @if (option.status === "out_of_date") {
          <p class="notice" role="alert">
            Out of date. Evaluate again before applying dates.
          </p>
        }
        @if (option.evaluated_at) {
          <p>Evaluated {{ option.evaluated_at | siteDate }}</p>
        }
        @for (change of option.changes; track $index) {
          <p>
            <app-basis-label
              [basis]="change.kind === 'job_date' ? 'projected' : 'assumed'"
              >{{ describe(change, option) }}</app-basis-label
            >
          </p>
        }
        <p>
          Only job dates can be applied. Use
          <a routerLink="/pm/planning-inputs">planning inputs</a> for minimums
          and commitments, or <a routerLink="/pm/resources">resources</a> for
          crew.
        </p>
        @if (option.status !== "applied") {
          <div class="actions">
            <button
              [disabled]="busy() || !canEdit(option)"
              (click)="edit(option)"
            >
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
              <button
                [disabled]="busy() || !canApply(option)"
                (click)="run(option, true)"
              >
                Apply job dates
              </button>
            }
          </div>
        }
        @if (option.result) {
          <app-plan-comparison [result]="option.result" />
        }
      } @else {
        <h2>Saved options</h2>
        @for (option of list.items; track option.id) {
          <div class="line">
            <a routerLink="/pm/what-if" [queryParams]="{ option: option.id }">{{
              option.name
            }}</a>
            <span
              >{{ group(option)?.label }} · {{ option.from_date }} through
              {{ option.to_date }} · {{ status(option) }}</span
            >
          </div>
        } @empty {
          <p>
            Create a scenario to compare dates and assumptions without changing
            the approved schedule.
          </p>
        }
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
