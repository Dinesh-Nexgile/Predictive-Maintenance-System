import { Component, signal, viewChild, ElementRef } from "@angular/core";
import { FormsModule } from "@angular/forms";
import { DecimalPipe } from "@angular/common";
import { RouterLink } from "@angular/router";
import { SiteDatePipe, BasisLabelComponent } from "../shared/display";
import { InsightPage } from "./insights";
import { live, toInstant, WorkStatusComponent } from "./work";
import { compact } from "./assets";

type Result = "confirmed" | "different_or_absent" | "awaiting";
interface Review {
  tag: string;
  component: string;
  component_id: string;
  asset_group_id: string;
  alert_id: string;
  review_id: string | null;
  issue_group: string;
  condition: string;
  identified_at: string;
  visible_at: string;
  origins: string[];
  method: string;
  version: number;
  model_version: string;
  cohort: string;
  calibration: string;
  finding: string;
  finding_detail: string;
  warning_result: Result;
  forecast_result: string;
  forecast_version: number;
  issued_at: string;
  early: number;
  expected: number;
  late: number;
  usage: number | null;
  issued_usage: number;
  crossing_usage: number;
  crossing_observed_at: string;
  history: {
    recorded_at: string;
    correction_reason: string;
    warning_result: Result;
  }[];
}
type Cases<T> = {
  items: T[];
  counts: Record<string, number>;
  eligible: number;
  excluded: number;
  percentage: number | null;
};
type ComponentItem = {
  tag: string;
  id: string;
  name: string;
  asset_group_id: string;
};
type Fault = ComponentItem & {
  description: string;
  occurred_at: string;
  recorded_at: string;
  prior_alert_id: string | null;
};
type ReviewSet = {
  warnings: Cases<Review>;
  life: Cases<Review>;
  missed: Cases<Fault> & { components: ComponentItem[] };
};
const empty = () => ({
  origin: "",
  method: "",
  model_version: "",
  cohort: "",
  calibration: "",
});
const draft = () => ({ component_id: "", occurred_at: "", description: "" });

