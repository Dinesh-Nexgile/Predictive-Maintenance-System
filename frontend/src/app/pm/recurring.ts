import { Component, signal } from "@angular/core";
import { FormsModule } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { SiteDatePipe } from "../shared/display";
import { InsightPage } from "./insights";
import { granted, live, WorkStatusComponent } from "./work";

type Item = { id: string; name: string };
type Group = Item & {
  group_ids: string[];
  from_date: string;
  to_date: string;
  parts_batch?: string;
  operating_condition_id?: string;
  component_type_id: string;
};
type Asset = {
  asset_id: string;
  tag: string;
  assessed: boolean;
  result?: string;
  evidence: { component_id: string; signal: string; observations: number[] }[];
};
type Pattern = {
  signature: string;
  issue_group: string;
  affected: number;
  directions: string[][];
  matches: {
    asset_id: string;
    component_id: string;
    observed_at: string;
    signals: { code: string; direction: string; observations: number[] }[];
  }[];
};
type Population = {
  group: Group;
  total: number;
  assessed: number;
  unassessed: number;
  assets: Asset[];
  as_of: string;
};
type Finding = {
  id: string;
  version: number;
  group: Group;
  outdated: boolean;
  assets: Asset[];
  pattern: Pattern & Population;
  owners: Item[];
  follow_ups: { action: string; owner_user_id: string; due_date: string }[];
};
type View = {
  catalog: {
    types: (Item & { asset_group_id: string })[];
    groups: Item[];
    conditions: Item[];
    items: Group[];
  };
  saved: { items: (Item & { affected: number; assessed: number })[] };
  detail?: Finding;
  analysis?: Population & { patterns: Pattern[]; evidence_digest: string };
};

