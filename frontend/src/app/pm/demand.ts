import { DatePipe, NgTemplateOutlet } from "@angular/common";
import { GlyphComponent } from "../core/login-machine";
import { PageRefreshDirective } from "../shared/page-refresh";
import {
  Component,
  computed,
  inject,
  Injectable,
  input,
  output,
  signal,
  type Signal,
} from "@angular/core";
import { ReactiveFormsModule, Validators } from "@angular/forms";
import { MAT_DIALOG_DATA, MatDialogModule } from "@angular/material/dialog";
import { RouterLink } from "@angular/router";
import { ApiClient, ProblemHandler } from "../core/api";
import { Types } from "../core/session";
import {
  BasisLabelComponent,
  FieldErrorComponent,
  SiteDatePipe,
} from "../shared/display";
import { decide } from "../shared/dialog";
import { compact } from "./assets";
import { PmJobService } from "./job-service";
import {
  planPermission,
  planningTopics,
  PmScheduleService,
  resourceTopics,
} from "./schedule-service";
import { AllocationDialogComponent, BookingTarget } from "./windows";
import {
  collect,
  EditStatusComponent,
  EditTarget,
  live,
  ReadOptions,
  required,
  siteTime,
  toInstant,
  WorkEditor,
  WorkPage,
  WorkStatusComponent,
} from "./work";

type SupplyKind = "stock" | "deliveries" | "crew";
type SupplyRow = Types["StockView"] | Types["CrewView"] | Types["DeliveryView"];
type Reservation = Types["PartReservation"] | Types["CrewReservation"];
type Demand = Types["DemandView"];
type Work = Types["DemandWork"];
type DemandChoices = Pick<Demand, "groups" | "sites" | "parts" | "skills">;
interface Dashboard {
  demand: Demand;
  conflicts: Demand;
  supply: SupplyRow[];
  allocations: Reservation[];
  filters: Record<string, string>;
}

function resourcePages<T>(rows: Signal<T[]>) {
  const pageSize = 5;
  const requestedPage = signal(1);
  const count = computed(() => Math.max(1, Math.ceil(rows().length / pageSize)));
  const current = computed(() => Math.min(requestedPage(), count()));
  const start = computed(() => (current() - 1) * pageSize);
  const items = computed(() => rows().slice(start(), start() + pageSize));
  return {
    count,
    current,
    items,
    start,
    total: computed(() => rows().length),
    move: (direction: -1 | 1) =>
      requestedPage.set(Math.max(1, Math.min(current() + direction, count()))),
    reset: () => requestedPage.set(1),
  };
}

@Injectable({ providedIn: "root" })
export class PmResourceService {
  private readonly api = inject(ApiClient);
  private supplies(id: SupplyKind, opts: ReadOptions) {
    return collect((query) =>
      this.api.get("/api/v1/pm/resources/{resource}", { id, query, ...opts }),
    );
  }
  async load(
    query: Record<string, string>,
    manage: boolean,
    opts: ReadOptions,
  ): Promise<Dashboard> {
    const conflicts = await this.api.get("/api/v1/pm/resources/conflicts", {
      ...opts,
      query,
    });
    const period = {
      ...query,
      from: conflicts.from_date,
      to: conflicts.to_date,
    };
    const demand = this.api.get("/api/v1/pm/resources/demand", {
      ...opts,
      query: period,
    });
    if (!manage)
      return { demand: await demand, conflicts, supply: [], allocations: [], filters: period };
    const [result, stock, crew, deliveries, allocations] = await Promise.all([
      demand,
      this.supplies("stock", opts),
      this.supplies("crew", opts),
      this.supplies("deliveries", opts),
      collect((query) =>
        this.api.get("/api/v1/pm/resources/allocations", { ...opts, query }),
      ),
    ]);
    return {
      demand: result,
      conflicts,
      supply: [...stock, ...crew, ...deliveries].filter(
        (item): item is SupplyRow => "site_id" in item,
      ),
      allocations,
      filters: period,
    };
  }
  release(id: string, reason: string, key: string) {
    return this.api.post(
      "/api/v1/pm/allocations/{id}/release",
      { reason },
      { id, key },
    );
  }
  save(
    id: SupplyKind,
    body: Types["Stock"] | Types["Crew"] | Types["Delivery"],
    key: string,
    row?: SupplyRow,
  ) {
    if (!row)
      return this.api.post("/api/v1/pm/resources/{resource}", body, {
        id,
        key,
      });
    const data: Types["ResourceEdit"] =
      "id" in row && "quantity" in body
        ? {
            id: row.id,
            quantity: body.quantity,
            expected_date: body.expected_date,
            ...(body.received_at ? { received_at: body.received_at } : {}),
          }
        : body;
    return this.api.patch("/api/v1/pm/resources/{resource}", data, {
      id,
      version: row.version,
      key,
    });
  }
}

