import { PageRefreshDirective } from "../shared/page-refresh";
import { ReportActionComponent } from './reports';
import { Component, inject } from "@angular/core";
import { ReactiveFormsModule } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { ApiClient } from "../core/api";
import { Types } from "../core/session";
import { DataTableComponent, SiteDatePipe } from "../shared/display";
import { recordLabel } from "../shared/record-label";
import { words } from "./assets";
import { live, Queue, WorkStatusComponent } from "./work";

type Entry = Types["AuditView"];
const actionLabels: Readonly<Record<string, string>> = {
  "action.approve": "Maintenance action approved",
  "alert.confirmed": "Alert confirmed",
  "anomaly.resolved": "Anomaly resolved",
  "booking.confirm": "Service booking confirmed",
  "forecast.issue": "Forecast issued",
  "job.completed": "Job completed",
  "job.corrected": "Job completion corrected",
  "outcome.assessed": "Maintenance outcome assessed",
  "recommendation.issue": "Recommendation issued",
  "work.started": "Maintenance work started",
};
const planningLabels: Readonly<Record<string, string>> = {
  windows: "Service window",
  downtime: "Planned downtime",
  minimums: "Readiness minimum",
  commitments: "Commitment",
  stock: "Part stock",
  deliveries: "Part delivery",
  crew: "Crew capacity",
};

function actionTitle(entry: Entry) {
  if (entry.action === "planning.update" || entry.action === "planning.create") {
    const resource = planningLabels[entry.object_type] ?? "Planning record";
    return resource + (entry.action === "planning.update" ? " updated" : " added");
  }
  return actionLabels[entry.action] ?? words(entry.action.replaceAll(".", " "));
}

function isProjection(entry: Entry) {
  return entry.object_type === 'forecast';
}

export function fields(entry: Entry) {
  const compare = (snapshot: Record<string, unknown> | null | undefined) => {
    const { command, ...rest } = snapshot ?? {};
    if (command && typeof command === "object")
      for (const [key, value] of Object.entries(command))
        rest["command." + key] = value;
    return rest;
  };
  const before = compare(entry.previous),
    after = compare(entry.new);
  const display = (v: unknown) =>
    v == null
      ? "Not recorded"
      : typeof v === "string"
        ? recordLabel(v)
        : recordLabel(JSON.stringify(v, null, 2));
  return [...new Set([...Object.keys(before), ...Object.keys(after)])]
    .filter((k) => k !== "actor_roles")
    .map((key) => ({
      key,
      before: display(before[key]),
      after: display(after[key]),
    }));
}

