import { GlyphComponent } from "../core/login-machine";
import { PageRefreshDirective } from "../shared/page-refresh";
import { StatusDistributionComponent } from '../shared/metrics';
import { Component, signal, viewChild, ElementRef, inject, input, resource } from "@angular/core";
import { FormsModule } from "@angular/forms";
import { DecimalPipe } from "@angular/common";
import { RouterLink } from "@angular/router";
import { SiteDatePipe, BasisLabelComponent } from "../shared/display";
import { InsightPage } from "./insights";
import { live, toInstant, WorkStatusComponent } from "./work";
import { compact } from "./assets";
import { LifeGaugeComponent } from "./result-gauges";
import { wholeHours } from "./model-metrics";
import { recordLabel } from "../shared/record-label";
import { ApiClient } from "../core/api";
import { BeforeAfterChartComponent } from "./jobs";
import { Job, Outcome, PmJobService } from "./job-service";

type Result = "confirmed" | "different_or_absent" | "awaiting";
const lifetimeOutcomes: Record<string, string> = {
  before: "before range",
  within: "within range",
  after: "after range",
};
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
  early: number | null;
  expected: number | null;
  late: number | null;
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

export function measuredLife(item: Pick<Review, 'forecast_result' | 'expected' | 'usage' | 'early' | 'late'>) {
  const { expected, usage, early, late } = item;
  if (!['before', 'within', 'after'].includes(item.forecast_result) ||
    expected == null || usage == null || expected < 0 || usage < 0) return null;
  const range = early != null && late != null && early >= 0 && early <= expected && expected <= late;
  const scale = Math.max(expected, usage, range ? late : 0) || 1;
  return {
    expected, usage, difference: Math.abs(usage - expected),
    estimate: expected * 100 / scale, observed: usage * 100 / scale,
    start: range ? early * 100 / scale : 0, width: range ? (late - early) * 100 / scale : 0,
  };
}

@Component({
  selector: 'app-repair-review',
  imports: [BeforeAfterChartComponent, SiteDatePipe, RouterLink],
  template: `
    <details (toggle)="expanded.set(panel.open)" #panel>
      <summary>Repair results and repeat warnings</summary>
      @if (repair.isLoading()) {
        <p>Loading repair readings…</p>
      } @else if (repair.error()) {
        <p>Repair details could not be loaded.</p>
        <button type="button" (click)="repair.reload()">Try again</button>
      } @else if (repair.value(); as result) {
        <a [routerLink]="['/pm/jobs', result.job.id]">{{ result.job.code }} · {{ result.job.action_name }}</a>
        @if (result.outcome; as outcome) {
          <p>{{ outcome.basis.reason }}</p>
          @if (outcome.status === 'resolved') {
            @if (result.repeat; as alert) {
              <p>Same issue reported again
                <a [routerLink]="['/pm/alerts', alert.alert_id]"><time [attr.datetime]="alert.identified_at">{{ alert.identified_at | siteDate }}</time></a>
              </p>
            } @else { <p>No repeat warning for this issue in the current review results since resolution.</p> }
          } @else { <p>Resolution has not been verified.</p> }
          <app-before-after [basis]="outcome.basis" />
        } @else { <p>Post-repair checks are unavailable.</p> }
      } @else if (expanded()) { <p>No completed job linked to this warning.</p> }
    </details>
  `,
})
class RepairReviewComponent {
  readonly item = input.required<Review>();
  readonly warnings = input.required<Review[]>();
  readonly expanded = signal(false);
  private readonly api = inject(ApiClient);
  private readonly jobs = inject(PmJobService);
  readonly repair = resource({
    params: () => this.expanded() ? { row: this.item(), warnings: this.warnings() } : undefined,
    loader: async ({params: {row, warnings}, abortSignal: signal}) => {
      const detail = await this.api.get('/api/v1/pm/alerts/{id}', {id:row.alert_id, signal});
      const linked = (detail.jobs as unknown as Pick<Job, 'id'|'status'>[]).find(j => j.status === 'completed');
      if (!linked || detail.component_id !== row.component_id) return null;
      const job = await this.jobs.detail(linked.id, {signal, background:false});
      if (job.alert_id !== row.alert_id || job.component_id !== row.component_id) return null;
      const outcome = job.outcomes[0] as unknown as Outcome & {overridden_by?: string} | undefined;
      if (!outcome?.basis || outcome.overridden_by) return {job, outcome:null, repeat:null};
      const repeat = warnings.filter(w => w.component_id === row.component_id && w.issue_group === row.issue_group &&
        w.alert_id !== row.alert_id && Date.parse(w.identified_at) > Date.parse(outcome.assessed_at))
        .sort((a, b) => a.identified_at.localeCompare(b.identified_at))[0];
      return {job, outcome, repeat};
    },
  });
}

@Component({
  selector: "app-reviews",
  imports: [
    GlyphComponent,
    PageRefreshDirective,
    StatusDistributionComponent,
    FormsModule,
    RouterLink,
    DecimalPipe,
    WorkStatusComponent,
    SiteDatePipe,
    BasisLabelComponent,
    LifeGaugeComponent,
    RepairReviewComponent,
  ],
  providers: live,
  styleUrls: ["./insights.css", "./reviews.css"],
  templateUrl: "./reviews.html",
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
  readonly wholeHours = wholeHours;
  readonly measuredLife = measuredLife;
  readonly lifetimeOutcomes = lifetimeOutcomes;
  filterName(value: string, category: string, index: number) {
    return recordLabel(value) === value ? value : `${category} ${index + 1}`;
  }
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
  displayName(value: string | null) {
    const text = value?.replaceAll("_", " ") || "Unavailable";
    return text.charAt(0).toUpperCase() + text.slice(1);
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
