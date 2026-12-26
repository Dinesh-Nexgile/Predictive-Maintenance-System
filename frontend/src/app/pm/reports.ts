import { HttpClient, HttpResponse } from "@angular/common/http";
import {
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from "@angular/core";
import { FormBuilder, ReactiveFormsModule, Validators } from "@angular/forms";
import { firstValueFrom, fromEvent, takeUntil } from "rxjs";
import { ApiClient, ProblemHandler } from "../core/api";
import { SessionStore, Types } from "../core/session";
import { FieldErrorComponent, SiteDatePipe } from "../shared/display";
import { siteInput, siteTime, toInstant } from "./work";

type State = Types["ReportState"];
type Selection = Types["ReportRequest"];
type Kind = Selection["kind"];
type Group = { id: string; name: string };
type Scheduled = { selection: Selection; groups: string; ids: string[] };
export const reportKinds = {
  assets: ["health", "sensors", "anomalies", "rul", "recommendations", "model"],
  readiness: ["schedule", "completion", "readiness", "summary"],
  costs: ["downtime", "savings"],
  history: ["history"],
  summary: ["summary"],
} as const satisfies Record<string, readonly Kind[]>;
const names: Record<Kind, string> = {
  health: "Equipment health",
  sensors: "Sensor readings and gaps",
  anomalies: "Warning history",
  rul: "Remaining useful life",
  recommendations: "Recommendations and decisions",
  model: "Model evaluation by profile",
  schedule: "Schedule and resources",
  completion: "Completed work and checks",
  readiness: "Readiness and projections",
  summary: "Journey summary",
  downtime: "Observed downtime",
  savings: "Estimated savings",
  history: "Decision history",
};

export async function verifiedFile(
  status: State,
  response: HttpResponse<ArrayBuffer>,
): Promise<Blob> {
  const bytes = response.body;
  const mime = status.format === "pdf" ? "application/pdf" : "text/csv";
  const header = (key: string) => response.headers.get(key);
  if (
    status.state !== "ready" ||
    status.data_origin !== "synthetic" ||
    !bytes?.byteLength ||
    !status.digest ||
    status.digest !== header("X-Content-SHA256") ||
    status.size !== bytes.byteLength ||
    String(status.size) !== header("Content-Length") ||
    header("X-Data-Origin") !== "synthetic" ||
    header("Content-Type")?.split(";")[0].trim().toLowerCase() !== mime
  )
    throw Error("Invalid response");
  const digest = Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    (b) => b.toString(16).padStart(2, "0"),
  ).join("");
  if (digest !== status.digest) throw Error("Invalid digest");
  return new Blob([bytes], { type: mime });
}

@Component({
  selector: "app-report-download",
  imports: [SiteDatePipe],
  template: `
    <div aria-live="polite">
      @if (status(); as item) {
        <p>
          {{ names[item.kind] }} · {{ item.format.toUpperCase() }} · As of
          {{ item.as_of | siteDate }}
        </p>
        @switch (item.state) {
          @case ("queued") {
            <p>Queued for local rendering</p>
          }
          @case ("failed") {
            <p role="alert">
              Rendering failed. Create another report to try again.
            </p>
          }
          @case ("ready") {
            <div class="actions">
              <span>Ready · {{ item.size }} bytes</span>
              <button
                type="button"
                (click)="download(item)"
                [disabled]="busy()"
              >
                {{
                  busy()
                    ? "Verifying file…"
                    : "Download " + item.format.toUpperCase()
                }}
              </button>
            </div>
          }
        }
      } @else if (!error()) {
        <p>Checking report…</p>
      }
    </div>
    @if (error()) {
      <p role="alert">{{ error() }}</p>
      @if (retry()) {
        <button type="button" (click)="poll()">Check again</button>
      }
    }
  `,
})
export class ReportDownloadComponent {
  readonly reportId = input.required<string>();
  readonly ready = output<State>();
  readonly denied = output<void>();
  readonly names = names;
  readonly status = signal<State | null>(null);
  readonly busy = signal(false);
  readonly error = signal("");
  readonly retry = signal(false);
  private readonly api = inject(ApiClient);
  private readonly http = inject(HttpClient);
  private readonly problems = inject(ProblemHandler);
  private readonly session = inject(SessionStore);
  private readonly epoch = this.session.epoch();
  private cancel = new AbortController();
  private timer?: ReturnType<typeof setTimeout>;
  private lastSuccess = "";