@Component({
  selector: "app-decisions-page",
  providers: live,
  imports: [
    PageRefreshDirective,
    ReportActionComponent,
    ReactiveFormsModule,
    RouterLink,
    DataTableComponent,
    SiteDatePipe,
    WorkStatusComponent,
  ],
  styleUrl: "./decisions.css",
  template: `
    <header class="page-header">
      <h1>Decision history</h1>
      <button type="button" appPageRefresh>Refresh</button>
    </header>
    <form class="panel history-filters" aria-label="Filter decision history" [formGroup]="filters" (ngSubmit)="apply()">
      <label class="history-view">History view
        <select formControlName="view">
          <option value="">Maintenance decisions</option>
          <option value="all">All activity</option>
        </select>
      </label>
      <label>Asset tag or ID<input formControlName="asset" /></label>
      <label>Job code or ID<input formControlName="job" /></label>
      <label>Actor username or ID<input formControlName="actor" /></label>
      <label>Action contains<input formControlName="action" /></label>
      <div class="history-filter-actions">
        <button type="submit" class="primary">Apply filters</button>
        <button type="button" (click)="filters.reset(); apply()">Clear filters</button>
      </div>
    </form>
    <app-work-status [page]="this" />
    @if (data(); as page) {
      <section class="panel history-log" aria-labelledby="history-entries-title">
        <header class="history-log-header">
          <div class="history-log-title">
            <h2 id="history-entries-title">History entries</h2>
            <span class="tag" role="status">{{ page.items.length }} {{ page.items.length === 1 ? 'entry' : 'entries' }} shown</span>
          </div>
          <app-report-action hostPage="history" />
        </header>
      <ol aria-label="Maintenance decisions" role="list">
        @for (entry of page.items; track entry.seq) {
          <li class="history-entry" [id]="'event-' + entry.seq">
            <details>
              <summary class="history-entry-toggle">
                @let projection = isProjection(entry);
                <span class="history-entry-icon" [class.forecast]="projection" aria-hidden="true">
                  <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5"
                    stroke-linecap="round" stroke-linejoin="round" focusable="false">
                    @if (projection) {
                      <path d="M3 15h14M4 12l4-4 3 2 5-5m-4 0h4v4" />
                    } @else {
                      <path d="M5 3h7l3 3v11H5zM8 9h4m-4 4h4" />
                    }
                  </svg>
                </span>
                <span class="history-entry-title">
                  {{ actionTitle(entry) }}
                </span>
                <time class="history-entry-time" [attr.datetime]="entry.occurred_at">
                  {{ entry.occurred_at | siteDate }}
                </time>
                <span class="history-chevron" aria-hidden="true"></span>
              </summary>
              <div class="history-entry-body">
                <dl class="history-fields history-recorded">
                  <div>
                    <dt>Recorded by</dt>
                    <dd>{{ entry.actor ?? "System" }}<small>{{ roles(entry) }}</small></dd>
                  </div>
                  <div>
                    <dt>Recorded at</dt>
                    <dd><time [attr.datetime]="entry.occurred_at">{{ entry.occurred_at | siteDate }}</time></dd>
                  </div>
                  <div>
                    <dt>Simulation time</dt>
                    <dd><time [attr.datetime]="entry.synthetic_at">{{ entry.synthetic_at | siteDate }}</time></dd>
                  </div>
                </dl>
                <dl class="history-fields history-metadata">
                  <div>
                    <dt>Related record</dt>
                    <dd>{{ recordType(entry.object_type) }}</dd>
                  </div>
                  <div>
                    <dt>Action code</dt>
                    <dd><code>{{ entry.action }}</code></dd>
                  </div>
                  <div>
                    <dt>Entry number</dt>
                    <dd>{{ entry.seq }}</dd>
                  </div>
                  @if (entry.reason) {
                    <div class="history-reason">
                      <dt>Reason</dt>
                      <dd>{{ entry.reason }}</dd>
                    </div>
                  }
                </dl>
                <div class="actions">
                  @if (entry.object_type === "alert") {
                    <a [routerLink]="['/pm/alerts', entry.object_id]">Open alert</a>
                  }
                  @if (entry.object_type === "job") {
                    <a [routerLink]="['/pm/jobs', entry.object_id]">Open job</a>
                  }
                  @if (entry.new?.["asset_id"]; as id) {
                    <a [routerLink]="['/pm/assets', id]">Open equipment</a>
                  }
                  @if (prior(entry); as id) {
                    <a
                      [routerLink]="['/pm/jobs', entry.object_id]"
                      [fragment]="'completion-' + id"
                      >Superseded completion</a
                    >
                  }
                </div>
                <details class="history-comparison">
                  <summary>Compare previous and new values</summary>
                  <app-data-table [label]="'Changes for entry ' + entry.seq">
                    <table>
                      <thead>
                        <tr>
                          <th>Field</th>
                          <th>Previous</th>
                          <th>New</th>
                        </tr>
                      </thead>
                      <tbody>
                        @for (row of fields(entry); track row.key) {
                          <tr>
                            <th>{{ row.key }}</th>
                            <td><pre>{{ row.before }}</pre></td>
                            <td><pre>{{ row.after }}</pre></td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </app-data-table>
                </details>
              </div>
            </details>
          </li>
        } @empty {
          <li class="history-empty">No authorized records match these filters.</li>
        }
      </ol>
      @if (page.next_cursor || query["cursor"]) {
        @let position = pagePosition();
        <div class="actions history-pagination" role="group" aria-label="Decision history pagination">
          @if (position.number !== undefined && page.items.length) {
            <span role="status">Page {{ position.number }}</span>
          }
          @if (query["cursor"] && position.previousCursor === undefined) {
            <button type="button" (click)="apply()">Newest entries</button>
          } @else {
            <button type="button" [disabled]="!query['cursor']" (click)="apply(position.previousCursor)">
              Previous
            </button>
          }
          <button type="button" [disabled]="!page.next_cursor" (click)="nextPage(page.next_cursor)">
            Next
          </button>
        </div>
      }
      </section>
    }`,
})
export class DecisionsPageComponent extends Queue<Entry> {
  private readonly api = inject(ApiClient);
  private readonly pageSize = 5;
  private readonly positions = new Map<string, { number?: number; previousCursor: string }>();
  readonly filters = this.formBuilder.group({
    view: "",
    asset: "",
    job: "",
    actor: "",
    action: "",
  });
  readonly fields = fields;
  readonly recordType = words;
  readonly actionTitle = actionTitle;
  readonly isProjection = isProjection;
  roles(row: Entry) {
    const roles = row.new?.["actor_roles"];
    return Array.isArray(roles) ? roles.join(", ") : "Role not recorded";
  }
  prior(row: Entry) {
    const command = row.new?.["command"] as Record<string, unknown> | undefined;
    return command?.["supersedes_id"] as string | undefined;
  }
  private pageKey(cursor: string) {
    return JSON.stringify({ ...this.query, cursor });
  }
  pagePosition(): { number?: number; previousCursor?: string } {
    const cursor = this.query["cursor"];
    return cursor ? (this.positions.get(this.pageKey(cursor)) ?? {}) : { number: 1 };
  }
  nextPage(cursor: string | null) {
    if (!cursor) return;
    const { number } = this.pagePosition();
    this.positions.set(this.pageKey(cursor), {
      number: number === undefined ? undefined : number + 1,
      previousCursor: this.query["cursor"] ?? "",
    });
    this.apply(cursor);
  }
  constructor() {
    super();
    this.start(
      this.filters,
      [
        "alert",
        "job",
        "action_decision",
        "recommendation",
        "booking",
        "outcome",
        "subsystem",
        "cost_assumption",
        "cost_comparison",
        "component",
        "asset",
        "allocation",
        "anomaly",
        "forecast",
        "shared_stop",
        "schedule_evaluation",
      ],
      ({ view, ...query }, options) =>
        this.api.get("/api/v1/pm/history", {
          query: { ...query, limit: String(this.pageSize), decisions_only: String(view !== "all") },
          ...options,
        }),
    );
  }
}
