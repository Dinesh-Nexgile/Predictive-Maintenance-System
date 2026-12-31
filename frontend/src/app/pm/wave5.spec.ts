import { TestBed } from "@angular/core/testing";
import { provideRouter } from "@angular/router";
import { describe, it, expect } from "vitest";
import {
  AssumptionFormComponent,
  CostBreakdownComponent,
  money,
} from "./costs";
import {
  AvailabilitySummaryComponent,
  CapacityProjectionChartComponent,
  ShortfallContributorsComponent,
} from "./readiness";
import { fields } from "./decisions";
import { Types } from "../core/session";

const asset = {
  tag: "Plant A",
  id: "parent",
  timezone: "Asia/Kolkata",
  condition: "healthy",
  availability: "known_available",
  subsystems: [],
  observed_downtime_min: 180,
  forecasts: [
    { profile: "A04", date: "2026-06-09", method: "formula", booked: false },
  ],
  group_id: "g",
  group_name: "Test",
  equipment_type_id: "type",
  equipment_type: "Engine",
};
const group = {
  name: "Test",
  total: 10,
  available: 7,
  unavailable: 2,
  unknown: 1,
  percentage: 70,
  assets: [asset],
  condition: { healthy: 5, watch: 1, critical: 1, unassessed: 3 },
  sources: { assessed_at: {}, availability_observed_at: {} },
  subsystems: [
    { profile: "A04", total: 1, unknown: 1, available: 0, unavailable: 0 },
  ],
  days: [
    {
      date: "2026-07-01",
      minimum: 8,
      available: 8,
      margin: 0,
      exposure: ["parent"],
      shortfall: 0,
      exposed_shortfall: 1,
      outages: [],
      unknown: [],
      commitments: { a: 2 },
      contributors: [{ asset_id: "parent", forecast: true, jobs: [], days: 2 }],
    },
  ],
};