export function supplyKey(row: SupplyRow) {
  if ("id" in row) return row.id;
  return JSON.stringify(
    "part_id" in row
      ? [row.site_id, row.part_id]
      : [row.site_id, row.skill_id, row.capacity_date],
  );
}

interface SupplyTarget extends EditTarget {
  kind: SupplyKind;
  row: () => SupplyRow | undefined;
  view: Demand;
}

@Component({
  selector: "app-delivery-edit-dialog",
  imports: [
    MatDialogModule,
    ReactiveFormsModule,
    EditStatusComponent,
    FieldErrorComponent,
  ],
  template: ` <form [formGroup]="form" (ngSubmit)="save()">
    <h2 mat-dialog-title>
      {{ original ? "Edit" : "Add" }}
      {{ kind === "deliveries" ? "delivery" : kind }}
    </h2>
    <mat-dialog-content>
      <app-edit-status [editor]="this"
        >Review the updated supply before saving.
        @if (data.row(); as item) {
          <p>Current · {{ describe(item) }}</p>
        }
      </app-edit-status>
      <label
        >Site<select formControlName="site_id" required>
          <option value="">Choose a site</option>
          @for (s of data.view.sites; track s.id) {
            <option [value]="s.id">{{ s.name }}</option>
          }
        </select></label
      >
      @if (kind === "crew") {
        <label
          >Skill<select formControlName="skill_id" required>
            <option value="">Choose a skill</option>
            @for (s of data.view.skills; track s.id) {
              <option [value]="s.id">{{ s.name }}</option>
            }
          </select></label
        >
        <label
          >Shift day<input type="date" formControlName="capacity_date" required
        /></label>
        <label
          >Capacity in minutes<input
            type="number"
            min="0"
            formControlName="capacity_min"
            required
        /></label>
        <app-field-error
          [control]="c.capacity_min"
          message="Enter a whole number of minutes."
        />
      } @else {
        <label
          >Part<select formControlName="part_id" required>
            <option value="">Choose a part</option>
            @for (p of data.view.parts; track p.id) {
              <option [value]="p.id">{{ p.name }}</option>
            }
          </select></label
        >
        @if (kind === "stock") {
          <label
            >Units on hand<input
              type="number"
              min="0"
              formControlName="on_hand"
              required
          /></label>
          <app-field-error
            [control]="c.on_hand"
            message="Enter a whole number of units."
          />
        } @else {
          <label
            >Expected date<input
              type="date"
              formControlName="expected_date"
              required
          /></label>
          <app-field-error
            [control]="c.expected_date"
            message="Enter the expected date."
          />
          <label
            >Quantity<input
              type="number"
              min="1"
              formControlName="quantity"
              required
          /></label>
          <app-field-error
            [control]="c.quantity"
            message="Enter at least one unit."
          />
          <label
            >Received at · IST (leave blank for expected deliveries)<input
              type="datetime-local"
              formControlName="received_at"
          /></label>
          <app-field-error
            [control]="c.received_at"
            message="Check the receipt time."
          />
        }
      }
      <p>Supply changes trigger a booking review. No bookings will move.</p>
    </mat-dialog-content>
    <mat-dialog-actions>
      <button type="button" mat-dialog-close [disabled]="busy()">Cancel</button>
      <button class="primary" [disabled]="blocked()">Save supply</button>
    </mat-dialog-actions>
  </form>`,
})
export class DeliveryEditDialogComponent extends WorkEditor {
  readonly data = inject<SupplyTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmResourceService);
  readonly kind = this.data.kind;
  readonly original = this.data.row();
  readonly form = this.fb.group({
    site_id: [
      { value: this.original?.site_id ?? "", disabled: !!this.original },
      required,
    ],
    skill_id: [
      {
        value:
          this.original && "skill_id" in this.original
            ? this.original.skill_id
            : "",
        disabled: !!this.original,
      },
      this.kind === "crew" ? required : [],
    ],
    capacity_date: [
      {
        value:
          this.original && "capacity_date" in this.original
            ? this.original.capacity_date
            : "",
        disabled: !!this.original,
      },
      this.kind === "crew" ? required : [],
    ],
    capacity_min: [
      this.original && "capacity_min" in this.original
        ? this.original.capacity_min
        : 0,
      Validators.min(0),
    ],
    part_id: [
      {
        value:
          this.original && "part_id" in this.original
            ? this.original.part_id
            : "",
        disabled: !!this.original,
      },
      this.kind === "crew" ? [] : required,
    ],
    expected_date: [
      this.original && "expected_date" in this.original
        ? this.original.expected_date
        : "",
      this.kind === "deliveries" ? required : [],
    ],
    on_hand: [
      this.original && "on_hand" in this.original ? this.original.on_hand : 0,
      Validators.min(0),
    ],
    quantity: [
      this.original && "quantity" in this.original ? this.original.quantity : 1,
      Validators.min(1),
    ],
    received_at: ["", siteTime],
  });
  readonly c = this.form.controls;
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  describe(row: SupplyRow) {
    return "capacity_min" in row
      ? row.capacity_min + " min"
      : "on_hand" in row
        ? row.on_hand + " units"
        : row.quantity + " expected " + row.expected_date;
  }
  save() {
    if (!this.valid()) return;
    const {
      site_id,
      part_id,
      skill_id,
      capacity_date,
      capacity_min,
      on_hand,
      expected_date,
      quantity,
      received_at,
    } = this.form.getRawValue();
    const body =
      this.kind === "stock"
        ? { site_id, part_id, on_hand }
        : this.kind === "crew"
          ? { site_id, skill_id, capacity_date, capacity_min }
          : {
              site_id,
              part_id,
              quantity,
              expected_date,
              ...(received_at ? { received_at: toInstant(received_at) } : {}),
            };
    void this.commit(body, (key) =>
      this.service.save(this.kind, body, key, this.data.row()),
    );
  }
}

