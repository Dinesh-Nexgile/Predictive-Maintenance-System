import { Component, inject } from "@angular/core";
import { ReactiveFormsModule } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { ApiClient } from "../core/api";
import { Types } from "../core/session";
import { DataTableComponent, SiteDatePipe } from "../shared/display";
import { live, Queue, WorkStatusComponent } from "./work";

type Entry = Types["AuditView"];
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
        ? v
        : JSON.stringify(v, null, 2);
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
    ReactiveFormsModule,
    RouterLink,
    DataTableComponent,
    SiteDatePipe,
    WorkStatusComponent,
  ],
  styles: [
    `
      pre {
        white-space: pre-wrap;
        overflow-wrap: anywhere;
        min-width: 8rem;
        max-width: 36rem;
        margin: 0;
      }
      li {
        margin-block: 0.75rem;
      }
      details {
        overflow-wrap: anywhere;
      }
      ol {
        padding: 0;
        list-style: none;
      }
    `,
  ],
  template: `<h1>Decision history</h1>
    <button type="button" (click)="refresh()">Refresh</button>
    <p>
      Operational records for your assigned groups, newest entry first. Times
      use Asia/Kolkata.
    </p>
    <form class="actions" [formGroup]="filters" (ngSubmit)="apply()">
      <label>Asset tag or ID<input formControlName="asset" /></label>
      <label>Job code or ID<input formControlName="job" /></label>
      <label>Actor username or ID<input formControlName="actor" /></label>
      <label>Action contains<input formControlName="action" /></label>
      <button type="submit">Apply filters</button>
      <button type="button" (click)="filters.reset(); apply()">
        Clear filters
      </button>
    </form>
    <app-work-status [page]="this" />
    @if (data(); as page) {
      <p role="status">{{ page.total }} authorized records</p>
      <div class="actions">
        @if (query["cursor"]) {
          <button (click)="apply()">Newest entries</button>
        }
        @if (page.next_cursor) {
          <button (click)="apply(page.next_cursor)">Older entries</button>
        }
        <button
          type="button"
          disabled
          title="Reporting is scheduled for a later wave"
        >
          Scoped export pending
        </button>
      </div>
      <ol aria-label="Maintenance decisions">
        @for (entry of page.items; track entry.seq) {
          <li class="panel" [id]="'event-' + entry.seq">
            <h2>{{ entry.action }} · #{{ entry.seq }}</h2>
            <strong>{{ entry.actor ?? "System" }}</strong> · {{ roles(entry) }}
            <p>
              Recorded {{ entry.occurred_at | siteDate }}<br />Synthetic time
              {{ entry.synthetic_at | siteDate }}
            </p>
            <p>{{ entry.object_type }} · {{ entry.object_id }}</p>
            @if (entry.reason) {
              <p>Reason · {{ entry.reason }}</p>
            }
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
                  >Superseded completion · {{ id }}</a
                >
              }
            </div>
            <details>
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
                        <td>
                          <pre>{{ row.before }}</pre>
                        </td>
                        <td>
                          <pre>{{ row.after }}</pre>
                        </td>
                      </tr>
                    }
                  </tbody>
                </table></app-data-table
              >
            </details>
          </li>
        } @empty {
          <li>No authorized records match these filters.</li>
        }
      </ol>
    }`,
})
export class DecisionsPageComponent extends Queue<Entry> {
  private readonly api = inject(ApiClient);
  readonly filters = this.formBuilder.group({
    asset: "",
    job: "",
    actor: "",
    action: "",
  });
  readonly fields = fields;
  roles(row: Entry) {
    const roles = row.new?.["actor_roles"];
    return Array.isArray(roles) ? roles.join(", ") : "Role not recorded";
  }
  prior(row: Entry) {
    const command = row.new?.["command"] as Record<string, unknown> | undefined;
    return command?.["supersedes_id"] as string | undefined;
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
      (query, options) =>
        this.api.get("/api/v1/pm/history", { query, ...options }),
    );
  }
}
