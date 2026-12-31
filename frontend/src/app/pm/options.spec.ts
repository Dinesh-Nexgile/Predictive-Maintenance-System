import { TestBed } from "@angular/core/testing";
import { provideRouter } from "@angular/router";
import { describe, it, expect } from "vitest";
import {
  DemandTableComponent,
  ResourceConflictComponent,
  supplyKey,
} from "./demand";
import { explain, PlanComparisonComponent } from "./whatif";

describe("What-if planning and resource projections", () => {
  it("describes deliberate changes without treating unknown estimates as zero", () => {
    expect(
      explain(
        {
          kind: "minimum",
          min_available: 7,
          from_date: "2026-06-09",
          to_date: "2026-06-09",
        },
        undefined,
        [],
      ),
    ).toBe("Minimum 7 assets · 9 Jun 2026");
    expect(
      explain(
        {
          kind: "crew",
          skill_id: "s",
          site_id: "p",
          capacity_date: "2026-06-09",
          capacity_min: 0,
        },
        undefined,
        [{ id: "s", label: "Fitter" }],
      ),
    ).toContain("Fitter · 0 min · 9 Jun 2026");
    const day = {
      date: "2026-06-09",
      available: 8,
      minimum: 8,
      shortfall: 0,
      commitments: 1,
    };
    const approved = {
      days: [day],
      shortfall_days: [],
      late_jobs: [],
      downtime_min: 240,
      observed_min: 0,
      cost_minor: null,
      subtotal_minor: 0,
      currency: "INR",
      missing: ["032d1f3e-19bb-5605-82d3-b4347ec59dd0 · parts", "another-type · parts"],
      cost_lines: [],
      jobs: [],
    };
    const proposed = {
      ...approved,
      days: [{ ...day, available: 7, shortfall: 1 }],
      shortfall_days: [day.date],
      late_jobs: ["Job 16"],
    };
    const fixture = TestBed.createComponent(PlanComparisonComponent);
    fixture.componentRef.setInput("result", {
      approved,
      proposed,
      assumptions: [],
    });
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const value of [
      "8 / 8",
      "7 / 8",
      "0 → 1",
      "Job 16",
      "Incomplete",
      "Missing cost data for Parts.",
      "4 h 0 min",
    ])
      expect(text).toContain(value);
    expect(text).not.toContain("032d1f3e");
    expect(text).not.toContain("INR 0.00");
    expect(fixture.nativeElement.querySelector("details").open).toBe(false);
  });
  it("keeps potential quantities separate and does not expose reservation controls to readers", () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const fixture = TestBed.createComponent(DemandTableComponent);
    const work = {
      job_id: "J1",
      code: "Service",
      action: "Bearing",
      quantity: 1,
      basis: "booking",
      start_at: "2026-06-11T02:30:00Z",
      review_required: true,
    };
    fixture.componentRef.setInput("rows", [
      {
        date: "2026-06-11",
        site: "North",
        kind: "part",
        name: "Pump kit",
        unit: "units",
        available: 0,
        reserved: 1,
        confirmed: 1,
        potential: 2,
        remaining: 0,
        covered: 1,
        deliveries: [],
        demand: [work],
        limitation: "Lead time not reliable",
      },
    ]);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const value of [
      "Pump kit",
      "Review required",
      "Lead time not reliable",
      "Forecast",
    ])
      expect(text).toContain(value);
    expect(fixture.nativeElement.querySelector("button")).toBeNull();
    fixture.componentRef.setInput("manage", true);
    fixture.detectChanges();
    let emitted: unknown;
    fixture.componentInstance.reserve.subscribe((w) => (emitted = w));
    fixture.nativeElement.querySelector("button").click();
    expect(emitted).toEqual(work);
  });
  it("keeps deliveries with the right resource and distinguishes unknown supply from zero", () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const fixture = TestBed.createComponent(DemandTableComponent);
    const line = {
      date: "2026-06-11",
      site: "North",
      kind: "part",
      name: "Pump kit",
      unit: "units",
      available: null,
      reserved: null,
      remaining: null,
      confirmed: 0,
      potential: 0,
      demand: [],
      deliveries: [],
    };
    fixture.componentRef.setInput("rows", [
      line,
      {
        ...line,
        name: "Seal kit",
        available: 0,
        reserved: 0,
        remaining: 0,
        deliveries: [{ id: "D1", quantity: 3, expected_date: "2026-06-15", reserved: 1 }],
      },
    ]);
    fixture.detectChanges();
    const [pump, seal] = fixture.nativeElement.querySelectorAll("tbody");
    expect(pump.textContent).toContain("Unconfirmed");
    expect(pump.textContent).not.toContain("Expected deliveries");
    expect(seal.textContent).not.toContain("Unconfirmed");
    expect(seal.textContent).toContain("Expected deliveries");
    expect(seal.textContent).toContain("3 on 15 Jun 2026");
    expect(seal.textContent).toContain("1 held");
  });
  it("shows generic conflicts without inventing a replacement", () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const fixture = TestBed.createComponent(ResourceConflictComponent);
    fixture.componentRef.setInput("row", {
      name: "Pump kit",
      date: "2026-06-11",
      site: "North",
      causes: ["A constraint outside your scope applies."],
      competing_jobs: [],
      alternatives: [],
    });
    fixture.componentRef.setInput("work", []);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    expect(text).toContain("A constraint outside your scope applies.");
    expect(text).toContain("No verified alternative");
    expect(text).not.toContain("Competing work");
  });
  it("uses distinct identities for shifts on adjacent days", () => {
    const row = {
      data_origin: "synthetic" as const,
      site_id: "s",
      skill_id: "x",
      capacity_date: "2026-06-10",
      capacity_min: 480,
      version: 1,
    };
    expect(supplyKey(row)).not.toBe(
      supplyKey({ ...row, capacity_date: "2026-06-11" }),
    );
    expect(supplyKey(row)).toBe(
      supplyKey({ ...row, version: 2, capacity_min: 90 }),
    );
  });
});