  constructor() {
    effect((cleanup) => {
      const id = this.reportId();
      const epoch = this.session.epoch();
      this.cancel = new AbortController();
      this.status.set(null);
      this.error.set("");
      this.busy.set(false);
      this.lastSuccess = "";
      if (id && epoch === this.epoch) untracked(() => void this.poll());
      cleanup(() => this.stop());
    });
  }

  private stop() {
    this.cancel.abort();
    clearTimeout(this.timer);
  }

  private allowed() {
    return (
      this.epoch === this.session.epoch() && this.session.can("pm.asset.read")
    );
  }

  private failed(e: unknown, download = false) {
    const status = this.problems.parse(e).status;
    if (!this.allowed() || [401, 403, 404].includes(status)) {
      this.stop();
      this.status.set(null);
      this.retry.set(false);
      this.error.set("This report is no longer available.");
      this.denied.emit();
      return;
    }
    this.error.set(
      download
        ? "File verification failed. No file was saved."
        : "Could not check the report." +
            (this.lastSuccess ? " Last checked " + this.lastSuccess : ""),
    );
    this.retry.set(!download);
  }

  async poll() {
    const signal = this.cancel.signal;
    if (signal.aborted || !this.allowed()) return;
    this.retry.set(false);
    if (!document.hidden) {
      try {
        const next = await this.api.get("/api/v1/pm/reports/{id}", {
          id: this.reportId(),
          signal,
          background: true,
        });
        if (signal.aborted || !this.allowed()) return;
        if (
          next.report_id !== this.reportId() ||
          next.data_origin !== "synthetic"
        )
          throw Error("Report mismatch");
        this.status.set(next);
        this.error.set("");
        this.lastSuccess = new Date().toISOString();
        if (next.state === "ready") this.ready.emit(next);
        if (next.state !== "queued") return;
      } catch (e) {
        if (!signal.aborted) this.failed(e);
        return;
      }
    }
    this.timer = setTimeout(() => void this.poll(), 1200);
  }

  async download(item: State) {
    const signal = this.cancel.signal;
    if (
      !this.allowed() ||
      signal.aborted ||
      this.busy() ||
      item.state !== "ready"
    )
      return;
    this.busy.set(true);
    this.error.set("");
    try {
      const url =
        "/api/v1/pm/reports/" + encodeURIComponent(item.report_id) + "/file";
      const response = await firstValueFrom(
        this.http
          .get(url, { responseType: "arraybuffer", observe: "response" })
          .pipe(takeUntil(fromEvent(signal, "abort"))),
      );
      const blob = await verifiedFile(item, response);
      if (signal.aborted || !this.allowed()) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "synthetic-" + item.kind + "." + item.format;
      try {
        link.click();
      } finally {
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      }
    } catch (e) {
      if (!signal.aborted) this.failed(e, true);
    } finally {
      if (!signal.aborted) this.busy.set(false);
    }
  }
}