@Component({
  selector: "app-reviews",
  imports: [
    FormsModule,
    RouterLink,
    DecimalPipe,
    WorkStatusComponent,
    SiteDatePipe,
    BasisLabelComponent,
  ],
  providers: live,
  styleUrl: "./insights.css",
  template: `
    <header>
      <h1>Forecast review</h1>
      <button (click)="refresh()">Refresh</button>
    </header>
    <app-work-status [page]="this" />
    <form class="panel fields" (ngSubmit)="apply()">
      <label
        >Warning origin<select name="origin" [(ngModel)]="filters.origin">
          <option value="">All origins</option>
          @for (m of ["statistical", "novelty", "known", "site"]; track m) {
            <option [value]="m">{{ m }}</option>
          }
        </select></label
      >
      <label
        >Lifetime method<select name="method" [(ngModel)]="filters.method">
          <option value="">All methods</option>
          <option value="formula">Formula</option>
          <option value="model">Model</option>
        </select></label
      >
      <label
        >Model version<select name="model" [(ngModel)]="filters.model_version">
          <option value="">All versions</option>
          @for (m of models(); track m.model_version) {
            <option [value]="m.model_version">
              v{{ m.version }} · {{ m.model_version }}
            </option>
          }
        </select></label
      >
      <label
        >Validation cohort<input
          name="cohort"
          [(ngModel)]="filters.cohort"
          list="cohorts"
      /></label>
      <datalist id="cohorts">
        @for (c of cohorts(); track c) {
          <option [value]="c"></option>
        }
      </datalist>
      <label
        >Calibration version<input
          name="q"
          list="calibrations"
          [(ngModel)]="filters.calibration"
      /></label>
      <datalist id="calibrations">
        @for (c of calibrations(); track c) {
          <option [value]="c"></option>
        }
      </datalist>
      <div class="toolbar">
        <button [disabled]="busy()">Apply filters</button
        ><button type="button" (click)="reset()">Clear filters</button>
      </div>
    </form>
    @if (data(); as v) {
      <section class="panel">
        <h2>Warning confirmation</h2>
        <div class="metrics">
          @if (v.warnings.percentage !== null) {
            <span
              ><strong>{{ v.warnings.percentage | number: "1.0-2" }}%</strong
              >Confirmed</span
            >
          }
          <span>{{ v.warnings.eligible }} eligible</span
          ><span>{{ v.warnings.counts["confirmed"] }} confirmed</span>
          <span
            >{{ v.warnings.counts["different_or_absent"] }} different or
            absent</span
          ><span>{{ v.warnings.excluded }} awaiting inspection · excluded</span>
        </div>
        @for (row of v.warnings.items; track row.alert_id) {
          <article>
            <h3>
              <a [routerLink]="['/pm/alerts', row.alert_id]"
                >{{ row.tag }} · {{ row.component }}</a
              >
              · {{ label(row.warning_result) }}
            </h3>
            <p>
              {{ row.issue_group }} ·
              {{ row.condition || "Condition unavailable" }} ·
              {{ row.origins.join(", ") }} · Identified
              {{ row.identified_at | siteDate }}
            </p>
            <p>
              Finding · {{ label(row.finding) }} {{ row.finding_detail }} ·
              <app-basis-label basis="recorded"
                >Lifetime {{ row.forecast_result }}</app-basis-label
              >
            </p>
            @if (row.history.length) {
              <details>
                <summary>Review history ({{ row.history.length }})</summary>
                @for (revision of row.history; track $index) {
                  <p>
                    {{ revision.recorded_at | siteDate }} ·
                    {{ label(revision.warning_result) }} ·
                    {{ revision.correction_reason || "Original review" }}
                  </p>
                }
              </details>
            }
            @if (row.review_id && can("pm.review.record", row.asset_group_id)) {
              <button (click)="openCorrection(row)">
                Correct review for {{ row.tag }}
              </button>
            }
          </article>
        } @empty {
          <p>No warnings match these filters.</p>
        }
      </section>
      <section class="panel">
        <h2>Remaining-life outcomes</h2>
        <div class="metrics">
          @if (v.life.percentage !== null) {
            <span
              ><strong>{{ v.life.percentage | number: "1.0-2" }}%</strong>Within
              range</span
            >
          }
          <span>{{ v.life.eligible }} eligible</span
          ><span>{{ v.life.counts["before"] }} before</span
          ><span>{{ v.life.counts["within"] }} within</span>
          <span>{{ v.life.counts["after"] }} after</span
          ><span>{{ v.life.excluded }} unverified · excluded</span>
        </div>
        <p>
          Only measured crossings count. Early repair or replacement can confirm
          a warning while leaving the lifetime unverified.
        </p>
        @for (item of v.life.items; track item.alert_id) {
          <article>
            <h3>
              {{ item.tag }} · {{ item.component }} ·
              <app-basis-label basis="recorded">{{
                item.forecast_result
              }}</app-basis-label>
            </h3>
            @if (item.issued_at) {
              <p>
                <app-basis-label basis="recorded"
                  >Issue {{ item.forecast_version }}</app-basis-label
                >
                · {{ item.issued_at | siteDate }} · {{ item.method }} ·
                {{ item.condition || "Condition unavailable" }}
              </p>
              @if (item.model_version) {
                <p>
                  Model v{{ item.version }} · {{ item.model_version }} · Cohort
                  {{ item.cohort || "Unavailable" }} · Calibration
                  {{ item.calibration || "Unavailable" }}
                </p>
              }
              <app-basis-label basis="estimated"
                >Range {{ item.early }}–{{ item.late }} h · Expected
                {{ item.expected }} h</app-basis-label
              >
            } @else {
              <p>No eligible issue in force</p>
            }
            @if (item.usage !== null) {
              <p>
                Observed crossing {{ item.crossing_observed_at | siteDate }} ·
                {{ item.crossing_usage }} h less {{ item.issued_usage }} h at
                issue = {{ item.usage }} h
              </p>
            } @else {
              <p>No measured crossing with usage.</p>
            }
            <p>
              Finding · {{ label(item.finding) }} · Warning
              {{ label(item.warning_result) }}
            </p>
          </article>
        } @empty {
          <p>No lifetime cases match these filters.</p>
        }
      </section>
      <section class="panel">
        <h2>Independent faults</h2>
        <p>
          {{ v.missed.counts["missed"] }} missed ·
          {{ v.missed.counts["prior_warning"] }} with an earlier warning. These
          cases are separate from the filtered confirmation rate.
        </p>
        @if (session.can("pm.review.record")) {
          <button (click)="openFault()">Record independent fault</button>
        }
        @for (item of v.missed.items; track item.id) {
          <article>
            <h3>
              {{ item.tag }} · {{ item.name }} ·
              {{ item.prior_alert_id ? "Prior warning" : "Missed" }}
            </h3>
            <p>{{ item.occurred_at | siteDate }} · {{ item.description }}</p>
            @if (item.prior_alert_id) {
              <a [routerLink]="['/pm/alerts', item.prior_alert_id]"
                >View earlier warning</a
              >
            }
          </article>
        }
      </section>
      @if (session.can("pm.review.record")) {
        <dialog #faultDialog aria-labelledby="fault-heading">
          <form class="stack" #entry="ngForm" (ngSubmit)="record(faultDialog)">
            <h2 id="fault-heading">Record independent fault</h2>
            <label
              >Component<select
                required
                name="component"
                [(ngModel)]="fault.component_id"
              >
                <option value="">Choose equipment and component</option>
                @for (m of v.missed.components; track m.id) {
                  @if (can("pm.review.record", m.asset_group_id)) {
                    <option [value]="m.id">{{ m.tag }} · {{ m.name }}</option>
                  }
                }
              </select></label
            >
            <label
              >Occurred in India<input
                type="datetime-local"
                name="occurred"
                required
                [(ngModel)]="fault.occurred_at"
            /></label>
            <label
              >Description<textarea
                required
                name="description"
                maxlength="1000"
                [(ngModel)]="fault.description"
              ></textarea>
            </label>
            @if (failure()) {
              <p role="alert">{{ failure() }}</p>
            }
            <div class="toolbar">
              <button type="button" (click)="faultDialog.close()">
                Cancel
              </button>
              <button
                [disabled]="
                  !entry.valid ||
                  !fault.description.trim() ||
                  busy() ||
                  !ready()
                "
              >
                Record fault
              </button>
            </div>
          </form>
        </dialog>
        <dialog #correction aria-labelledby="correction-heading">
          <form class="stack" #change="ngForm" (ngSubmit)="correct(correction)">
            <h2 id="correction-heading">
              Correct warning review · {{ selected?.tag }}
            </h2>
            <label
              >Review outcome<select
                name="outcome"
                required
                [(ngModel)]="amend.warning_result"
              >
                <option value="confirmed">Confirmed</option>
                <option value="different_or_absent">Different or absent</option>
                <option value="awaiting">Awaiting</option>
              </select></label
            >
            <label
              >Reason<textarea
                required
                name="reason"
                maxlength="1000"
                [(ngModel)]="amend.reason"
              ></textarea>
            </label>
            @if (failure()) {
              <p role="alert">{{ failure() }}</p>
            }
            <div class="toolbar">
              <button type="button" (click)="correction.close()">Cancel</button>
              <button
                [disabled]="
                  !change.valid || !amend.reason.trim() || busy() || !ready()
                "
              >
                Save correction
              </button>
            </div>
          </form>
        </dialog>
      }
    }
  `,
})
export class ReviewsPageComponent extends InsightPage<ReviewSet> {
  filters = empty();
  query: Record<string, string> = {};
  fault = draft();
  selected?: Review;
  amend = { warning_result: "awaiting" as Result, reason: "" };
  readonly models = signal<Review[]>([]);
  readonly cohorts = signal<string[]>([]);
  readonly calibrations = signal<string[]>([]);
  constructor() {
    super();
    this.watch(
      [
        "alert",
        "job",
        "prediction_review",
        "independent_fault",
        "forecast",
        "outcome",
        "import_batch",
      ],
      async (opts) => {
        const options = { ...opts, query: this.query };
        const [warnings, life, missed] = await Promise.all([
          this.api.get("/api/v1/pm/reviews/warnings", options),
          this.api.get("/api/v1/pm/reviews/forecasts", options),
          this.api.get("/api/v1/pm/reviews/missed", opts),
        ]);
        const data = { warnings, life, missed } as unknown as ReviewSet;
        if (!opts.signal.aborted && !Object.keys(options.query).length) {
          const all = [...data.warnings.items, ...data.life.items];
          this.models.set([
            ...new Map(
              all
                .filter((i) => i.model_version)
                .map((i) => [i.model_version, i]),
            ).values(),
          ]);
          this.cohorts.set([
            ...new Set(all.map((i) => i.cohort).filter(Boolean)),
          ]);
          this.calibrations.set([
            ...new Set(all.map((i) => i.calibration).filter(Boolean)),
          ]);
        }
        return data;
      },
    );
    void this.refresh();
  }
  label(value: string | null) {
    return value?.replaceAll("_", " ") || "Awaiting inspection";
  }
  apply() {
    this.query = compact({ ...this.filters });
    this.state.clear();
    void this.refresh();
  }
  reset() {
    this.filters = empty();
    this.apply();
  }
  private readonly editDialog =
    viewChild<ElementRef<HTMLDialogElement>>("correction");
  private readonly newDialog =
    viewChild<ElementRef<HTMLDialogElement>>("faultDialog");
  openFault() {
    this.failure.set("");
    this.newDialog()?.nativeElement.showModal();
  }
  openCorrection(row: Review) {
    this.selected = row;
    this.failure.set("");
    this.amend = { warning_result: row.warning_result, reason: "" };
    this.editDialog()?.nativeElement.showModal();
  }
  record(dialog: HTMLDialogElement) {
    if (
      !this.fault.occurred_at ||
      !Number.isFinite(Date.parse(this.fault.occurred_at + "+05:30"))
    ) {
      this.failure.set("Enter a valid date and time.");
      return;
    }
    const body = {
      ...this.fault,
      occurred_at: toInstant(this.fault.occurred_at),
    };
    return this.submit(body, async (key) => {
      await this.api.post("/api/v1/pm/independent-faults", body, { key });
      this.fault = draft();
      dialog.close();
      this.notice.set("Fault recorded.");
    });
  }
  correct(dialog: HTMLDialogElement) {
    const id = this.selected?.review_id;
    if (!id) return;
    const body = { ...this.amend };
    return this.submit([id, body], async (key) => {
      await this.api.post("/api/v1/pm/reviews/{id}/corrections", body, {
        key,
        id,
      });
      dialog.close();
      this.notice.set("Correction recorded. Earlier review retained.");
    });
  }
}
