import { provideHttpClient, withInterceptors } from "@angular/common/http";
import {
  HttpTestingController,
  provideHttpClientTesting,
} from "@angular/common/http/testing";
import { TestBed } from "@angular/core/testing";
import { Component, input } from "@angular/core";
import { By } from "@angular/platform-browser";
import { provideRouter } from "@angular/router";
import { of, Subject } from "rxjs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clientHeaders } from "../core/api";
import { SessionStore, Types } from "../core/session";
import { FeedService, ResetActionComponent } from "./feed";
import { playbackDatasets } from "./equipment-domains";
import { PlaybackMonitorComponent } from "./playback-monitor";
import { PlaybackPageComponent } from "./playback";
import { PlaybackPickerComponent } from "./playback-picker";
import type { Recording } from "./playback-recording";
import { PlaybackResultsComponent } from "./playback-results";
import { PmUpdateService } from "./updates";

const pm = "/api/v1/pm/";
const path = pm + "runs/run/playback";
const feed: Types["FeedView"] = {
  data_origin: "synthetic",
  state: "paused",
  run_id: "run",
  version: 2,
  can_control: true,
  can_reset: true,
  fixture: "june",
  fixtures: ["june", "air", "marine"],
};
const view: Types["PlaybackView"] = {
  data_origin: "synthetic",
  fixture: "june",
  journey: "J1",
  target: "Test target",
  script_digest: "a".repeat(64),
  planner_id: "planner",
  technician_id: "tech",
  mode: "standard",
  speed: 2,
  target_seconds: 300,
  elapsed_ms: 0,
  held_ms: 0,
  run_id: "run",
  version: 2,
  state: "ready",
  phase: "Healthy",
  message: "Confirm",
  clock: "2026-06-01T00:30:00.000Z",
  processed_seq: 0,
  checks: [],
  windows: [],
  forecasts: [],
  steps: [],
};
async function settle() {
  for (let n = 0; n < 12; n++) await Promise.resolve();
}

@Component({ selector: "app-playback-results", template: "<ng-content />" })
class PlaybackResultsStub {
  readonly run = input.required<Types["PlaybackView"]>();
  readonly recording = input<Recording | null>(null);
}

@Component({ selector: "app-playback-monitor", template: "" })
class PlaybackVisualizationStub {
  readonly guided = input.required<Types["PlaybackView"]>();
  readonly focusId = input("");
}

