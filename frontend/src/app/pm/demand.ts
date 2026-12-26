import {
  Component,
  inject,
  Injectable,
  input,
  output,
  signal,
} from "@angular/core";
import { ReactiveFormsModule, Validators } from "@angular/forms";
import { MAT_DIALOG_DATA, MatDialogModule } from "@angular/material/dialog";
import { RouterLink } from "@angular/router";
import { ApiClient, ProblemHandler } from "../core/api";
import { Types } from "../core/session";
import {
  BasisLabelComponent,
  DataTableComponent,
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
interface Dashboard {
  demand: Demand;
  conflicts: Demand;
  supply: SupplyRow[];
  allocations: Reservation[];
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
      return { demand: await demand, conflicts, supply: [], allocations: [] };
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
  imports: [DataTableComponent, BasisLabelComponent, SiteDatePipe, RouterLink],
  template: ` <app-data-table label="Daily demand by site and resource">
    <table>
      <thead>
        <tr>
          <th>Day · Site</th>
          <th>Resource</th>
          <th>Supply</th>
          <th>Free before demand</th>
          <th>Reserved</th>
          <th>Expected deliveries</th>
          <th>Confirmed</th>
          <th>Potential</th>
          <th>Remaining</th>
          <th>Work</th>
        </tr>
      </thead>
      <tbody>
        @for (row of rows(); track $index) {
          <tr>
            <th scope="row">{{ row.date }} · {{ row.site }}</th>
            <td>{{ row.name }} · {{ row.unit }}</td>
            <td>
              @if (row.available !== null && row.reserved !== null) {
                {{ row.available + row.reserved }}
                {{ row.kind === "part" ? "on hand" : "min capacity" }}
              } @else {
                Unconfirmed
              }
            </td>
            <td>{{ row.available ?? "Unconfirmed" }}</td>
            <td>{{ row.reserved ?? "Unconfirmed" }}</td>
            <td>
              @for (d of row.deliveries; track d.id) {
                <p>
                  {{ d.quantity }} on {{ d.expected_date }} ·
                  {{ d.reserved }} held
                </p>
              }
            </td>
            <td>
              {{ row.confirmed }} · {{ row.covered }} held
              @if (row.provisional) {
                · {{ row.provisional }} provisional
              }
            </td>
            <td>
              <app-basis-label basis="projected">{{
                row.potential
              }}</app-basis-label>
            </td>
            <td>{{ row.remaining ?? "Unconfirmed" }}</td>
            <td>
              @for (work of row.demand; track $index) {
                <p>
                  {{ work.tag }} · {{ work.action }} · {{ work.quantity }}
                  @if (work.job_id) {
                    <a
                      routerLink="/pm/schedule"
                      [queryParams]="{ asset: work.asset_id, job: work.job_id }"
                      >{{ work.code }}</a
                    >
                    · {{ work.basis }} · {{ work.start_at | siteDate }}
                    @if (work.review_required) {
                      <strong>Review required</strong>
                    }
                    @if (manage()) {
                      <button [disabled]="busy()" (click)="reserve.emit(work)">
                        Reserve for {{ work.code }}
                      </button>
                    }
                  } @else {
                    <app-basis-label basis="projected"
                      >Potential only</app-basis-label
                    >
                  }
                </p>
              }
              @if (row.kind === "part" && row.confirmed) {
                <p>
                  {{
                    row.latest_order_date
                      ? "Order by " + row.latest_order_date
                      : row.limitation
                  }}
                </p>
              }
            </td>
          </tr>
        } @empty {
          <tr>
            <td colspan="10">No demand or supply for this selection.</td>
          </tr>
        }
      </tbody>
    </table>
  </app-data-table>`,
})
export class DemandTableComponent {
  readonly rows = input.required<Types["DemandLine"][]>();
  readonly manage = input(false);
  readonly busy = input(false);
  readonly reserve = output<Work>();
}

