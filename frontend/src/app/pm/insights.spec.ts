import { TestBed } from "@angular/core/testing";
import { Type } from "@angular/core";
import {
  provideRouter,
  ActivatedRoute,
  convertToParamMap,
} from "@angular/router";
import { provideHttpClient } from "@angular/common/http";
import { of } from "rxjs";
import { describe, it, expect, vi } from "vitest";
import { SessionStore } from "../core/session";
import { ApiClient } from "../core/api";
import { FeedService } from "./feed";
import { PmUpdateService } from "./updates";
import { ContinuityPageComponent, siteFile } from "./continuity";
import { RecurringPageComponent } from "./recurring";
import { ReviewsPageComponent } from "./reviews";

const date = "2026-06-01T00:30:00Z";
const empty = {
  eligible: 0,
  percentage: null,
  excluded: 1,
  items: [],
  counts: {},
  components: [],
};
const noop = () => null;
function setup<T>(
  component: Type<T>,
  results: Record<string, unknown>,
  planner = true,
  group = "",
) {
  const api = {
    get: vi.fn(async (url: string) => results[url.split("/").at(-1)!]),
    post: vi.fn(async () => ({})),
  };
  const session = {
    can: (p: string) => p === "pm.asset.read" || planner,
    epoch: () => 1,
    current: () => ({
      scopes: planner
        ? {
            "pm.review.record": ["a"],
            "pm.finding.manage": ["a"],
            "pm.reading.ingest": ["a"],
          }
        : {},
    }),
  };
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      provideHttpClient(),
      { provide: SessionStore, useValue: session },
      { provide: ApiClient, useValue: api },
      {
        provide: ActivatedRoute,
        useValue: {
          url: of([]),
          paramMap: of(convertToParamMap({})),
          queryParamMap: of(convertToParamMap({ group })),
          snapshot: {
            queryParamMap: convertToParamMap({ group }),
            paramMap: convertToParamMap({}),
          },
        },
      },
    ],
  }).overrideComponent(component, {
    set: {
      providers: [
        {
          provide: FeedService,
          useValue: {
            view: noop,
            problem: noop,
            commandError: noop,
            pending: noop,
            resetStatus: noop,
          },
        },
        { provide: PmUpdateService, useValue: { subscribe: noop } },
      ],
    },
  });
  const fixture = TestBed.createComponent(component);
  return {
    fixture,
    api,
    vm: fixture.componentInstance,
    text: () => fixture.nativeElement.textContent.replace(/\s+/g, " "),
  };
}