@Component({
  selector: "app-recurring",
  imports: [FormsModule, RouterLink, SiteDatePipe, WorkStatusComponent],
  providers: live,
  styleUrl: "./insights.css",
  template: `
    <header>
      <h1>Recurring issues</h1>
      <button (click)="refresh()">Refresh</button>
    </header>
    <app-work-status [page]="this" />
    @if (failure()) {
      <p role="alert">{{ failure() }}</p>
    }
    @if (data(); as v) {
      @if (v.detail; as d) {
        <a routerLink="/pm/recurring" [queryParams]="{ group: d.group.id }"
          >Return to comparison</a
        >
        <section class="panel">
          <h2>{{ d.group.name }} · Saved finding</h2>
          <span class="tag">To be checked</span>
          <p>
            Saved evidence as of {{ d.pattern.as_of | siteDate }} ·
            {{ d.group.from_date }} through {{ d.group.to_date }}
          </p>
          @if (d.outdated) {
            <p role="status">
              New evidence is available. This saved set is unchanged.
            </p>
            <a routerLink="/pm/recurring" [queryParams]="{ group: d.group.id }"
              >Review current evidence</a
            >
          }
          <h3>{{ d.pattern.issue_group }} · {{ directions(d.pattern) }}</h3>
          <p>
            {{ d.pattern.affected }} affected out of
            {{ d.pattern.assessed }} assessed ·
            {{ d.pattern.unassessed }} unassessed · {{ d.pattern.total }} total
          </p>
          @for (m of d.pattern.matches; track m.asset_id) {
            <article>
              <a
                [routerLink]="['/pm/assets', m.asset_id]"
                [queryParams]="period(d.group, m.component_id)"
                >{{ tag(d.assets, m.asset_id) }} · Open supporting period</a
              >
              <p>{{ m.observed_at | siteDate }}</p>
              @for (s of m.signals; track s.code) {
                <p>
                  {{ s.code }} {{ s.direction }} · Observations
                  {{ s.observations.join(", ") }}
                </p>
              }
            </article>
          }
          <details>
            <summary>All saved members</summary>
            @for (a of d.assets; track a.asset_id) {
              <p>{{ a.tag }} · {{ a.result?.replaceAll("_", " ") }}</p>
            }
          </details>
          <h3>Group follow-up</h3>
          <p>Approve and schedule work separately for each asset.</p>
          @for (f of d.follow_ups; track f) {
            <p>
              {{ f.action }} · {{ ownerName(d, f.owner_user_id) }} · Due
              {{ f.due_date }}
            </p>
          } @empty {
            @if (writable(d.group)) {
              <button (click)="failure.set(''); follow.showModal()">
                Add follow-up
              </button>
              <dialog #follow aria-labelledby="follow-heading">
                <form class="stack" #edit="ngForm" (ngSubmit)="add(d, follow)">
                  <h2 id="follow-heading">Add a group follow-up</h2>
                  <label
                    >Action<textarea
                      name="action"
                      maxlength="1000"
                      required
                      [(ngModel)]="draft.action"
                    ></textarea>
                  </label>
                  <label
                    >Owner<select
                      name="owner"
                      required
                      [(ngModel)]="draft.owner_user_id"
                    >
                      <option value="">Select an owner</option>
                      @for (person of d.owners; track person.id) {
                        <option [value]="person.id">{{ person.name }}</option>
                      }
                    </select></label
                  >
                  <label
                    >Due date<input
                      required
                      name="due"
                      type="date"
                      [(ngModel)]="draft.due_date"
                  /></label>
                  @if (failure()) {
                    <p role="alert">{{ failure() }}</p>
                  }
                  <div class="toolbar">
                    <button type="button" (click)="follow.close()">
                      Cancel
                    </button>
                    <button
                      [disabled]="
                        !edit.valid ||
                        !draft.action.trim() ||
                        busy() ||
                        !ready()
                      "
                    >
                      Save follow-up
                    </button>
                  </div>
                </form>
              </dialog>
            } @else {
              <p>No follow-up recorded.</p>
            }
          }
        </section>
      } @else {
        <p>
          Compare the same component type under similar conditions. A match
          needs evidence on at least two assets.
        </p>
        <div class="toolbar">
          <label
            >Comparison group<select
              [ngModel]="selected()"
              (ngModelChange)="choose($event)"
            >
              <option value="">Select a comparison</option>
              @for (g of v.catalog.items; track g.id) {
                <option [value]="g.id">
                  {{ g.name }} · {{ g.from_date }} – {{ g.to_date }}
                </option>
              }
            </select></label
          >
        </div>
        @if (session.can("pm.finding.manage")) {
          <details class="panel">
            <summary>Define comparison</summary>
            <form #entry="ngForm" class="fields" (ngSubmit)="define()">
              <label
                >Name<input
                  name="name"
                  maxlength="100"
                  required
                  [(ngModel)]="form.name"
              /></label>
              <label
                >Asset groups<select
                  multiple
                  name="groups"
                  required
                  [(ngModel)]="form.group_ids"
                  (ngModelChange)="form.component_type_id = ''"
                >
                  @for (g of v.catalog.groups; track g.id) {
                    @if (can("pm.finding.manage", g.id)) {
                      <option [value]="g.id">{{ g.name }}</option>
                    }
                  }
                </select></label
              >
              <label
                >Component type<select
                  name="type"
                  required
                  [(ngModel)]="form.component_type_id"
                >
                  <option value="">Choose a type</option>
                  @for (t of types(v); track t.id) {
                    <option [value]="t.id">{{ t.name }}</option>
                  }
                </select></label
              >
              <label
                >Operating condition<select
                  name="context"
                  [(ngModel)]="form.operating_condition_id"
                >
                  <option value="">All contexts</option>
                  @for (o of v.catalog.conditions; track o.id) {
                    <option [value]="o.id">{{ o.name }}</option>
                  }
                </select></label
              >
              <label
                >Parts batch<input
                  name="batch"
                  maxlength="100"
                  [(ngModel)]="form.parts_batch"
              /></label>
              <label
                >From<input
                  type="date"
                  required
                  name="from"
                  [(ngModel)]="form.from_date"
              /></label>
              <label
                >Through<input
                  type="date"
                  required
                  name="to"
                  [(ngModel)]="form.to_date"
              /></label>
              @if (form.to_date && form.from_date > form.to_date) {
                <p role="alert">End date must follow or equal the start.</p>
              }
              <button
                [disabled]="
                  !entry.valid ||
                  !form.name.trim() ||
                  form.from_date > form.to_date ||
                  busy() ||
                  !ready()
                "
              >
                Create comparison
              </button>
            </form>
          </details>
        }
        @if (v.analysis; as a) {
          <section class="panel">
            <h2>{{ a.group.name }} · Current evidence</h2>
            <p>
              {{ a.group.from_date }} through {{ a.group.to_date }} · As of
              {{ a.as_of | siteDate }}
            </p>
            <div class="metrics">
              <span
                ><strong>{{ a.total }}</strong
                >Total</span
              ><span
                ><strong>{{ a.assessed }}</strong
                >Assessed</span
              ><span
                ><strong>{{ a.unassessed }}</strong
                >Unassessed</span
              >
            </div>
            @for (pattern of a.patterns; track pattern.signature) {
              <article>
                <h3>{{ pattern.issue_group }} · {{ directions(pattern) }}</h3>
                <p>
                  {{ pattern.affected }} affected out of
                  {{ a.assessed }} assessed · To be checked
                </p>
                @for (m of pattern.matches; track m.asset_id) {
                  <p>
                    <a
                      [routerLink]="['/pm/assets', m.asset_id]"
                      [queryParams]="period(a.group, m.component_id)"
                      >{{ tag(a.assets, m.asset_id) }} · Supporting period</a
                    >
                    · {{ m.observed_at | siteDate }}
                  </p>
                }
                @if (writable(a.group)) {
                  <button
                    [disabled]="busy() || !ready()"
                    (click)="
                      save(a.group.id, pattern.signature, a.evidence_digest)
                    "
                  >
                    Save shared finding
                  </button>
                }
              </article>
            } @empty {
              <p>
                {{
                  a.assessed
                    ? "No matching pattern on two or more assets."
                    : "Insufficient comparable evidence. At least five readings are required."
                }}
              </p>
            }
            <details>
              <summary>Assessment coverage</summary>
              @for (parent of a.assets; track parent.asset_id) {
                <p>
                  {{ parent.tag }} ·
                  {{ parent.assessed ? "Assessed" : "Unassessed" }}
                </p>
              }
            </details>
          </section>
        }
        <section class="panel">
          <h2>Saved findings</h2>
          @for (item of v.saved.items; track item.id) {
            <p>
              <a [routerLink]="['/pm/recurring', item.id]">{{ item.name }}</a> ·
              {{ item.affected }} affected out of {{ item.assessed }} assessed ·
              To be checked
            </p>
          } @empty {
            <p>No shared findings saved.</p>
          }
        </section>
      }
    }
  `,
})
export class RecurringPageComponent extends InsightPage<View> {
  readonly selected = signal(
    this.route.snapshot.queryParamMap.get("group") ?? "",
  );
  form = {
    name: "",
    component_type_id: "",
    group_ids: [] as string[],
    operating_condition_id: "",
    parts_batch: "",
    from_date: "",
    to_date: "",
  };
  draft = { action: "", owner_user_id: "", due_date: "" };
  constructor() {
    super();
    this.watch(
      [
        "comparison_group",
        "shared_finding",
        "anomaly",
        "observation",
        "asset",
        "assessment",
        "import_batch",
      ],
      async (opts) => {
        const detail = this.route.snapshot.paramMap.get("id");
        const id = this.selected();
        const [catalog, saved, analysis, finding] = await Promise.all([
          this.api.get("/api/v1/pm/comparison-groups", opts),
          this.api.get("/api/v1/pm/shared-findings", opts),
          id && !detail
            ? this.api.get("/api/v1/pm/comparison-groups/{id}/patterns", {
                id,
                ...opts,
              })
            : undefined,
          detail
            ? this.api.get("/api/v1/pm/shared-findings/{id}", {
                id: detail,
                ...opts,
              })
            : undefined,
        ]);
        return { catalog, saved, analysis, detail: finding } as unknown as View;
      },
    );
    this.routeChanged(() => {
      this.draft = { action: "", owner_user_id: "", due_date: "" };
    });
  }
  types(v: View) {
    return [
      ...new Map(
        v.catalog.types
          .filter((t) => this.form.group_ids.includes(t.asset_group_id))
          .map((t) => [t.id, t]),
      ).values(),
    ];
  }
  writable(group: Group) {
    return group.group_ids.every((g) => granted(this.session,"pm.finding.manage",g));
  }
  tag(rows: Asset[], id: string) {
    return rows.find((a) => a.asset_id === id)?.tag;
  }
  directions(p: Pattern) {
    return p.directions.map((x) => x.join(" ")).join(" · ");
  }
  ownerName(d: Finding, id: string) {
    return d.owners.find((o) => o.id === id)?.name ?? "Former owner";
  }
  period(g: Group, component: string) {
    return {
      component,
      from: g.from_date + "T00:00:00+05:30",
      to: new Date(
        Date.parse(g.to_date + "T00:00:00+05:30") + 86400000,
      ).toISOString(),
    };
  }
  choose(id: string) {
    this.selected.set(id);
    this.state.clear();
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { group: id || null },
    });
    void this.refresh();
  }
  define() {
    const body = {
      ...this.form,
      parts_batch: this.form.parts_batch.trim() || null,
      operating_condition_id: this.form.operating_condition_id || null,
    };
    return this.submit(body, async (key) => {
      const result = await this.api.post("/api/v1/pm/comparison-groups", body, {
        key,
      });
      this.choose((result.items[0] as unknown as Item).id);
    });
  }
  save(id: string, signature: string, digest: string) {
    const body = {
      comparison_group_id: id,
      signature,
      evidence_digest: digest,
    };
    return this.submit(body, async (key) => {
      const receipt = await this.api.post("/api/v1/pm/shared-findings", body, {
        key,
      });
      await this.router.navigate(["/pm/recurring", receipt.id]);
    });
  }
  add(detail: Finding, dialog: HTMLDialogElement) {
    const body = { ...this.draft };
    return this.submit([detail.id, body], async (key) => {
      await this.api.post("/api/v1/pm/shared-findings/{id}/follow-ups", body, {
        id: detail.id,
        version: detail.version,
        key,
      });
      dialog.close();
      this.notice.set("Follow-up saved.");
    });
  }
}
