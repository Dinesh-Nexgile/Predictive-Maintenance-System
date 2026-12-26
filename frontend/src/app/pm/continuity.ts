import { HttpClient, HttpContext } from "@angular/common/http";
import {
  Component,
  ElementRef,
  inject,
  signal,
  viewChild,
} from "@angular/core";
import { FormsModule } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { firstValueFrom } from "rxjs";
import { COMMAND } from "../core/api";
import { Types } from "../core/session";
import { SiteDatePipe } from "../shared/display";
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
  last_known: string;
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
  imports: [FormsModule, RouterLink, WorkStatusComponent, SiteDatePipe],
  styleUrl: "./insights.css",
  providers: live,
  template: `
    <header>
      <h1>Reporting continuity</h1>
      <button (click)="refresh()">Refresh</button>
    </header>
    <app-work-status [page]="this" />
    @if (data(); as view) {
      <p>
        As of {{ view.as_of | siteDate }} · Contact shows when records arrived.
        Freshness uses the original measurement time.
      </p>
      <div class="toolbar">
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
          >Assessment coverage<select [(ngModel)]="filter">
            <option value="">All assessments</option>
            <option value="affected">Affected only</option>
          </select></label
        >
        @if (canImport(view.items)) {
          <button [disabled]="busy() || !ready()" (click)="openUpload()">
            Import site file
          </button>
        }
      </div>
      @if (canImport(view.items)) {
        <dialog #upload aria-labelledby="upload-title">
          <form class="stack" (ngSubmit)="send(upload)">
            <h2 id="upload-title">Import site file</h2>
            <p>
              Version 1 UTF-8 JSON · Up to 1 MiB. Check the file digest against
              the sender's manifest before submitting.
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
              <p>{{ f.site }} · {{ f.group }}</p>
              <p>
                SHA-256 <code>{{ f.sha }}</code>
              </p>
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
        <details>
          <summary>Look up a previous import</summary>
          <form class="toolbar" (ngSubmit)="lookup()">
            <label
              >Import ID<input name="id" required [(ngModel)]="lookupId"
            /></label>
            <button [disabled]="!lookupId.trim() || busy() || !ready()">
              View import
            </button>
          </form>
        </details>
        @if (failure() && !upload.open) {
          <p role="alert">{{ failure() }}</p>
        }
        @if (result(); as batch) {
          <section class="panel" aria-label="Import results">
            <h2>Import results · {{ batch.site }}</h2>
            <p>
              {{ batch.file_name }} · {{ batch.reporting_group }} · Import ID
              <code>{{ batch.id }}</code>
            </p>
            <p>
              SHA-256 <code>{{ batch.sha256 }}</code>
            </p>
            <p role="status">
              {{ batch.accepted_count }} accepted ·
              {{ batch.rejected_count }} rejected ·
              {{ batch.duplicates }} duplicate
            </p>
            @for (p of batch.problems; track $index) {
              <p role="alert">
                Row {{ p.row }} · {{ p.field }} · {{ p.message }}
              </p>
            }
            @for (item of batch.records; track item.external_ref) {
              <article>
                <h3>
                  {{ item.tag }} · {{ item.kind }} · {{ item.external_ref }}
                </h3>
                @if (item.supersedes) {
                  <p>Corrects {{ item.supersedes }}</p>
                }
                @if (item.body) {
                  <p>{{ item.body }}</p>
                }
                <p>
                  Occurred {{ item.occurred_at | siteDate }} · Visible centrally
                  {{ item.visible_at | siteDate }}
                </p>
              </article>
            }
            <h3>Changed alerts</h3>
            @for (id of batch.changed_alerts; track id) {
              <p>
                <a [routerLink]="['/pm/alerts', id]">Open alert {{ id }}</a>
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
                · Approved {{ b.approved_start | siteDate }} –
                {{ b.approved_end | siteDate }}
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
          <section class="panel">
            <h2>{{ group.name }} · {{ group.site }}</h2>
            <p>
              Last contact {{ group.last_contact_at | siteDate }} · Latest
              measurement {{ group.latest_observation | siteDate }}
            </p>
            <div class="metrics">
              <span
                ><strong>{{ group.affected }}</strong
                >Affected assessments</span
              >
              <span
                ><strong>{{ group.stale }}</strong
                >Stale signals</span
              ><span
                ><strong>{{ group.missing }}</strong
                >Missing signals</span
              >
            </div>
            @for (a of group.assessments; track a.component_id) {
              @if (!filter || a.affected) {
                <details>
                  <summary>
                    {{ a.tag }} · {{ a.component }} ·
                    {{ a.affected ? "Affected" : "Current" }} · Last known
                    {{ a.last_known || "unassessed" }}
                    @if (a.age_minutes !== null) {
                      · {{ a.age_minutes }} min ago
                    }
                  </summary>
                  @if (a.assessed_at) {
                    <p>Last assessment {{ a.assessed_at | siteDate }}</p>
                  }
                  @for (channel of a.signals; track channel.channel) {
                    <article>
                      <strong
                        >{{ channel.channel }} · {{ channel.status }}</strong
                      >
                      @if (channel.age_minutes !== null) {
                        · {{ channel.age_minutes }} min since measurement
                      }
                      <p>Freshness limit {{ channel.limit_minutes }} min</p>
                      <p>
                        Occurred {{ channel.observed_at | siteDate }} · Visible
                        centrally {{ channel.received_at | siteDate }}
                      </p>
                    </article>
                  }
                </details>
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
  filter = "";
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
      this.lookupId = batch.id;
      dialog.close();
    });
  }
  lookup() {
    this.result.set(null);
    return this.submit(this.lookupId, async () => {
      const batch = await this.api.get("/api/v1/pm/site-imports/{id}", {
        id: this.lookupId.trim(),
      });
      this.result.set(batch as unknown as Effect);
    });
  }
}