@Component({
  selector: "app-demand-table",
  imports: [DatePipe, GlyphComponent, BasisLabelComponent, SiteDatePipe, RouterLink],
  templateUrl: "./demand-table.html",
  styleUrl: "./demand-table.css",
})
export class DemandTableComponent {
  readonly rows = input.required<Types["DemandLine"][]>();
  readonly manage = input(false);
  readonly busy = input(false);
  readonly reserve = output<Work>();
}

@Component({
  selector: "app-resource-conflict",
  imports: [DatePipe, SiteDatePipe, RouterLink],
  templateUrl: "./resource-conflict.html",
  styleUrl: "./resource-conflict.css",
})
export class ResourceConflictComponent {
  readonly row = input.required<Types["DemandLine"]>();
  readonly work = input.required<Work[]>();
  name(id?: string | null) {
    return this.work().find((j) => j.job_id === id)?.code ?? "Maintenance job";
  }
  names() {
    return this.row()
      .competing_jobs.map((id) => this.name(id))
      .join(", ");
  }
  asset(id: string) {
    return this.work().find((j) => j.job_id === id)?.asset_id;
  }
}

@Component({
  selector: "app-resources",
  providers: live,
  imports: [
    DatePipe,
    NgTemplateOutlet,
    GlyphComponent,
    PageRefreshDirective,
    ReactiveFormsModule,
    WorkStatusComponent,
    DemandTableComponent,
    ResourceConflictComponent,
    SiteDatePipe,
    RouterLink,
  ],
  templateUrl: "./resources.html",
  styleUrl: "./resources.css",
})
export class ResourcesPageComponent extends WorkPage<Dashboard> {
  private readonly service = inject(PmResourceService);
  private readonly schedule = inject(PmScheduleService);
  private readonly jobs = inject(PmJobService);
  private readonly errors = inject(ProblemHandler);
  readonly filters = this.formBuilder.group({
    asset_group_id: "",
    site_id: "",
    part_id: "",
    skill_id: "",
    from: "",
    to: "",
  });
  readonly busy = signal(false);
  readonly applying = signal(false);
  override readonly ready = computed(() => !this.applying() && !!this.data() && !this.state.problem());
  readonly filterError = signal("");
  readonly filterOptions = signal<DemandChoices | null>(null);
  readonly resultScope = computed(() => {
    const result = this.data();
    if (!result) return [];
    const { groups, sites, parts, skills } = result.demand;
    const { asset_group_id, site_id, part_id, skill_id } = result.filters;
    return [groups.find((item) => item.id === asset_group_id), sites.find((item) => item.id === site_id),
      parts.find((item) => item.id === part_id), skills.find((item) => item.id === skill_id)]
      .flatMap((item) => item ? [item.name] : []);
  });
  readonly key = supplyKey;
  private readonly query = signal<Record<string, string>>({});
  private readonly demandRows = computed(() => this.data()?.demand.items ?? []);
  readonly work = computed(() => this.demandRows().flatMap((line) => line.demand));
  readonly reviewPage = resourcePages(computed(() => this.data()?.conflicts.items ?? []));
  readonly allocationPage = resourcePages(computed(() => this.data()?.allocations ?? []));
  readonly demandPage = resourcePages(this.demandRows);
  readonly supplyPage = resourcePages(computed(() => this.supply()));
  constructor() {
    super();
    this.watch(
      [
        "job",
        "forecast",
        "recommendation",
        "booking",
        "availability",
        ...planningTopics,
        ...resourceTopics,
      ],
      (opts) => this.service.load(this.query(), this.manage(), opts),
    );
    void this.refresh();
  }
  override async refresh(background = false) {
    if (background && this.applying()) return false;
    const ok = await super.refresh(background);
    const period = this.data()?.demand;
    if (ok && period) {
      const { groups, sites, parts, skills } = period;
      this.filterOptions.set({ groups, sites, parts, skills });
      if (!this.query()["from"]) {
        const initialRange = { from: period.from_date, to: period.to_date };
        this.query.set(initialRange);
        if (!this.filters.dirty) this.filters.patchValue(initialRange);
      }
    }
    return ok;
  }
  async filter() {
    if (this.applying()) return;
    const v = this.filters.getRawValue();
    const days = (Date.parse(v.to) - Date.parse(v.from)) / 86400000;
    if (
      this.filters.invalid ||
      !Number.isFinite(days) || days < 0 || days >= 366
    ) {
      this.filterError.set(!v.from || !v.to ? "Enter both dates." : days < 0
        ? "Through must be on or after From." : "Choose a period of one to 366 days.");
      return;
    }
    this.filterError.set("");
    this.notice.set("");
    this.applying.set(true);
    this.query.set(compact(v));
    try {
      if (await this.refresh()) {
        this.reviewPage.reset();
        this.allocationPage.reset();
        this.demandPage.reset();
        this.supplyPage.reset();
      }
    } finally {
      this.applying.set(false);
    }
  }
  manage() {
    return this.session.can(planPermission);
  }
  kind(row: SupplyRow): SupplyKind {
    return "on_hand" in row
      ? "stock"
      : "skill_id" in row
        ? "crew"
        : "deliveries";
  }
  private supply() {
    const view = this.data();
    if (!view) return [];
    const q = view.filters;
    return view.supply.filter(
      (r) =>
        (!q["site_id"] || q["site_id"] === r.site_id) &&
        view.demand.sites.some((s) => s.id === r.site_id) &&
        ((!q["part_id"] && !q["skill_id"]) ||
          ("part_id" in r
            ? q["part_id"] === r.part_id
            : q["skill_id"] === r.skill_id)) &&
        (!("capacity_date" in r) ||
          (r.capacity_date >= q["from"] && r.capacity_date <= q["to"])),
    );
  }
  siteName(r: SupplyRow | Reservation) {
    return this.data()?.demand.sites.find((s) => s.id === r.site_id)?.name ?? "Site unavailable";
  }
  resourceName(r: SupplyRow | Reservation) {
    const view = this.data()?.demand;
    return "skill_id" in r
      ? view?.skills.find((s) => s.id === r.skill_id)?.name ?? "Skill unavailable"
      : view?.parts.find((p) => p.id === r.part_id)?.name ?? "Part unavailable";
  }
  jobCode(r: Reservation) {
    return this.work().find((j) => j.job_id === r.job_id)?.code ?? "Maintenance job";
  }
  private reservation(r: Reservation) {
    const amount = r.kind === "part"
      ? r.quantity + " units"
      : r.capacity_date + " · " + r.minutes + " min";
    return [this.jobCode(r), this.siteName(r), this.resourceName(r), amount].join(" · ");
  }
  edit(kind: SupplyKind, item?: SupplyRow) {
    const view = this.data()?.demand;
    if (!view || !this.ready() || !this.manage()) return;
    const row = () =>
      item
        ? this.data()?.supply.find((r) => supplyKey(r) === supplyKey(item))
        : undefined;
    const data: SupplyTarget = {
      kind,
      view,
      row,
      permission: planPermission,
      draftId: kind + (item ? supplyKey(item) : ""),
      available: () => this.ready() && this.manage() && (!item || !!row()),
      version: () => row()?.version ?? 0,
      refresh: () => this.refresh(),
    };
    this.dialog
      .open(DeliveryEditDialogComponent, { data, width: "34rem" })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed) {
          this.notice.set("Supply updated. Review affected bookings.");
          void this.refresh();
        }
      });
  }
  async reserve(w: Work) {
    if (!w.job_id || this.busy() || !this.ready() || !this.manage()) return;
    this.busy.set(true);
    try {
      const id = w.job_id;
      const job = await this.jobs.detail(id, {
        signal: AbortSignal.timeout(30000),
        background: false,
      });
      const evaluation = await this.schedule.evaluate(id, crypto.randomUUID());
      if (this.owner.destroyed || !this.ready() || !this.manage()) return;
      const candidate =
        evaluation.candidates.find((c) => c.start_at === w.start_at) ??
        (!job.booking_id
          ? evaluation.candidates.find((c) => c.id === evaluation.selected_id)
          : undefined);
      if (
        !candidate ||
        candidate.checks.some(
          (c) =>
            ["crew", "parts", "future"].includes(c.name) && c.status !== "pass",
        )
      ) {
        this.notice.set(
          "Coverage is unavailable. Review the latest conflicts and schedule.",
        );
        await this.refresh();
        return;
      }
      const data: BookingTarget = {
        job,
        candidate,
        evaluation,
        permission: planPermission,
        draftId: "reserve" + id + candidate.id,
        version: () =>
          this.work().find((r) => r.job_id === id)?.version ?? undefined,
        available: () =>
          this.ready() &&
          this.manage() &&
          this.work().some((r) => r.job_id === id),
        refresh: () => this.refresh(),
      };
      this.dialog
        .open(AllocationDialogComponent, { data, width: "36rem" })
        .afterClosed()
        .subscribe((saved) => {
          if (saved && !this.owner.destroyed) {
            this.notice.set("Reservation confirmed.");
            void this.refresh();
          }
        });
    } catch (error) {
      this.notice.set(this.errors.show(error).title);
      if (!this.owner.destroyed) await this.refresh();
    } finally {
      this.busy.set(false);
    }
  }
  async release(r: Reservation) {
    if (this.busy() || !this.ready() || !this.manage()) return;
    const answer = await decide(this.dialog, {
      action: "Release reservation",
      summary: this.reservation(r),
      reason: true,
    });
    if (typeof answer !== "string" || !this.ready() || this.owner.destroyed)
      return;
    this.busy.set(true);
    try {
      await this.service.release(r.id, answer, crypto.randomUUID());
      this.notice.set("Reservation released. Review affected bookings.");
    } catch (error) {
      this.notice.set(this.errors.show(error).title);
    } finally {
      if (!this.owner.destroyed) await this.refresh();
      this.busy.set(false);
    }
  }
}
