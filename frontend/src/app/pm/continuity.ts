import { PageRefreshDirective } from "../shared/page-refresh";
import { StatusDistributionComponent } from '../shared/metrics';
import { HttpClient, HttpContext } from "@angular/common/http";
import {
  Component,
  computed,
  ElementRef,
  inject,
  signal,
  viewChild,
} from "@angular/core";
import { FormsModule } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { firstValueFrom } from "rxjs";
import { GlyphComponent } from "../core/login-machine";
import { COMMAND } from "../core/api";
import { Types } from "../core/session";
import { SiteDatePipe } from "../shared/display";
import { RecordLabelPipe } from "../shared/record-label";
import { InsightPage } from "./insights";
import { live, WorkStatusComponent } from "./work";

type Channel = {
  channel: string;
  status: string;
  age_minutes: number | null;
  limit_minutes: number;
  observed_at: string | null;
  received_at: string | null;
};
type Assessment = {
  component_id: string;
  component: string;
  tag: string;
  last_known: string | null;
  age_minutes: number | null;
  affected: boolean;
  assessed_at: string | null;
  signals: Channel[];
};
type Group = {
  code: string;
  name: string;
  site: string;
  asset_group_id: string;
  last_contact_at: string | null;
  latest_observation: string | null;
  stale: number;
  missing: number;
  affected: number;
  assessments: Assessment[];
};
type FileRecord = {
  external_ref: string;
  kind: string;
  tag: string;
  occurred_at: string;
  visible_at: string;
  supersedes: string;
  body: string;
};
type Booking = {
  job_id: string;
  asset_id: string;
  id: string;
  approved_start: string;
  approved_end: string;
  causes: string[];
};
type Effect = Omit<Types["SiteEffect"], "records" | "bookings"> & {
  records: FileRecord[];
  bookings: Booking[];
};

export async function siteFile(file: File) {
  if (
    !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.json$/.test(file.name) ||
    file.size === 0 ||
    file.size > 1048576
  )
    throw Error(
      "Choose a non-empty JSON file up to 1 MiB. Use a simple .json filename.",
    );
  const bytes = await file.arrayBuffer();
  let raw: string;
  let data;
  try {
    raw = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
      bytes,
    );
    data = JSON.parse(raw);
  } catch {
    throw Error("Use a valid UTF-8 JSON file.");
  }
  if (
    data?.version !== 1 ||
    !data.site ||
    !data.reporting_group ||
    !Array.isArray(data.records) ||
    !data.records.length
  )
    throw Error(
      "Use a version 1 site envelope with a reporting group and records.",
    );
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return {
    name: file.name,
    raw,
    site: data.site as string,
    group: data.reporting_group as string,
    sha: [...new Uint8Array(digest)]
      .map((x) => x.toString(16).padStart(2, "0"))
      .join(""),
  };
}

