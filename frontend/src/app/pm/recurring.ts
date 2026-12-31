import { DatePipe } from "@angular/common";
import { Component, signal } from "@angular/core";
import { takeUntilDestroyed } from "@angular/core/rxjs-interop";
import { FormsModule, NgForm } from "@angular/forms";
import { MatSelectModule } from "@angular/material/select";
import { RouterLink } from "@angular/router";
import { combineLatest } from "rxjs";
import { GlyphComponent } from "../core/login-machine";
import { PageRefreshDirective } from "../shared/page-refresh";
import { SiteDatePipe } from "../shared/display";
import { words } from "./assets";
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
const emptyDefinition = {
  name: "",
  component_type_id: "",
  group_ids: [] as string[],
  operating_condition_id: "",
  parts_batch: "",
  from_date: "",
  to_date: "",
};

@Component({
  selector: "app-recurring",
  imports: [PageRefreshDirective, DatePipe, FormsModule, GlyphComponent, MatSelectModule, RouterLink, SiteDatePipe, WorkStatusComponent],
  providers: live,
  styleUrls: ["./insights.css", "./recurring.css"],
  templateUrl: "./recurring.html",
})
export class RecurringPageComponent extends InsightPage<View> {
  readonly definitionOpen = signal<boolean | null>(null);
  readonly words = words;
  form = { ...emptyDefinition };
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
        const requested = this.route.snapshot.queryParamMap.get("group");
        const [catalog, saved, finding] = await Promise.all([
          this.api.get("/api/v1/pm/comparison-groups", opts),
          this.api.get("/api/v1/pm/shared-findings", opts),
          detail
            ? this.api.get("/api/v1/pm/shared-findings/{id}", {
                id: detail,
                ...opts,
              })
            : undefined,
        ]);
        const items = catalog.items as Group[];
        const id = items.find((group) => group.id === requested)?.id ?? items[0]?.id;
        const analysis = id && !detail
          ? await this.api.get("/api/v1/pm/comparison-groups/{id}/patterns", { id, ...opts })
          : undefined;
        return { catalog, saved, analysis, detail: finding } as unknown as View;
      },
    );
    combineLatest([this.route.paramMap, this.route.queryParamMap])
      .pipe(takeUntilDestroyed(this.owner))
      .subscribe(() => {
        this.state.clear();
        this.notice.set("");
        this.draft = { action: "", owner_user_id: "", due_date: "" };
        void this.refresh();
      });
  }
  grantedGroup(id: string) {
    return granted(this.session, "pm.finding.manage", id);
  }
  setGroups(ids: string[], view: View) {
    this.form.group_ids = ids;
    if (!this.types(view).some((type) => type.id === this.form.component_type_id))
      this.form.component_type_id = "";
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
    return this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { group: id },
    });
  }
  define(entry: NgForm) {
    const body = {
      ...this.form,
      parts_batch: this.form.parts_batch.trim() || null,
      operating_condition_id: this.form.operating_condition_id || null,
    };
    return this.submit(body, async (key) => {
      const result = await this.api.post("/api/v1/pm/comparison-groups", body, {
        key,
      });
      entry.resetForm(emptyDefinition);
      this.definitionOpen.set(false);
      await this.choose((result.items[0] as unknown as Item).id);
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