@Component({
  selector: "app-report-action",
  styles: `
    :host {
      display: block;
      min-width: 0;
      max-width: 100%;
      overflow-wrap: anywhere;
    }
    select,
    input {
      min-width: 0;
      max-width: 100%;
      width: 100%;
    }
    select[multiple] {
      height: auto;
    }
  `,
  imports: [
    FieldErrorComponent,
    ReactiveFormsModule,
    ReportDownloadComponent,
    SiteDatePipe,
  ],
  template: `
    @if (allowed()) {
      <details class="panel" #panel (toggle)="open(panel.open)">
        <summary>Export a report</summary>
        @if (loading()) {
          <p role="status">Loading permitted groups…</p>
        }
        @if (notice()) {
          <p role="alert">{{ notice() }}</p>
        }
        @if (clock()) {
          <p>
            Synthetic time · {{ clock() | siteDate }}. Use site time for the
            period and cutoff.
          </p>
        }
        @if (groups().length) {
          <form [formGroup]="form" (ngSubmit)="submit()">
            <div class="pm-fields">
              <label
                >Report kind
                <select formControlName="kind">
                  @for (kind of kinds(); track kind) {
                    <option [value]="kind">{{ names[kind] }}</option>
                  }
                </select>
              </label>
              <label
                >File format
                <select formControlName="format">
                  <option value="pdf">PDF</option>
                  <option value="csv">CSV</option>
                </select>
              </label>
              <div>
                <label
                  >Report groups
                  <select
                    formControlName="scope_ids"
                    multiple
                    [size]="groups().length > 5 ? 5 : groups().length + 1"
                  >
                    @for (group of groups(); track group.id) {
                      <option [value]="group.id">{{ group.name }}</option>
                    }
                  </select>
                </label>
                <app-field-error
                  [control]="form.controls.scope_ids"
                  message="Select at least one permitted group."
                />
              </div>
              @for (field of fields; track field.key) {
                <div>
                  <label
                    >{{ field.label }}
                    <input
                      type="datetime-local"
                      step="1"
                      [formControlName]="field.key"
                  /></label>
                  <app-field-error
                    [control]="form.controls[field.key]"
                    message="Enter a valid date and time."
                  />
                </div>
              }
            </div>
            <div class="actions">
              <button type="submit" [disabled]="sending() || loading()">
                {{ sending() ? "Creating…" : "Create report" }}
              </button>
              <button type="button" (click)="refresh()" [disabled]="loading()">
                Refresh groups and clock
              </button>
            </div>
          </form>
        } @else if (!loading()) {
          @if (!notice()) {
            <p>No permitted groups for this report.</p>
          }
          <button type="button" (click)="refresh()">Retry groups</button>
        }
        @if (scheduled(); as job) {
          <h3>Frozen selection</h3>
          <p>
            {{ job.groups }} · {{ job.selection.from_at | siteDate }} to
            {{ job.selection.to_at | siteDate }}
          </p>
          <p>Cutoff {{ job.selection.as_of | siteDate }}</p>
          @for (id of job.ids; track id) {
            <app-report-download
              [reportId]="id"
              (denied)="discard()"
              (ready)="paired.set(true)"
            />
          }
          <div class="actions">
            @if (paired() && job.ids.length === 1) {
              <button type="button" [disabled]="sending()" (click)="pair(job)">
                Create matching
                {{ job.selection.format === "pdf" ? "CSV" : "PDF" }}
              </button>
            }
            <button type="button" (click)="dismiss()">
              Dismiss and stop checking
            </button>
          </div>
        }
      </details>
    }
  `,
})
export class ReportActionComponent {
  readonly hostPage = input.required<keyof typeof reportKinds>();
  readonly groupId = input<string | null>(null);
  readonly names = names;
  readonly fields = [
    { key: "from_at", label: "Report from" },
    { key: "to_at", label: "Report to" },
    { key: "as_of", label: "Report cutoff" },
  ] as const;
  private readonly session = inject(SessionStore);
  private readonly api = inject(ApiClient);
  private readonly problems = inject(ProblemHandler);
  private readonly fb = inject(FormBuilder).nonNullable;
  private readonly epoch = this.session.epoch();
  private readonly owner = inject(DestroyRef);
  private readonly history = computed(() => this.hostPage() === "history");
  readonly kinds = computed(() => reportKinds[this.hostPage()]);
  readonly allowed = computed(
    () =>
      this.session.epoch() === this.epoch &&
      this.session.can("pm.asset.read") &&
      (!this.history() || this.session.can("pm.history.read")),
  );
  readonly form = this.fb.group({
    kind: this.fb.control<Kind>("health", Validators.required),
    format: this.fb.control<Selection["format"]>("pdf", Validators.required),
    scope_ids: this.fb.control<string[]>([], Validators.required),
    from_at: ["", [Validators.required, siteTime]],
    to_at: ["", [Validators.required, siteTime]],
    as_of: ["", [Validators.required, siteTime]],
  });
  readonly groups = signal<Group[]>([]);
  readonly loading = signal(false);
  readonly sending = signal(false);
  readonly paired = signal(false);
  readonly clock = signal("");
  readonly notice = signal("");
  readonly scheduled = signal<Scheduled | null>(null);
  private request?: AbortController;
  private command?: AbortController;
  private replay?: { body: string; key: string };
  private lastSuccess = "";

  constructor() {
    this.owner.onDestroy(() => {
      this.request?.abort();
      this.command?.abort();
    });
    effect(() => {
      if (!this.allowed()) this.discard();
    });
  }

  open(open: boolean) {
    if (open && !this.clock() && !this.loading()) void this.refresh();
  }

  dismiss() {
    this.command?.abort();
    this.sending.set(false);
    this.scheduled.set(null);
    this.paired.set(false);
    this.replay = undefined;
  }

  discard() {
    this.request?.abort();
    this.loading.set(false);
    this.dismiss();
    this.groups.set([]);
    this.clock.set("");
    this.lastSuccess = "";
    this.form.reset();
    this.notice.set("Access changed. Report details were cleared.");
  }