@Component({
  selector: "app-continuity",
  imports: [GlyphComponent, PageRefreshDirective, FormsModule, RouterLink, WorkStatusComponent, SiteDatePipe, StatusDistributionComponent, RecordLabelPipe],
  styleUrls: ["./insights.css", "./continuity.css"],
  providers: live,
  template: `
    <header class="page-header">
      <h1>Reporting continuity</h1>
      <button type="button" appPageRefresh>Refresh</button>
    </header>
    <app-work-status [page]="this" />
    @if (data(); as view) {
      <section class="panel filter-panel" aria-label="Reporting filters">
        <div class="toolbar continuity-filters">
          <label
            >Reporting group<select [(ngModel)]="selected">
              <option value="">All reporting groups</option>
              @for (group of view.items; track group.code) {
                <option [value]="group.code">
                  {{ group.name }} · {{ group.site }}
                </option>
              }
            </select></label
          >
          <label
            >Assessment coverage<select [ngModel]="filter()" (ngModelChange)="setCoverage($event)">
              <option value="">All assessments</option>
              <option value="affected">Affected only</option>
            </select></label
          >
          @if (canImport(view.items)) {
            <button type="button" [disabled]="busy() || !ready()" (click)="openUpload()">
              Import site file
            </button>
          }
        </div>
        <div class="filter-notes">
          <p><strong>As of <time [attr.datetime]="view.as_of">{{ view.as_of | siteDate }}</time></strong>
            Contact shows when records arrived. Freshness uses the original measurement time.
          </p>
          @if (canImport(view.items)) {
            <details>
              <summary>Look up a previous import</summary>
              <form class="toolbar" (ngSubmit)="lookup()">
                <label
                  >Import ID<input name="id" [(ngModel)]="lookupId" [placeholder]="result() ? 'Current import' : ''"
                /></label>
                <button [disabled]="(!lookupId.trim() && !result()) || busy() || !ready()">
                  View import
                </button>
              </form>
            </details>
          }
        </div>
      </section>
      @if (canImport(view.items)) {
        <dialog #upload aria-labelledby="upload-title">
          <form class="stack" (ngSubmit)="send(upload)">
            <h2 id="upload-title">Import site file</h2>
            <p>
              Version 1 UTF-8 JSON · Up to 1 MiB. Enter the checksum from the sender's manifest if available.
            </p>
            <label
              >Site file<input
                #input
                type="file"
                accept=".json,application/json"
                [disabled]="busy()"
                (change)="select(input.files?.item(0))"
            /></label>
            @if (file(); as f) {
              <p>{{ f.name }} · {{ f.site }} · {{ f.group }}</p>
              <label
                >Expected SHA-256 (optional)<input
                  name="expected"
                  [(ngModel)]="expected"
                  maxlength="64"
              /></label>
              @if (!validChecksum()) {
                <p role="alert">
                  The checksum does not match. Verify the original file.
                </p>
              } @else if (expected.trim()) {
                <p role="status">Checksum matches.</p>
              }
            }
            @if (failure()) {
              <p role="alert">{{ failure() }}</p>
            }
            <div class="toolbar">
              <button type="button" (click)="upload.close()">Cancel</button>
              <button
                [disabled]="!file() || busy() || !ready() || !validChecksum()"
              >
                Submit file
              </button>
            </div>
          </form>
        </dialog>
        @if (failure() && !upload.open) {
          <p role="alert">{{ failure() }}</p>
        }
        @if (result(); as batch) {
          <section class="panel" aria-label="Import results">
            <h2>Import results · {{ batch.site }}</h2>
            <p>
              {{ batch.file_name }} · {{ batch.reporting_group }}
            </p>
            <button type="button" (click)="copyImportReference(batch.id)">Copy import reference</button>
            <p role="status">
              {{ batch.accepted_count }} accepted ·
              {{ batch.rejected_count }} rejected ·
              {{ batch.duplicates }} duplicate
            </p>
            <app-status-distribution label="Import row results" [segments]="[
              { label: 'Accepted', value: batch.accepted_count, tone: 'good' },
              { label: 'Rejected', value: batch.rejected_count, tone: 'critical' },
              { label: 'Duplicate', value: batch.duplicates, tone: 'neutral' }
            ]" />
            @for (p of batch.problems; track $index) {
              <p role="alert">
                Row {{ p.row }} · {{ p.field }} · {{ p.message }}
              </p>
            }
            @for (item of batch.records; track item.external_ref) {
              <article>
                <h3>
                  {{ item.tag }} · {{ item.kind }} · {{ item.external_ref | recordLabel }}
                </h3>
                @if (item.supersedes) {
                  <p>Corrects an earlier record</p>
                }
                @if (item.body) {
                  <p>{{ item.body }}</p>
                }
                <p>
                  Occurred <time [attr.datetime]="item.occurred_at">{{ item.occurred_at | siteDate }}</time> · Visible centrally
                  <time [attr.datetime]="item.visible_at">{{ item.visible_at | siteDate }}</time>
                </p>
              </article>
            }
            <h3>Changed alerts</h3>
            @for (id of batch.changed_alerts; track id) {
              <p>
                <a [routerLink]="['/pm/alerts', id]">Open changed alert {{ $index + 1 }}</a>
              </p>
            } @empty {
              <p>No alert changes.</p>
            }
            <h3>Bookings requiring review</h3>
            @for (b of batch.bookings; track b.id) {
              <p>
                <a
                  routerLink="/pm/schedule"
                  [queryParams]="{ asset: b.asset_id, job: b.job_id }"
                  >Review booking</a
                >
                · Approved <time [attr.datetime]="b.approved_start">{{ b.approved_start | siteDate }}</time> –
                <time [attr.datetime]="b.approved_end">{{ b.approved_end | siteDate }}</time>
              </p>
              <p>{{ b.causes.join(" · ") }}</p>
            } @empty {
              <p>No flagged bookings for these assets.</p>
            }
          </section>
        }
      }
      @for (group of view.items; track group.code) {
        @if (!selected || selected === group.code) {
          <section class="panel reporting-group" [attr.aria-label]="group.name + ' · ' + group.site">
            <header class="group-header">
              <div class="group-identity">
                <span class="group-symbol">
                  <app-glyph path="M12 3 2 8l10 5 10-5-10-5ZM2 12l10 5 10-5M2 16l10 5 10-5" />
                </span>
                <h2>{{ group.name }}</h2>
                <span class="site"><span class="sr-only">Site </span>{{ group.site }}</span>
              </div>
              <ul class="continuity-counts" role="list" aria-label="Assessment and signal counts">
                <li [class.has-issues]="group.affected > 0">
                  <strong>{{ group.affected }}</strong> Affected assessments
                </li>
                <li [class.has-issues]="group.stale > 0">
                  <strong>{{ group.stale }}</strong> Stale signals
                </li>
                <li [class.has-issues]="group.missing > 0">
                  <strong>{{ group.missing }}</strong> Missing signals
                </li>
              </ul>
              <dl class="group-times">
                <div>
                  <dt>Last contact</dt>
                  <dd><time [attr.datetime]="group.last_contact_at">{{ group.last_contact_at | siteDate:'compact' }}</time></dd>
                </div>
                <div>
                  <dt>Latest measurement</dt>
                  <dd><time [attr.datetime]="group.latest_observation">{{ group.latest_observation | siteDate:'compact' }}</time></dd>
                </div>
              </dl>
            </header>
            @if (assessmentPages().get(group.code); as page) {
              @if (page.items.length) {
                <div class="assessment-grid column-labels" aria-hidden="true">
                  <span>Equipment</span>
                  <span>Coverage</span>
                  <span>Last known condition</span>
                  <span>Assessment age</span>
                </div>
              }
              @for (a of page.items; track a.component_id) {
                <details class="assessment">
                  <summary class="assessment-grid">
                    <span class="equipment">
                      <span class="asset-tag">{{ a.tag }}</span>
                      <span>{{ a.component }}</span>
                    </span>
                    <span class="coverage" [class.affected]="a.affected">
                      <app-glyph [path]="a.affected
                        ? 'M12 3 2 21h20L12 3Zm0 6v5m0 3v.1'
                        : 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Zm-14 0 3 3 5-6'" />
                      <span class="sr-only">Coverage </span>{{ a.affected ? "Affected" : "Current" }}
                    </span>
                    <span class="condition" [attr.data-state]="a.last_known">
                      <span class="sr-only">Last known </span><span>{{ a.last_known || "unassessed" }}</span>
                    </span>
                    <span class="age" [class.unknown]="a.age_minutes === null">
                      <span class="sr-only">Assessment age </span>{{ duration(a.age_minutes) }}
                    </span>
                    <app-glyph class="expand" path="m6 9 6 6 6-6" />
                  </summary>
                  <div class="signal-detail">
                    <p>Last assessment <strong><time [attr.datetime]="a.assessed_at">{{ a.assessed_at | siteDate }}</time></strong></p>
                    @if (a.signals.length) {
                      <div class="signal-grid column-labels" aria-hidden="true">
                        <span>Signal</span><span>Status</span><span>Age</span><span>Freshness limit</span>
                        <span>Measured</span><span>Received</span>
                      </div>
                    }
                    @for (channel of a.signals; track channel.channel) {
                      <dl class="signal-grid">
                        <div><dt>Signal</dt><dd>{{ channel.channel }}</dd></div>
                        <div><dt>Status</dt><dd class="condition" [attr.data-state]="channel.status">
                          <span>{{ channel.status }}</span>
                        </dd></div>
                        <div><dt>Age</dt><dd>{{ duration(channel.age_minutes) }}</dd></div>
                        <div><dt>Freshness limit</dt><dd>{{ duration(channel.limit_minutes) }}</dd></div>
                        <div><dt>Measured</dt><dd><time [attr.datetime]="channel.observed_at">{{ channel.observed_at | siteDate:'compact' }}</time></dd></div>
                        <div><dt>Received</dt><dd><time [attr.datetime]="channel.received_at">{{ channel.received_at | siteDate:'compact' }}</time></dd></div>
                      </dl>
                    } @empty {
                      <p>No signal readings recorded.</p>
                    }
                  </div>
                </details>
              } @empty {
                <p class="no-assessments">
                  {{ filter() === "affected" ? "No affected assessments in this group." : "No assessments recorded." }}
                </p>
              }
              @if (page.total > 1) {
                <div class="actions" role="group" [attr.aria-label]="group.name + ' assessment pagination'">
                  <button type="button" [disabled]="page.number === 1"
                    (click)="changeAssessmentPage(group.code, page.number - 1)">Previous</button>
                  <span aria-live="polite">Page {{ page.number }} of {{ page.total }}</span>
                  <button type="button" [disabled]="page.number === page.total"
                    (click)="changeAssessmentPage(group.code, page.number + 1)">Next</button>
                </div>
              }
            }
          </section>
        }
      } @empty {
        <p>No reporting groups in scope.</p>
      }
    }
  `,
})
export class ContinuityPageComponent extends InsightPage<{
  as_of: string;
  items: Group[];
}> {
  private readonly http = inject(HttpClient);
  readonly uploadDialog = viewChild<ElementRef<HTMLDialogElement>>("upload");
  openUpload() {
    this.failure.set("");
    this.uploadDialog()?.nativeElement.showModal();
  }
  selected = "";
  readonly filter = signal("");
  private readonly pageSize = 5;
  private readonly requestedPages = signal(new Map<string, number>());
  readonly assessmentPages = computed(() => {
    const affectedOnly = this.filter() === "affected";
    const requestedPages = this.requestedPages();
    return new Map((this.data()?.items ?? []).map((group) => {
      const assessments = affectedOnly ? group.assessments.filter((item) => item.affected) : group.assessments;
      const total = Math.max(1, Math.ceil(assessments.length / this.pageSize));
      const number = Math.min(requestedPages.get(group.code) ?? 1, total);
      const start = (number - 1) * this.pageSize;
      return [group.code, { number, total, items: assessments.slice(start, start + this.pageSize) }] as const;
    }));
  });
  lookupId = "";
  expected = "";
  private choice = 0;
  readonly result = signal<Effect | null>(null);
  readonly file = signal<Awaited<ReturnType<typeof siteFile>> | null>(null);
  constructor() {
    super();
    this.watch(
      [
        "asset",
        "assessment",
        "observation",
        "import_batch",
        "local_record",
        "booking",
        "alert",
        "feed",
      ],
      async (opts) =>
        (await this.api.get(
          "/api/v1/pm/reporting-groups",
          opts,
        )) as unknown as { as_of: string; items: Group[] },
    );
    void this.refresh();
  }
  canImport(groups: Group[]) {
    return groups.some(
      (g) =>
        (!this.selected || this.selected === g.code) &&
        this.session
          .current()
          ?.scopes["pm.reading.ingest"]?.includes(g.asset_group_id),
    );
  }
  duration(minutes: number | null) {
    if (minutes == null) return "Unknown";
    if (minutes < 60) return minutes + " min";
    const extra = minutes % 60;
    return Math.floor(minutes / 60) + " h" + (extra ? " " + extra + " min" : "");
  }
  setCoverage(filter: string) {
    this.filter.set(filter);
    this.requestedPages.set(new Map());
  }
  changeAssessmentPage(code: string, page: number) {
    this.requestedPages.update((pages) => new Map(pages).set(code, page));
  }
  async select(file?: File | null) {
    const choice = ++this.choice;
    this.file.set(null);
    this.expected = "";
    this.failure.set("");
    if (!file) return;
    try {
      const value = await siteFile(file);
      if (choice === this.choice) this.file.set(value);
    } catch (error) {
      if (choice === this.choice)
        this.failure.set(
          error instanceof Error ? error.message : "Cannot read the site file.",
        );
    }
  }
  validChecksum() {
    return (
      !this.expected.trim() ||
      this.expected.trim().toLowerCase() === this.file()?.sha
    );
  }
  send(dialog: HTMLDialogElement) {
    const f = this.file();
    if (!f || !this.validChecksum()) return;
    if (
      !this.data()?.items.some(
        (g) =>
          g.code === f.group &&
          g.site === f.site &&
          this.can("pm.reading.ingest", g.asset_group_id) &&
          (!this.selected || this.selected === g.code),
      )
    ) {
      this.failure.set(
        "The site or reporting group does not match the current selection.",
      );
      return;
    }
    return this.submit([f.name, f.sha], async (key) => {
      this.result.set(null);
      const batch = await firstValueFrom(
        this.http.post<Effect>("/api/v1/pm/site-imports", f.raw, {
          context: new HttpContext().set(COMMAND, key),
          headers: {
            "Content-Type": "application/json",
            "X-File-Name": f.name,
            "X-File-SHA256": f.sha,
          },
        }),
      );
      this.result.set(batch);
      this.lookupId = "";
      dialog.close();
    });
  }
  lookup() {
    const id = this.lookupId.trim() || this.result()?.id;
    if (!id) return;
    return this.submit(id, async () => {
      const batch = await this.api.get("/api/v1/pm/site-imports/{id}", {
        id,
      });
      this.result.set(batch as unknown as Effect);
    });
  }
  async copyImportReference(id: string) {
    try {
      await navigator.clipboard.writeText(id);
      this.notice.set("Import reference copied.");
    } catch {
      this.failure.set("Could not copy the import reference.");
    }
  }
}