describe("Wave 5 reporting views", () => {
  it("separates the denominator, conditions, system population and an empty group", () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const f = TestBed.createComponent(AvailabilitySummaryComponent);
    f.componentRef.setInput("group", group);
    f.detectChanges();
    const read = () => f.nativeElement.textContent;
    expect(read()).toContain("7/10 available");
    expect(read()).toContain("1 day at risk");
    expect(f.nativeElement.querySelector("details").open).toBe(false);
    expect(read()).toContain("180 min recorded");
    expect(read()).toContain("No confirmed work");
    expect(read()).toContain("3 Unassessed");
    expect(read()).toContain("0/1 applicable parents");
    f.componentRef.setInput("group", {
      ...group,
      total: 0,
      available: 0,
      percentage: null,
    });
    f.detectChanges();
    expect(read()).toContain("No assets in this group");
    expect(read()).not.toContain("7/10 available");
  });
  it("retains an equivalent table and links distinct contributors", () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const chart = TestBed.createComponent(CapacityProjectionChartComponent);
    chart.componentRef.setInput("group", group);
    chart.detectChanges();
    expect(chart.nativeElement.querySelector("tbody").textContent).toContain(
      "8 / 8",
    );
    expect(chart.nativeElement.querySelector("tbody").textContent).not.toContain("Plant A");
    expect(chart.nativeElement.querySelector(".bar .hatch").style.width).toBe("10%");
    chart.componentRef.setInput("day", "2026-07-01");
    chart.detectChanges();
    expect(chart.nativeElement.querySelector(".day-details").textContent).toContain("Plant A");
    expect(chart.nativeElement.querySelector(".day-details").textContent).toContain("2 required");
    const f = TestBed.createComponent(ShortfallContributorsComponent);
    f.componentRef.setInput("group", group);
    f.detectChanges();
    expect(f.nativeElement.querySelector("a").getAttribute("href")).toBe(
      "/pm/assets/parent",
    );
    expect(f.nativeElement.textContent).toContain("2 shortfall days");
  });
  it("shows five capacity dates per page and lets the user pick a later date", () => {
    const fixture = TestBed.createComponent(CapacityProjectionChartComponent);
    const dates = Array.from({ length: 12 }, (_, i) => `2026-07-${String(i + 1).padStart(2, "0")}`);
    const days = dates.map((date) => ({ ...group.days[0], date }));
    fixture.componentRef.setInput("group", { ...group, days });
    fixture.detectChanges();

    const page = fixture.nativeElement as HTMLElement;
    const shown = () => Array.from(page.querySelectorAll("tbody th button"), (row) => row.textContent?.trim());
    const pager = page.querySelector('[aria-label="Daily capacity pagination"]')!;
    const [previous, next] = pager.querySelectorAll("button");
    const picked: string[] = [];
    fixture.componentInstance.pick.subscribe((date) => picked.push(date));

    expect(shown()).toEqual(dates.slice(0, 5));
    expect(previous.disabled).toBe(true);
    next.click();
    fixture.detectChanges();
    expect(shown()).toEqual(dates.slice(5, 10));
    page.querySelector<HTMLButtonElement>("tbody th button")!.click();
    expect(picked).toEqual([dates[5]]);
    next.click();
    fixture.detectChanges();
    expect(shown()).toEqual(dates.slice(10));
    expect(next.disabled).toBe(true);
    previous.click();
    fixture.detectChanges();
    expect(shown()).toEqual(dates.slice(5, 10));
    page.querySelectorAll<HTMLButtonElement>(".days .column")[11].click();
    fixture.detectChanges();
    expect(picked.at(-1)).toBe(dates[11]);
    expect(shown()).toEqual(dates.slice(10));
  });
  it("keeps null distinct from zero and submits only a reasoned version in whole minutes", () => {
    const f = TestBed.createComponent(AssumptionFormComponent);
    f.componentRef.setInput("assets", [asset]);
    f.detectChanges();
    const results: Types["Assumption"][] = [];
    const page = f.componentInstance;
    page.submitVersion.subscribe((v) => results.push(v));
    page.form.patchValue({ minutes: -1, reason: " ", name: "Test" });
    page.save();
    page.form.patchValue({ minutes: 0.2, reason: "Update" });
    page.save();
    expect(results.length).toBe(0);
    page.form.patchValue({ minutes: 0, parts: 0 });
    page.save();
    expect(results[0]).toMatchObject({
      downtime_min: 0,
      parts_minor: 0,
      other_minor: null,
      group_id: "g",
    });
    expect(money(null)).toBe("Not available");
    expect(money(0)).not.toBe("Not available");
  });
  it("renders partial totals and negative estimates with a pinned assumption", () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const f = TestBed.createComponent(CostBreakdownComponent);
    const side = {
      status: "Partial",
      total_minor: 0,
      missing: ["parts"],
      basis: "recorded",
      downtime_min: 60,
      lines: [{ kind: "parts", amount_minor: null, basis: "projected" }],
    };
    f.componentRef.setInput("assets", [asset]);
    f.componentRef.setInput("report", {
      id: "prior",
      scope: { asset_ids: ["parent"] },
      assumptions: { name: "Base", alternative: "breakdown", version_no: 1 },
      result: {
        planned: side,
        alternative: { ...side, basis: "assumed", events: 1 },
        difference: {
          minutes: -60,
          amount_minor: null,
          message: "The alternative is estimated to be better",
        },
      },
    });
    f.detectChanges();
    const text = f.nativeElement.textContent;
    for (const s of [
      "Partial",
      "Not available",
      "Base v1",
      "-60 min",
      "alternative is estimated to be better",
    ])
      expect(text).toContain(s);
  });
  it("keeps previous and revised values separate without mutating the audit projection", () => {
    const record = {
      previous: { day: "09", units: 0 },
      new: { day: "11", reason: "Revision", actor_roles: ["planner"] },
    } as unknown as Types["AuditView"];
    expect(fields(record)).toEqual([
      { key: "day", before: "09", after: "11" },
      { key: "units", before: "0", after: "Not recorded" },
      { key: "reason", before: "Not recorded", after: "Revision" },
    ]);
    expect(record.previous?.["day"]).toBe("09");
    expect(
      fields({
        previous: { command: { finding: "not_verified" } },
        new: { command: { finding: "suspected_confirmed" } },
      } as unknown as Types["AuditView"]),
    ).toEqual([
      {
        key: "command.finding",
        before: "not_verified",
        after: "suspected_confirmed",
      },
    ]);
  });
});