  private fail(error: unknown) {
    const p = this.problems.parse(error);
    if (!this.allowed() || [401, 403, 404].includes(p.status)) {
      this.discard();
      return;
    }
    this.notice.set(
      p.status === 409
        ? "The report selection changed. Review it and try again."
        : p.status === 422
          ? "Check the groups, period and cutoff. Readiness supports up to 366 local days."
          : "Report service unavailable." +
            (this.lastSuccess ? " Last checked " + this.lastSuccess : ""),
    );
  }

  async refresh() {
    this.request?.abort();
    const { signal } = (this.request = new AbortController());
    this.loading.set(true);
    this.notice.set("");
    try {
      const result = await this.api.get("/api/v1/pm/readiness", { signal });
      if (signal.aborted || !this.allowed()) return;
      const scopes = this.session.current()?.scopes;
      const groups = result.items
        .map((r) => ({ id: String(r["id"]), name: String(r["name"]) }))
        .filter(
          (g) =>
            scopes?.["pm.asset.read"]?.includes(g.id) &&
            (!this.history() || scopes?.["pm.history.read"]?.includes(g.id)),
        );
      const ids = groups.map((g) => g.id);
      const existing = this.scheduled();
      if (existing?.selection.scope_ids.some((id) => !ids.includes(id))) {
        this.discard();
        return;
      }
      this.groups.set(groups);
      if (!this.clock()) {
        const selected = this.groupId();
        const end = siteInput(result.as_of);
        this.form.reset({
          kind: this.kinds()[0],
          format: "pdf",
          scope_ids: selected && ids.includes(selected) ? [selected] : ids,
          from_at: siteInput(
            new Date(Date.parse(result.as_of) - 86400000).toISOString(),
          ),
          to_at: end,
          as_of: end,
        });
      } else {
        this.form.patchValue({
          scope_ids: this.form.controls.scope_ids.value.filter((id) =>
            ids.includes(id),
          ),
        });
      }
      this.clock.set(result.as_of);
      this.lastSuccess = new Date().toISOString();
    } catch (error) {
      if (!signal.aborted) this.fail(error);
    } finally {
      if (!signal.aborted) this.loading.set(false);
    }
  }

  submit() {
    // A cross-field error can also be resolved by changing its other endpoint.
    for (const key of ["to_at", "as_of"] as const) {
      this.form.controls[key].updateValueAndValidity();
    }
    this.form.markAllAsTouched();
    if (
      this.form.invalid ||
      this.sending() ||
      this.loading() ||
      !this.allowed()
    )
      return;
    const v = this.form.getRawValue();
    const body: Selection = {
      ...v,
      scope_ids: [...v.scope_ids],
      from_at: toInstant(v.from_at),
      to_at: toInstant(v.to_at),
      as_of: toInstant(v.as_of),
    };
    if (
      body.from_at > body.to_at ||
      body.to_at > body.as_of ||
      body.as_of > this.clock()
    ) {
      const field = body.from_at > body.to_at ? "to_at" : "as_of";
      this.form.controls[field].setErrors({
        server:
          field === "to_at"
            ? "End must follow the start."
            : "Cutoff must be between the end and synthetic time.",
      });
      return;
    }
    void this.create(body);
  }

  pair(job: Scheduled) {
    if (this.paired() && job.ids.length === 1)
      void this.create(
        {
          ...job.selection,
          format: job.selection.format === "pdf" ? "csv" : "pdf",
          source_report_id: job.ids[0],
        },
        job,
      );
  }

  private async create(body: Selection, prior?: Scheduled) {
    if (!this.allowed() || this.sending()) return;
    this.sending.set(true);
    this.notice.set("");
    const encoded = JSON.stringify(body);
    if (this.replay?.body !== encoded)
      this.replay = { body: encoded, key: crypto.randomUUID() };
    const { signal } = (this.command = new AbortController());
    try {
      const state = await this.api.post("/api/v1/pm/reports", body, {
        signal,
        key: this.replay.key,
      });
      if (signal.aborted || !this.allowed()) return;
      this.replay = undefined;
      this.paired.set(false);
      this.scheduled.set(
        prior
          ? { ...prior, ids: [...prior.ids, state.report_id] }
          : {
              selection: body,
              ids: [state.report_id],
              groups: this.groups()
                .filter((g) => body.scope_ids.includes(g.id))
                .map((g) => g.name)
                .join(", "),
            },
      );
    } catch (e) {
      if (!signal.aborted) this.fail(e);
    } finally {
      if (!signal.aborted) this.sending.set(false);
    }
  }
}