describe("Playback consent and scoped updates", () => {
  let http: HttpTestingController;
  let session: SessionStore;
  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([clientHeaders])),
        provideHttpClientTesting(),
        FeedService,
        PmUpdateService,
      ],
    });
    TestBed.overrideComponent(PlaybackPageComponent, {
      remove: { imports: [PlaybackResultsComponent, PlaybackMonitorComponent] },
      add: { imports: [PlaybackResultsStub, PlaybackVisualizationStub] },
    });
    http = TestBed.inject(HttpTestingController);
    session = TestBed.inject(SessionStore);
    const expires = new Date(Date.now() + 3600000).toISOString();
    session.accept({
      data_origin: "synthetic",
      permissions: ["pm.asset.read", "pm.feed.control"],
      user: {
        data_origin: "synthetic",
        username: "pm_planner",
        display_name: "Planner",
        id: "planner",
        status: "active",
        version: 1,
        must_change_password: false,
        assignments: [],
      },
      scopes: {},
      expires_at: expires,
      idle_expires_at: expires,
      csrf_token: "csrf",
    });
  });
  afterEach(() => http.verify({ ignoreCancelled: true }));

  it("distinguishes direct loads from permitted workspace switches", () => {
    const allowed = ["june", "land-extra", "factory", "air", "marine", "all-equipment"];
    const single = playbackDatasets("factory", allowed);
    expect(single.map(item => item.name)).toEqual(["Land", "Factory", "Aviation", "Marine", "All equipment"]);
    expect(single.map(item => item.target)).toEqual(["june", undefined, "air", "marine", "all-equipment"]);
    expect(playbackDatasets("factory", ["factory", "air"]).map(item => item.code)).toEqual(["factory", "air"]);
    expect(playbackDatasets("land-extra", []).map(item => item.code)).toEqual(["land"]);
    const combined = playbackDatasets("all-equipment", allowed);
    expect(combined).toHaveLength(4);
    expect(combined.every(item => !item.target)).toBe(true);
  });

  it("explains a recorded anomaly and forecast after the guided alert closes", async () => {
    const fixture = TestBed.createComponent(PlaybackResultsComponent);
    fixture.componentRef.setInput("run", { ...view, state: "done", alert_id: "alert", processed_seq: 3 });
    fixture.detectChanges();
    http.expectOne(pm + "updates").flush({ items: [], after: "seq", run_id: "run", feed });
    http.expectOne(pm + "alerts?limit=200").flush({ items: [], total: 0, next_cursor: null });
    http.expectOne(pm + "assets?limit=200").flush({ items: [{
      id: "asset", tag: "LV-07", condition: "healthy", components: [{
        id: "pump", name: "Cooling pump", signals: [{ id: "vibration", name: "vibration", value: 2.5, unit: "mm/s" }],
      }],
    }], total: 1, next_cursor: null });
    await settle();
    http.expectOne(pm + "alerts/alert").flush({
      id: "alert", asset_id: "asset", tag: "LV-07", component_id: "pump",
      component_name: "Cooling pump", anomaly_id: "anomaly", urgency: "high", state: "closed",
      next_action: "Inspect the pump mounting.",
    });
    await settle();
    http.expectOne(pm + "components/pump/forecasts?limit=10").flush({ items: [{
      status: "available", remaining_expected: 120, consumed_usage: 20,
    }], anomaly_ids: ["previous", "anomaly"] });
    await settle();
    http.expectOne(pm + "anomalies/previous").flush({
      id: "previous", issue_group: "temperature_drift", severity: "watch", status: "inactive",
      detected_at: "2026-06-01T00:10:00.000Z", method: "formula", signal_ids: [],
      history: [],
    });
    http.expectOne(pm + "anomalies/anomaly").flush({
      id: "anomaly", issue_group: "primary_drift", severity: "watch", status: "inactive",
      change_began_at: "2026-06-01T00:15:00.000Z", detected_at: view.clock, method: "formula",
      signal_ids: ["vibration"], history: [{ change: "cleared", occurred_at: "2026-06-01T01:15:00.000Z" }],
    });
    await settle();
    fixture.detectChanges();
    const content = fixture.nativeElement.textContent;
    expect(content).toContain("LV-07 · Cooling pump");
    expect(content).toContain("High priority · Closed");
    expect(fixture.nativeElement.querySelector(".detection .status").textContent).toContain("Watch · Inactive");
    expect(content).toMatch(/Statistical check\s*·\s*Vibration/);
    expect(fixture.nativeElement.querySelector(".priority .selected").textContent).toBe("High");
    expect(fixture.nativeElement.querySelector(".life .dial").textContent).toContain("83%");
    expect(content).toMatch(/Change began\s*1 Jun, 05:45:00 IST/);
    expect(content).toMatch(/Detected\s*1 Jun, 06:00:00 IST/);
    expect(content).toMatch(/Cleared\s*1 Jun, 06:45:00 IST/);
    expect(content).toMatch(/Previous anomalies\s*Temperature drift\s*·\s*1 Jun, 05:40:00 IST/);
    expect(content).toContain("100 operating hours");
    expect(content).toContain("Inspect the pump mounting.");
    expect(fixture.nativeElement.querySelectorAll(".result-metrics dd")[1].textContent).toBe("0");
  });

  it("waits for a real component selection when the run has no alert or guided target", async () => {
    const fixture = TestBed.createComponent(PlaybackResultsComponent);
    fixture.componentRef.setInput("run", { ...view, state: "unavailable", target: null });
    fixture.detectChanges();
    http.expectOne(pm + "updates").flush({ items: [], after: "seq", run_id: "run", feed });
    const assets = { items: [{
      id: "asset", tag: "LV-07", condition: "healthy",
      components: [{ id: "pump", name: "Cooling pump", signals: [] }],
    }], total: 1, next_cursor: null };
    http.expectOne(pm + "alerts?limit=200").flush({ items: [], total: 0, next_cursor: null });
    http.expectOne(pm + "assets?limit=200").flush(assets);
    await settle();
    fixture.detectChanges();
    const picker: HTMLDialogElement = fixture.nativeElement.querySelector("app-playback-picker dialog");
    picker.close = vi.fn();
    expect(fixture.nativeElement.querySelector(".selection").textContent).toContain("Choose a component");
    expect(fixture.nativeElement.querySelectorAll(".output-card")).toHaveLength(3);
    http.expectNone(pm + "components/pump/forecasts?limit=10");

    picker.querySelector<HTMLButtonElement>(".part")!.click();
    expect(picker.close).toHaveBeenCalledOnce();
    fixture.detectChanges();
    http.expectNone(pm + "assets?limit=200");
    await settle();
    http.expectOne(pm + "components/pump/forecasts?limit=10").flush({
      items: [{ status: "unavailable", unavailable_reason: "no_active_model" }], anomaly_ids: [],
    });
    await settle();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain("No recorded anomaly");
    expect(fixture.nativeElement.textContent).toContain("No active trained model");
    expect(fixture.nativeElement.querySelector(".life .progress")).toBeNull();
    expect(fixture.nativeElement.querySelector(".priority")).toBeNull();
  });

  it("labels prior hours as historical and excludes other components and pre-repair estimates", async () => {
    const fixture = TestBed.createComponent(PlaybackResultsComponent);
    fixture.componentRef.setInput("run", { ...view, target: "M-05 · M05" });
    fixture.detectChanges();
    http.expectOne(pm + "updates").flush({ items: [], after: "seq", run_id: "run", feed });
    http.expectOne(pm + "alerts?limit=200").flush({ items: [], total: 0, next_cursor: null });
    http.expectOne(pm + "assets?limit=200").flush({ items: [{
      id: "asset", tag: "M-05", components: [{ id: "pump", profile: "M05", name: "Supply pump", signals: [] }],
    }], total: 1, next_cursor: null });
    await settle();
    http.expectOne(pm + "components/pump/forecasts?limit=10").flush({
      items: [{ status: "unavailable", unavailable_reason: "not_steady", epoch: 1, revised_at: view.clock }],
      anomaly_ids: [],
    });
    await settle();
    const time = Date.parse(view.clock);
    const issued = new Date(time - 3600000).toISOString();
    const data = {
      component: "pump", clock: time, marks: [], versions: [{
        component_id: "pump", status: "available", epoch: 1, issued_at: issued, revised_at: issued,
        remaining_expected: 90, remaining_early: 40, remaining_late: 120, consumed_usage: 16,
      }],
    };
    fixture.componentRef.setInput("recording", data);
    fixture.detectChanges();
    const root: HTMLElement = fixture.nativeElement;
    expect(root.querySelector(".life-main")?.textContent).toContain("Estimate unavailable");
    expect(root.querySelector(".history")?.textContent).toContain("Historical");
    expect(root.querySelector(".history")?.textContent).toContain("90 operating hours at issue");
    expect(root.querySelector(".history .range")).not.toBeNull();
    fixture.componentRef.setInput("recording", { ...data, component: "motor" });
    fixture.detectChanges();
    expect(root.querySelector(".history")).toBeNull();
    fixture.componentRef.setInput("recording", { ...data, marks: [{ kind: "repair", time: time - 60000 }] });
    fixture.detectChanges();
    expect(root.querySelector(".history")).toBeNull();
  });

  it("keeps the component picker, stepper and the selected assessment in sync", async () => {
    const fixture = TestBed.createComponent(PlaybackResultsComponent);
    fixture.componentRef.setInput("run", { ...view, target: "M-01 · M01" });
    fixture.detectChanges();
    http.expectOne(pm + "updates").flush({ items: [], after: "seq", run_id: "run", feed });
    const assets = { items: [{
      id: "machine", tag: "M-01", condition: "watch",
      components: [
        { id: "motor", profile: "M01", name: "Motor", condition: "healthy", signals: [] },
        { id: "pump", profile: "M02", name: "Pump", condition: "watch", signals: [] },
      ],
    }], total: 1, next_cursor: null };
    http.expectOne(pm + "alerts?limit=200").flush({ items: [
      { id: "first", component_id: "other" },
      { id: "pump-alert", component_id: "pump", urgency: "high", state: "open", first_identified_at: view.clock },
    ], total: 2, next_cursor: null });
    http.expectOne(pm + "assets?limit=200").flush(assets);
    const answer = async (id: string) => {
      fixture.detectChanges();
      http.expectNone(pm + "alerts?limit=200");
      http.expectNone(pm + "assets?limit=200");
      await settle();
      http.expectOne(pm + "components/" + id + "/forecasts?limit=10").flush({ items: [], anomaly_ids: [] });
      await settle();
      fixture.detectChanges();
    };
    await answer("motor");
    const root: HTMLElement = fixture.nativeElement;
    root.querySelector("dialog")!.close = vi.fn();
    const rows = root.querySelectorAll<HTMLButtonElement>(".part");
    expect(rows[0].getAttribute("aria-pressed")).toBe("true");
    expect(rows[1].textContent).toContain("Watch");
    rows[1].click();
    expect(fixture.componentInstance.finding()).toBeUndefined();
    await answer("pump");
    expect(fixture.componentInstance.finding()?.alert?.id).toBe("pump-alert");
    expect(rows[1].getAttribute("aria-pressed")).toBe("true");
    expect(root.querySelector(".selection")?.textContent).toContain("M-01 · Pump");
    expect(root.querySelector(".stepper")?.textContent).toContain("2 of 2");
    expect(root.querySelector(".assessment-head")?.textContent).toContain("M-01 · Pump");
    root.querySelector<HTMLButtonElement>('[aria-label="Next component"]')!.click();
    await answer("motor");
    expect(fixture.componentInstance.finding()?.componentId).toBe("motor");
    expect(http.match({ method: "POST" })).toHaveLength(0);
  });

  it("pages a large component list and searches all pages without changing selection until confirmed", () => {
    const fixture = TestBed.createComponent(PlaybackPickerComponent);
    const parts = Array.from({ length: 217 }, (_, i) => ({
      id: String(i), tag: "EQ-" + i, name: "Motor " + i, condition: i % 2 ? "healthy" : "watch", incomplete: false,
    }));
    fixture.componentRef.setInput("parts", parts);
    fixture.componentRef.setInput("selectedId", "216");
    fixture.detectChanges();
    const picker = fixture.componentInstance;
    const root: HTMLElement = fixture.nativeElement;
    const dialog = root.querySelector("dialog")!;
    dialog.showModal = vi.fn();
    dialog.close = vi.fn();
    const selected = vi.fn();
    picker.selected.subscribe(selected);
    root.querySelector<HTMLButtonElement>(".browse")!.click();
    fixture.detectChanges();
    expect(dialog.showModal).toHaveBeenCalledOnce();
    expect(picker.start()).toBe(216);
    expect(picker.rows()).toEqual([parts[216]]);
    root.querySelector<HTMLButtonElement>('[aria-label="Previous page"]')!.click();
    fixture.detectChanges();
    expect(picker.start()).toBe(210);
    expect(root.querySelectorAll(".part")).toHaveLength(picker.pageSize);
    const field = root.querySelector("input")!;
    field.value = "motor EQ-214";
    field.dispatchEvent(new Event("input"));
    fixture.detectChanges();
    expect(picker.start()).toBe(0);
    expect(picker.rows()).toEqual([parts[214]]);
    picker.filter(field.value, "healthy");
    fixture.detectChanges();
    expect(root.querySelector(".empty-result")).toBeTruthy();
    expect(selected).not.toHaveBeenCalled();
    picker.filter(field.value, "watch");
    fixture.detectChanges();
    root.querySelector<HTMLButtonElement>(".part")!.click();
    expect(selected).toHaveBeenCalledWith("214");
    picker.step(1);
    expect(selected).toHaveBeenLastCalledWith("0");
  });

  async function setup() {
    const f = TestBed.createComponent(PlaybackPageComponent);
    f.detectChanges();
    http
      .expectOne(pm + "updates")
      .flush({ items: [], after: "seq", reload: false, run_id: "run", feed });
    http.expectOne(pm + "feed").flush(feed);
    await settle();
    return f;
  }

  it("requires consent, a second sign-in, the exact version and named actors", async () => {
    const f = await setup();
    http.expectOne(path).flush(view);
    await settle();
    f.detectChanges();
    const results = f.nativeElement.querySelector('app-playback-results');
    const controls = f.nativeElement.querySelector('.brief');
    expect(results.compareDocumentPosition(controls) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(f.debugElement.query(By.directive(PlaybackVisualizationStub))).toBeTruthy();
    expect(f.nativeElement.querySelector('.inspect')).toBeNull();
    const page = f.componentInstance;
    const form = f.nativeElement.querySelector("form");
    const submitted = new Event("submit", { bubbles: true, cancelable: true });
    form.dispatchEvent(submitted);
    expect(submitted.defaultPrevented).toBe(true);
    await settle();
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain("Consent is required");
    page.consent.setValue(true);
    page.password.setValue("transient");
    page.mode.setValue("quick");
    const pending = page.send("start");
    http.expectOne({ url: path, method: "GET" }).flush({ ...view, version: 3 });
    await settle();
    const start = http.expectOne({ url: path, method: "POST" });
    expect(start.request.headers.get("If-Match")).toBe('"3"');
    expect(start.request.headers.has("Idempotency-Key")).toBe(true);
    expect(start.request.body).toMatchObject({
      mode: "quick",
      expected_version: 3,
      consent: true,
      planner_id: "planner",
      technician_id: "tech",
      technician_password: "transient",
      script_digest: view.script_digest,
    });
    expect(page.password.value).toBe("");
    start.flush({ ...view, state: "running" });
    await settle();
    http.expectOne(path).flush({ ...view, mode: "quick", state: "running" });
    await pending;
    f.detectChanges();
    const visualization = f.debugElement.query(By.directive(PlaybackVisualizationStub))
      .componentInstance as PlaybackVisualizationStub;
    expect(visualization.guided().state).toBe("running");
    expect(visualization.guided().target).toBe(view.target);
    expect(f.nativeElement.textContent).toContain("Pause playback");
    expect(f.nativeElement.textContent).not.toContain("transient");
  });

  it("separates warning origin, selected method, verification and changed consent", async () => {
    const f = await setup();
    const page = f.componentInstance;
    const paused = {
      ...view,
      state: "paused" as const,
      phase: "Review" as const,
      first_warning: view.clock,
      method: "formula",
      forecast_method: "model",
      detectors: ["formula", "model"],
      verification_samples: 5,
      fixture_digest: "b".repeat(64),
      profile_revision: 6,
      steps: [
        { seq: 1, action: "Alert raised", phase: "Warning", actor: "planner", synthetic_at: view.clock, real_at: view.clock },
      ],
    };
    http.expectOne(path).flush(paused);
    await settle();
    f.detectChanges();
    const content = f.nativeElement.textContent;
    expect(content).toContain("First detector · formula");
    expect(content).toContain("Selected forecast");
    expect(content).toContain("Trained model");
    expect(content).toContain("Evidence at approval · formula, model");
    expect(content).toContain("Comparable healthy readings · 5");
    expect(content).toContain("Profile revision · 6");
    expect(content).not.toContain(paused.fixture_digest);
    const status = f.nativeElement.querySelector('.playback-status');
    expect(status.querySelector('h3').textContent).toBe('Playback paused');
    const actionHeading = Array.from(f.nativeElement.querySelectorAll('summary') as NodeListOf<HTMLElement>)
      .find((summary) => summary.textContent.includes('Recorded actions'))!;
    actionHeading.click();
    f.detectChanges();
    expect(actionHeading.parentElement?.textContent).toContain('Alert raised');
    expect(status.querySelector('h3').textContent).toBe('Playback paused');
    expect(http.match({ method: 'POST' })).toHaveLength(0);
    page.password.setValue("private");
    page.consent.setValue(true);
    const refresh = page.refresh();
    http.expectOne(path).flush({ ...paused, technician_id: "changed" });
    await refresh;
    f.detectChanges();
    expect(page.password.value).toBe("");
    expect(page.consent.value).toBe(false);
  });

  it("searches recorded actions by actor and phase locally and preserves open settings on refresh", async () => {
    const f = await setup();
    const done = {
      ...view, state: "done", phase: "Summary", actual_minutes: 30, assumed_minutes: 60,
      estimated_minutes: 30, steps: [
        { seq: 1, action: "alert_raised", phase: "Warning", actor: "planner", synthetic_at: view.clock, real_at: view.clock },
        { seq: 2, action: "service", phase: "Working", actor: "tech", synthetic_at: view.clock, real_at: view.clock },
      ],
    };
    http.expectOne(path).flush(done);
    await settle();
    f.detectChanges();
    const root: HTMLElement = f.nativeElement;
    expect(root.querySelector<HTMLElement>(".track span")?.style.width).toBe("50%");
    root.querySelector<HTMLButtonElement>(".settings-toggle")!.click();
    root.querySelector<HTMLButtonElement>(".filters button:last-child")!.click();
    f.detectChanges();
    expect(root.querySelector(".log ol")?.textContent).toContain("Service");
    expect(root.querySelector(".log ol")?.textContent).not.toContain("Alert raised");
    f.componentInstance.search.set("warning");
    f.detectChanges();
    expect(root.querySelector(".log ol")?.textContent).toContain("No actions match");
    root.querySelector<HTMLButtonElement>(".filters button")!.click();
    const refresh = f.componentInstance.refresh();
    http.expectOne(path).flush({ ...done, version: 3 });
    await refresh;
    f.detectChanges();
    expect(root.querySelector(".log ol")?.textContent).toContain("Alert raised");
    expect(root.querySelector(".settings-toggle")?.getAttribute("aria-expanded")).toBe("true");
    expect(http.match({ method: "POST" })).toHaveLength(0);
  });

  it("pages the filtered actions, retaining position on updates and resetting for new filters", async () => {
    const f = await setup();
    const steps = Array.from({ length: 43 }, (_, index) => ({
      seq: index + 1,
      action: index === 41 ? "service" : "advance",
      phase: "Working",
      actor: index % 2 ? "tech" : "planner",
      synthetic_at: view.clock,
      real_at: view.clock,
    }));
    const snapshot = { ...view, state: "running", phase: "Working", steps };
    http.expectOne(path).flush(snapshot);
    await settle();
    f.detectChanges();
    const page = f.componentInstance;
    const root: HTMLElement = f.nativeElement;
    const numbers = () => Array.from(root.querySelectorAll(".log .sequence"), el => Number(el.textContent));
    const click = (label: string) => {
      root.querySelector<HTMLButtonElement>('.pagination button[aria-label="' + label + '"]')!.click();
      f.detectChanges();
    };
    expect(numbers()).toEqual([1, 2, 3, 4, 5]);
    click("Next page");
    expect(numbers()).toEqual([6, 7, 8, 9, 10]);
    const refresh = page.refresh();
    http.expectOne(path).flush({ ...snapshot, version: 3 });
    await refresh;
    f.detectChanges();
    expect(page.actionPage()).toBe(2);
    click("Page 9");
    expect(numbers()).toEqual([41, 42, 43]);
    expect(root.querySelector<HTMLButtonElement>('.pagination [aria-label="Next page"]')?.disabled).toBe(true);
    page.actorFilter.set("Technician");
    f.detectChanges();
    expect(numbers()).toEqual([2, 4, 6, 8, 10]);
    click("Page 5");
    expect(numbers()).toEqual([42]);
    page.search.set("service");
    f.detectChanges();
    expect(page.actionPage()).toBe(1);
    expect(numbers()).toEqual([42]);
    expect(root.querySelector(".pagination")).toBeNull();
    page.search.set("");
    f.detectChanges();
    click("Next page");
    page.actionPageSize.set(10);
    f.detectChanges();
    expect(page.actionPage()).toBe(1);
    expect(numbers()).toHaveLength(10);
    expect(http.match({ method: "POST" })).toHaveLength(0);
  });

  it("stops the confirmed run using the version after a renewed hold", async () => {
    const f = await setup();
    http.expectOne(path).flush({ ...view, state: "running", phase: "Booked" });
    await settle();
    const page = f.componentInstance;
    const dialog = vi.spyOn(page.dialog, "open").mockReturnValue({
      afterClosed: () => of(true),
    } as ReturnType<typeof page.dialog.open>);
    const stopping = page.send("stop");
    await settle();
    http.expectOne(path).flush({ ...view, state: "paused", phase: "Booked", version: 4 });
    await settle();
    const stop = http.expectOne(pm + "runs/run/commands");
    expect(stop.request.headers.get("If-Match")).toBe('"4"');
    expect(stop.request.body).toMatchObject({ action: "stop", run_id: "run", expected_version: 4 });
    const stopped = { ...view, state: "stopped" as const, phase: "Booked" as const, version: 5 };
    stop.flush(stopped);
    await settle();
    http.expectOne(path).flush(stopped);
    await stopping;
    expect(page.data()?.state).toBe("stopped");
    dialog.mockRestore();
  });

  it("refreshes the stopped run before asking the planner to confirm a reset", async () => {
    const f = await setup();
    http.expectOne(path).flush({ ...view, state: "stopped", version: 5 });
    await settle();
    f.detectChanges();
    const page = f.componentInstance;
    const navigate = vi.spyOn(page.router, "navigateByUrl").mockResolvedValue(true);
    const dialog = vi.spyOn(page.dialog, "open").mockReturnValue({
      afterClosed: () => of(true),
    } as ReturnType<typeof page.dialog.open>);
    const action = f.debugElement.query(By.directive(ResetActionComponent))
      .componentInstance as ResetActionComponent;
    const pending = action.confirm(feed);
    expect(dialog).not.toHaveBeenCalled();
    http.expectOne(pm + "feed").flush({ ...feed, version: 5 });
    await settle();
    const reset = http.expectOne(pm + "feed/reset");
    expect(reset.request.headers.get("If-Match")).toBe('"5"');
    expect(reset.request.body).toMatchObject({ run_id: "run", expected_version: 5, confirm: true });
    reset.flush({ signed_out: true });
    await pending;
    expect(page.feed.view()).toBeNull();
    expect(navigate).toHaveBeenCalledWith("/login", { replaceUrl: true });
    navigate.mockRestore();
    dialog.mockRestore();
  });

  it('keeps the selected dataset while pausing and prevents a stale reset after confirmation', async () => {
    const f = await setup();
    http.expectOne(path).flush({ ...view, state: 'stopped', version: 5 });
    await settle();
    const page = f.componentInstance;
    const running = { ...feed, state: 'running' as const, version: 6 };
    page.feed.accept(running);
    f.detectChanges();
    const action = f.debugElement.query(By.directive(ResetActionComponent))
      .componentInstance as ResetActionComponent;
    action.fixture.setValue('air');
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('Pause to switch dataset');
    const pause = action.pause();
    http.expectOne(pm + 'feed').flush(running);
    await settle();
    const paused = { ...feed, version: 7 };
    http.expectOne(pm + 'feed/pause').flush(paused);
    await pause;
    f.detectChanges();
    expect(action.fixture.value).toBe('air');
    expect(f.nativeElement.textContent).toContain('Switch demo dataset');
    const approval = new Subject<boolean>();
    const dialog = vi.spyOn(page.dialog, 'open').mockReturnValue({
      afterClosed: () => approval,
    } as unknown as ReturnType<typeof page.dialog.open>);
    const confirming = action.confirm(paused);
    http.expectOne(pm + 'feed').flush(paused);
    await settle();
    expect(dialog).toHaveBeenCalledOnce();
    page.feed.accept({ ...running, version: 8 });
    approval.next(true);
    await settle();
    http.expectOne(pm + 'feed').flush({ ...running, version: 8 });
    await confirming;
    http.expectNone(pm + 'feed/reset');
    f.detectChanges();
    expect(f.nativeElement.querySelectorAll('app-feed-feedback [role="alert"]')).toHaveLength(1);
    expect(f.nativeElement.querySelector('app-feed-feedback .warning')).toBeNull();
    dialog.mockRestore();
  });

  it('shows the specific playback blocker and the permitted dataset choices', async () => {
    const f = await setup();
    http.expectOne(path).flush({ ...view, state: 'unavailable', message: 'The simulator has already advanced.' });
    await settle();
    f.detectChanges();
    const content = f.nativeElement.textContent;
    expect(content).toContain('The simulator has already advanced.');
    expect(content).toContain('Aviation');
    expect(content).toContain('Marine');
    expect(content).not.toContain('Start playback');
    expect(f.nativeElement.querySelector('app-playback-timeline')).toBeNull();
  });

  it('shows a single current status and progress while playback runs', async () => {
    const f = await setup();
    http.expectOne(path).flush({ ...view, state: 'running', phase: 'Monitoring' });
    await settle();
    f.detectChanges();
    const status = () => f.nativeElement.querySelector('.playback-status h3').textContent;
    const progress = () => f.nativeElement.querySelector('.playback-status progress');
    expect(status()).toBe('Monitoring equipment');
    expect(progress()).not.toBeNull();

    const advance = async (snapshot: Partial<Types['PlaybackView']>) => {
      const pending = f.componentInstance.refresh();
      http.expectOne(path).flush({ ...view, state: 'running', ...snapshot });
      await pending;
      f.detectChanges();
    };
    await advance({ phase: 'Warning', alert_id: 'alert' });
    expect(status()).toBe('Warning detected');
    await advance({ phase: 'Working', job_id: 'job' });
    expect(status()).toBe('Maintenance in progress');
    await advance({ phase: 'Evidence' });
    expect(status()).toBe('Verifying the repair');
    await advance({ phase: 'Evidence', state: 'paused' });
    expect(f.debugElement.query(By.directive(PlaybackVisualizationStub))).not.toBeNull();
    await advance({ phase: 'Summary', state: 'done', outcome: 'resolved' });
    expect(status()).toBe('Equipment returned to service');
    expect(progress()).toBeNull();
  });

  it("renders no cold sample, retains authorized stale evidence, clears on denied refresh", async () => {
    const f = await setup();
    const page = f.componentInstance;
    http.expectOne(path).error(new ProgressEvent("offline"));
    await settle();
    f.detectChanges();
    expect(f.nativeElement.textContent).not.toContain(view.target);
    let refresh = page.refresh();
    http.expectOne(path).flush({
      ...view,
      state: "paused",
      message: "Reauthorize the assignment.",
    });
    await refresh;
    refresh = page.refresh();
    http.expectOne(path).error(new ProgressEvent("offline"));
    await refresh;
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain("Refresh failed");
    expect(f.nativeElement.textContent).toContain(
      "Reauthorize the assignment.",
    );
    refresh = page.refresh();
    http
      .expectOne(path)
      .flush(
        { code: "PERMISSION_DENIED" },
        { status: 403, statusText: "Denied" },
      );
    await refresh;
    f.detectChanges();
    expect(page.data()).toBeNull();
    expect(f.nativeElement.textContent).not.toContain(view.target);
  });
});