describe("Scoped operational analysis", () => {
  it("uses the assessed denominator, separately labels exclusions and hides write controls", async () => {
    const { fixture, text } = setup(
      RecurringPageComponent,
      {
        "comparison-groups": {
          items: [{ id: "group", name: "Pumps" }],
          groups: [],
          types: [],
          conditions: [],
        },
        "shared-findings": { items: [] },
        patterns: {
          group: { id: "group", name: "Pumps", group_ids: ["a"] },
          assets: [],
          as_of: date,
          total: 10,
          assessed: 8,
          unassessed: 2,
          patterns: [
            {
              signature: "s",
              issue_group: "wear",
              affected: 3,
              directions: [["V", "above"]],
              matches: [],
            },
          ],
        },
      },
      false,
      "group",
    );
    await fixture.whenStable();
    fixture.detectChanges();
    expect(text()).toContain("3 affected out of 8 assessed");
    expect(text()).toContain("2 unassessed");
    expect(text()).not.toContain("Save shared finding");
    expect(text()).not.toContain("Define comparison");
  });
  it("preserves positive findings with censored life and excludes awaiting cases", async () => {
    const row = {
      alert_id: "l",
      tag: "test",
      identified_at: date,
      warning_result: "confirmed",
      forecast_result: "unverified",
      usage: null,
      history: [],
      origins: ["statistical"],
    };
    const { fixture, vm, text, api } = setup(ReviewsPageComponent, {
      warnings: { ...empty, eligible: 1, percentage: 100, items: [row] },
      forecasts: { ...empty, items: [row] },
      missed: { ...empty, counts: { missed: 1 } },
    });
    await fixture.whenStable();
    fixture.detectChanges();
    expect(text()).toContain("100%");
    expect(text()).toContain("0 eligible");
    expect(text()).toContain("unverified");
    expect(text()).toContain("1 missed");
    const description=fixture.nativeElement.querySelector('textarea[name="description"]');
    description.value="draft";
    description.dispatchEvent(new Event('input'));
    await fixture.whenStable();
    api.get.mockRejectedValueOnce(Error("offline"));
    await vm.refresh(true);
    fixture.detectChanges();
    expect(vm.fault.description).toBe("draft");
    expect(text()).toContain("Refresh failed");
    const filter=fixture.nativeElement.querySelector('select[name="method"]');
    filter.value="model";filter.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    vm.apply();
    await fixture.whenStable();
    expect(api.get).toHaveBeenCalledWith(
      "/api/v1/pm/reviews/warnings",
      expect.objectContaining({ query: { method: "model" } }),
    );
  });
  it("keeps the issue and crossing times distinct from measured operating hours", async () => {
    const observed = "2026-06-03T00:30:00Z";
    const item = {
      alert_id: "warning",
      tag: "A-04",
      component: "Avionics",
      issued_at: date,
      crossing_observed_at: observed,
      forecast_result: "within",
      forecast_version: 6,
      expected: 42,
      early: 36,
      late: 58,
      usage: 48,
      warning_result: "confirmed",
    };
    const { fixture, text } = setup(ReviewsPageComponent, {
      warnings: empty,
      forecasts: { ...empty, eligible: 1, counts: { within: 1 }, percentage: 100, excluded: 0, items: [item] },
      missed: empty,
    });
    await fixture.whenStable();
    fixture.detectChanges();
    const times = fixture.nativeElement.querySelectorAll("article time");
    expect([...times].map((time) => time.dateTime)).toEqual([date, observed]);
    expect(text()).toContain("100% within range");
    expect(text()).toContain("6 operating hours later");
    expect(text()).toContain("48 operating hours since issue");
    expect(fixture.nativeElement.querySelector("app-life-gauge")).toBeNull();
  });
  it("keeps last-known coverage through a failed refresh with no upload for readers", async () => {
    const { fixture, vm, text, api } = setup(
      ContinuityPageComponent,
      {
        "reporting-groups": {
          as_of: date,
          items: [
            {
              code: "g",
              name: "South",
              asset_group_id: "a",
              affected: 1,
              stale: 1,
              missing: 0,
              assessments: [
                {
                  tag: "test",
                  component_id: "m",
                  last_known: "watch",
                  affected: true,
                  age_minutes: 65,
                  signals: [],
                },
              ],
            },
          ],
        },
      },
      false,
    );
    await fixture.whenStable();
    fixture.detectChanges();
    expect(text()).toContain("Last known watch");
    expect(text()).not.toContain("Import site file");
    const selection=fixture.nativeElement.querySelector('select');
    selection.value="g";
    selection.dispatchEvent(new Event("change"));
    await fixture.whenStable();
    api.get.mockRejectedValueOnce(Error("offline"));
    await vm.refresh(true);
    fixture.detectChanges();
    expect(text()).toContain("South");
    expect(vm.selected).toBe("g");
    expect(text()).toContain("Refresh failed");
  });
  it("separates current coverage from watch condition and distinguishes an unknown age from zero", async () => {
    const { fixture, vm, text } = setup(ContinuityPageComponent, {
      "reporting-groups": {
        as_of: date,
        items: [{
          name: "North", code: "north", site: "AIR", affected: 0, missing: 0, stale: 0,
          assessments: [{
            tag: "A-04", component_id: "c", component: "Avionics", last_known: "watch",
            affected: false, age_minutes: 540, assessed_at: date,
            signals: [
              { channel: "D", status: "current", age_minutes: 0, limit_minutes: 120 },
              { channel: "H", status: "missing", age_minutes: null, limit_minutes: 65 },
            ],
          }],
        }],
      },
    }, false);
    await fixture.whenStable();
    fixture.detectChanges();
    const row = fixture.nativeElement.querySelector(".assessment");
    expect(row.querySelector(".coverage").textContent).toContain("Current");
    expect(row.querySelector(".condition").textContent).toContain("watch");
    expect(row.querySelector(".age").textContent).toContain("9 h");
    const signals = row.querySelectorAll("dl.signal-grid");
    expect(signals[0].textContent).toContain("0 min");
    expect(signals[1].textContent).toContain("Unknown");
    expect(signals[1].textContent).toContain("1 h 5 min");
    vm.setCoverage("affected");
    fixture.detectChanges();
    expect(text()).toContain("No affected assessments in this group.");
    expect(fixture.nativeElement.querySelector(".assessment")).toBeNull();
  });
  it("hashes exact UTF-8 bytes and rejects empty, large, malformed and non-JSON files", async () => {
    const valid = JSON.stringify({
      version: 1,
      site: "s",
      reporting_group: "g",
      records: [{}],
    });
    const file = (s: string, name = "example.json") =>
      ({
        name,
        size: s.length,
        arrayBuffer: async () => new TextEncoder().encode(s).buffer,
      }) as File;
    const good = await siteFile(file(valid));
    expect(good.sha).toHaveLength(64);
    expect((await siteFile(file(valid + "\n"))).sha).not.toEqual(good.sha);
    for (const bad of [
      file(""),
      file("{"),
      file("[]"),
      file(valid, "wrong.csv"),
      file(" ".repeat(1048577)),
    ])
      await expect(siteFile(bad)).rejects.toThrow();
  });
});
