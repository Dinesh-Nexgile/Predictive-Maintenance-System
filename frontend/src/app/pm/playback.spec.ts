import { provideHttpClient, withInterceptors } from "@angular/common/http";
import {
  HttpTestingController,
  provideHttpClientTesting,
} from "@angular/common/http/testing";
import { TestBed } from "@angular/core/testing";
import { provideRouter } from "@angular/router";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { clientHeaders } from "../core/api";
import { SessionStore, Types } from "../core/session";
import { PlaybackPageComponent } from "./playback";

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

describe("Playback consent and scoped updates", () => {
  let http: HttpTestingController;
  let session: SessionStore;
  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([clientHeaders])),
        provideHttpClientTesting(),
      ],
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
    const start = http.expectOne(path);
    expect(start.request.headers.get("If-Match")).toBe('"2"');
    expect(start.request.headers.has("Idempotency-Key")).toBe(true);
    expect(start.request.body).toMatchObject({
      mode: "quick",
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
    };
    http.expectOne(path).flush(paused);
    await settle();
    f.detectChanges();
    const content = f.nativeElement.textContent;
    expect(content).toContain("First detector · formula");
    expect(content).toContain("Selected forecast · model");
    expect(content).toContain("Evidence at approval · formula, model");
    expect(content).toContain("Comparable healthy readings · 5");
    expect(content).toContain("Profile revision · 6");
    expect(content).toContain(paused.fixture_digest);
    page.password.setValue("private");
    page.consent.setValue(true);
    const refresh = page.refresh();
    http.expectOne(path).flush({ ...paused, technician_id: "changed" });
    await refresh;
    f.detectChanges();
    expect(page.password.value).toBe("");
    expect(page.consent.value).toBe(false);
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