@Component({
  selector: "app-resource-conflict",
  imports: [SiteDatePipe, RouterLink],
  template: ` @let line = row();
    <section class="panel">
      <h3>{{ line.name }} · {{ line.site }} · {{ line.date }}</h3>
      @if (line.first_shortage) {
        <strong
          >First shortage · {{ line.shortage ?? "Unconfirmed" }}
          {{ line.unit }}</strong
        >
      } @else if (line.shortage) {
        <strong>Short by {{ line.shortage }} {{ line.unit }}</strong>
      }
      @for (cause of line.causes; track $index) {
        <p>{{ cause }}</p>
      }
      @if (line.competing_jobs.length) {
        <p>Competing work · {{ names() }}</p>
      }
      @if (line.kind === "part") {
        <p>
          {{
            line.latest_order_date
              ? "Order by " + line.latest_order_date
              : line.limitation
          }}
        </p>
      }
      @for (v of line.alternatives; track $index) {
        <p>
          {{ name(v.job_id) }} ·
          @switch (v.kind) {
            @case ("move") {
              Earliest feasible move
            }
            @case ("delivery") {
              Use expected delivery {{ v.delivery_id }}
            }
            @case ("reallocate") {
              Reallocate from {{ name(v.from_job_id) }} · replacement
              {{ v.replacement_at | siteDate }}
            }
          }
          · {{ v.start_at | siteDate }}
          <a
            routerLink="/pm/schedule"
            [queryParams]="{ job: v.job_id, asset: asset(v.job_id) }"
            >Review schedule</a
          >
        </p>
      } @empty {
        <p>
          No verified alternative.
          <a routerLink="/pm/schedule">Review schedule</a>
        </p>
      }
    </section>`,
})
export class ResourceConflictComponent {
  readonly row = input.required<Types["DemandLine"]>();
  readonly work = input.required<Work[]>();
  name(id?: string | null) {
    return this.work().find((j) => j.job_id === id)?.code ?? id;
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
    ReactiveFormsModule,
    WorkStatusComponent,
    DemandTableComponent,
    ResourceConflictComponent,
    SiteDatePipe,
    RouterLink,
  ],
  template: `
    <div class="line">
      <h1>Resources</h1>
      <div class="actions">
        <a routerLink="/pm/schedule">View schedule</a
        ><button (click)="refresh()">Refresh</button>
      </div>
    </div>
    <app-work-status [page]="this" />
    @if (data(); as page) {
      <form [formGroup]="filters" (ngSubmit)="filter()" class="actions">
        <label
          >Group<select
            formControlName="asset_group_id"
            (change)="filters.controls.site_id.reset()"
          >
            <option value="">All groups</option>
            @for (a of page.demand.groups; track a.id) {
              <option [value]="a.id">{{ a.name }}</option>
            }
          </select></label
        >
        <label
          >Site<select formControlName="site_id">
            <option value="">All sites</option>
            @for (s of page.demand.sites; track s.id) {
              <option [value]="s.id">{{ s.name }}</option>
            }
          </select></label
        >
        <label>From<input type="date" required formControlName="from" /></label
        ><label
          >Through<input type="date" required formControlName="to"
        /></label>
        <label
          >Part<select formControlName="part_id">
            <option value="">All parts</option>
            @for (s of page.demand.parts; track s.id) {
              <option [value]="s.id">{{ s.name }}</option>
            }
          </select></label
        >
        <label
          >Skill<select formControlName="skill_id">
            <option value="">All skills</option>
            @for (s of page.demand.skills; track s.id) {
              <option [value]="s.id">{{ s.name }}</option>
            }
          </select></label
        >
        <button class="primary">Show demand</button>
      </form>
      @for (message of page.demand.unplaced; track $index) {
        <p class="notice">{{ message }}</p>
      }
      <h2>Shortages and booking reviews</h2>
      @for (row of page.conflicts.items; track $index) {
        <app-resource-conflict [row]="row" [work]="work()" />
      } @empty {
        <p>No conflicts for these dates.</p>
      }
      <h2>Daily demand</h2>
      <p>
        Confirmed demand includes existing reservations. Potential work is
        separate. Expected deliveries remain provisional until receipt.
      </p>
      <app-demand-table
        [rows]="page.demand.items"
        [manage]="manage()"
        [busy]="busy() || !ready()"
        (reserve)="reserve($event)"
      />
      @if (manage()) {
        <div class="line">
          <h2>Supply</h2>
          <div class="actions">
            <button (click)="edit('stock')" [disabled]="!ready()">
              Add stock
            </button>
            <button (click)="edit('deliveries')" [disabled]="!ready()">
              Add delivery
            </button>
            <button (click)="edit('crew')" [disabled]="!ready()">
              Add crew
            </button>
          </div>
        </div>
        @for (row of supply(); track key(row)) {
          <div class="line">
            <span
              >{{ label(row) }}
              @if ("received_at" in row && row.received_at) {
                · Received {{ row.received_at | siteDate }}
              }
            </span>
            @if (!("received_at" in row && row.received_at)) {
              <button [disabled]="!ready()" (click)="edit(kind(row), row)">
                Edit {{ kind(row) }}
              </button>
            }
          </div>
        }
        <h2>Active reservations</h2>
        @for (r of page.allocations; track r.id) {
          <div class="line">
            <span>{{ reservation(r) }}</span>
            <button [disabled]="!ready() || busy()" (click)="release(r)">
              Release
            </button>
          </div>
        } @empty {
          <p>No active reservations.</p>
        }
      }
    }
  `,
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
  readonly key = supplyKey;
  private query: Record<string, string> = {};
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
      (opts) => this.service.load(this.query, this.manage(), opts),
    );
    void this.refresh();
  }
  override async refresh(background = false) {
    const ok = await super.refresh(background);
    const period = this.data()?.demand;
    if (ok && period && !this.query["from"]) {
      this.query = { from: period.from_date, to: period.to_date };
      if (!this.filters.dirty) this.filters.patchValue(this.query);
    }
    return ok;
  }
  filter() {
    const v = this.filters.getRawValue();
    if (
      this.filters.invalid ||
      v.to < v.from ||
      Date.parse(v.to) - Date.parse(v.from) >= 366 * 86400000
    ) {
      this.notice.set("Choose a period of one to 366 days.");
      return;
    }
    this.notice.set("");
    this.query = compact(v);
    void this.refresh();
  }
  work() {
    return this.data()?.demand.items.flatMap((line) => line.demand) ?? [];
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
  supply() {
    const q = this.query;
    return (
      this.data()?.supply.filter(
        (r) =>
          (!q["site_id"] || q["site_id"] === r.site_id) &&
          this.data()?.demand.sites.some((s) => s.id === r.site_id) &&
          ((!q["part_id"] && !q["skill_id"]) ||
            ("part_id" in r
              ? q["part_id"] === r.part_id
              : q["skill_id"] === r.skill_id)) &&
          (!("capacity_date" in r) ||
            (r.capacity_date >= q["from"] && r.capacity_date <= q["to"])),
      ) ?? []
    );
  }
  item(r: SupplyRow | Reservation) {
    const view = this.data()?.demand;
    const site = view?.sites.find((s) => s.id === r.site_id)?.name ?? r.site_id;
    return (
      site +
      " · " +
      ("skill_id" in r
        ? view?.skills.find((s) => s.id === r.skill_id)?.name
        : view?.parts.find((p) => p.id === r.part_id)?.name)
    );
  }
  label(r: SupplyRow) {
    return (
      this.item(r) +
      " · " +
      ("on_hand" in r
        ? r.on_hand + " units on hand"
        : "capacity_min" in r
          ? r.capacity_date + " · " + r.capacity_min + " min"
          : r.quantity + " expected " + r.expected_date)
    );
  }
  reservation(r: Reservation) {
    const code =
      this.work().find((j) => j.job_id === r.job_id)?.code ?? r.job_id;
    return (
      code +
      " · " +
      this.item(r) +
      " · " +
      (r.kind === "part"
        ? r.quantity + " units"
        : r.capacity_date + " · " + r.minutes + " min")
    );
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
