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
          items: [],
          groups: [],
          types: [],
          conditions: [],
        },
        "shared-findings": { items: [] },
        patterns: {
          group: { name: "Pumps", group_ids: ["a"] },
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
    expect(text()).toContain("Unassessed");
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
