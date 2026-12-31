import { OverlayContainer } from "@angular/cdk/overlay";
import {
  HttpHeaders,
  HttpResponse,
  provideHttpClient,
} from "@angular/common/http";
import {
  HttpTestingController,
  provideHttpClientTesting,
} from "@angular/common/http/testing";
import { signal } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SessionStore, Types } from "../core/session";
import {
  reportKinds,
  ReportActionComponent,
  ReportDownloadComponent,
  verifiedFile,
} from "./reports";

const base = "/api/v1/pm/reports";
const digest =
  "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
const ready: Types["ReportState"] = {
  data_origin: "synthetic",
  report_id: "rid",
  run_id: "run",
  format: "csv",
  kind: "health",
  as_of: "2026-06-05T02:00:00.000Z",
  state: "ready",
  digest,
  size: 3,
};
const headers = new HttpHeaders({
  "Content-Type": "text/csv; charset=utf-8",
  "Content-Length": "3",
  "X-Content-SHA256": digest,
  "X-Data-Origin": "synthetic",
});
const bytes = new Uint8Array([97, 98, 99]).buffer;
const response = (h: HttpHeaders) =>
  new HttpResponse({ body: bytes, headers: h });
async function settle() {
  for (let i = 0; i < 8; i++) await Promise.resolve();
}

describe("Scoped reports", () => {
  let http: HttpTestingController;
  const epoch = signal(1);
  const grant = signal(true);
  beforeEach(() => {
    grant.set(true);
    epoch.set(1);
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        {
          provide: SessionStore,
          useValue: {
            epoch,
            can: () => grant(),
            current: () => ({
              scopes: { "pm.asset.read": ["g", "h"], "pm.history.read": ["g"] },
            }),
          },
        },
      ],
    });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => {
    http.verify();
    vi.unstubAllGlobals();
  });

  it("exposes exactly 13 report choices through authorized hosts", () => {
    const { assets, readiness, costs, history } = reportKinds;
    expect(new Set([...assets, ...readiness, ...costs, ...history]).size).toBe(
      13,
    );
    grant.set(false);
    const f = TestBed.createComponent(ReportActionComponent);
    f.componentRef.setInput("hostPage", "assets");
    f.detectChanges();
    expect(f.nativeElement.querySelector('button[aria-haspopup="dialog"]')).toBeNull();
  });

  it("restricts history groups, freezes bounds and pairs from the original selection", async () => {
    const f = TestBed.createComponent(ReportActionComponent);
    f.componentRef.setInput("hostPage", "history");
    f.detectChanges();
    const ui = f.componentInstance;
    const loading = ui.refresh();
    http.expectOne("/api/v1/pm/readiness").flush({
      items: [
        { id: "g", name: "Group" },
        { id: "h", name: "Other" },
      ],
      as_of: ready.as_of,
    });
    await loading;
    expect(ui.groups()).toEqual([{ id: "g", name: "Group" }]);
    ui.form.controls.scope_ids.setValue([]);
    ui.submit();
    http.expectNone(base);
    ui.form.controls.scope_ids.setValue(["g"]);
    ui.submit();
    const initial = http.expectOne(base);
    expect(initial.request.body.kind).toBe("history");
    expect(initial.request.body.scope_ids).toEqual(["g"]);
    initial.flush({
      ...ready,
      state: "queued",
      kind: "history",
      format: "pdf",
    });
    await settle();
    const scheduled = ui.scheduled()!;
    ui.form.controls.from_at.setValue("2026-05-01T08:00:00");
    ui.paired.set(true);
    ui.pair(scheduled);
    const pair = http.expectOne(base);
    expect(pair.request.body).toEqual({
      ...initial.request.body,
      format: "csv",
      source_report_id: "rid",
    });
    pair.flush({ ...ready, report_id: "paired" });
    await settle();
    expect(ui.scheduled()?.ids).toEqual(["rid", "paired"]);
    ui.dismiss();
    expect(ui.scheduled()).toBeNull();
  });

  it("lets the user select permitted report groups individually or together", async () => {
    const fixture = TestBed.createComponent(ReportActionComponent);
    fixture.componentRef.setInput("hostPage", "assets");
    fixture.componentRef.setInput("groupId", "g");
    const ui = fixture.componentInstance;
    fixture.detectChanges();
    fixture.nativeElement.querySelector('button[aria-haspopup="dialog"]').click();
    http.expectOne("/api/v1/pm/readiness").flush({
      items: [
        { id: "g", name: "Fleet North" },
        { id: "h", name: "Fleet South" },
        { id: "outside", name: "Outside scope" },
      ],
      as_of: ready.as_of,
    });
    await fixture.whenStable();
    const dialog = TestBed.inject(OverlayContainer).getContainerElement();
    const choices = dialog.querySelectorAll<HTMLInputElement>(
      ".scope-options input",
    );
    expect(Array.from(choices, (choice) => choice.checked)).toEqual([true, false]);
    choices[1].click();
    expect(ui.form.controls.scope_ids.value).toEqual(["g", "h"]);
    ui.toggleGroups();
    ui.submit();
    http.expectNone(base);
    ui.toggleGroups();
    expect(ui.form.controls.scope_ids.value).toEqual(["g", "h"]);
  });

  it("aborts in-flight status reads when a component is dismissed or the session changes", () => {
    for (const change of ["destroy", "session"]) {
      const f = TestBed.createComponent(ReportDownloadComponent);
      f.componentRef.setInput("reportId", "rid");
      f.detectChanges();
      const call = http.expectOne(base + "/rid");
      if (change === "destroy") f.destroy();
      else {
        epoch.set(2);
        f.detectChanges();
      }
      expect(call.cancelled).toBe(true);
    }
  });

  it("does not offer a file from an unsuccessful render", async () => {
    const f = TestBed.createComponent(ReportDownloadComponent);
    f.componentRef.setInput("reportId", "rid");
    f.detectChanges();
    http.expectOne(base + "/rid").flush({ ...ready, state: "failed" });
    await settle();
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain("Rendering failed");
    expect(f.nativeElement.querySelector("button")).toBeNull();
  });

  it("discards a ready file when the download grant changes", async () => {
    const f = TestBed.createComponent(ReportDownloadComponent);
    f.componentRef.setInput("reportId", "rid");
    f.detectChanges();
    http.expectOne(base + "/rid").flush(ready);
    await settle();
    const downloading = f.componentInstance.download(ready);
    http
      .expectOne(base + "/rid/file")
      .flush(new ArrayBuffer(0), { status: 403, statusText: "Forbidden" });
    await downloading;
    expect(f.componentInstance.status()).toBeNull();
    expect(f.componentInstance.retry()).toBe(false);
  });

  it("checks state, size, type, origin and computed SHA-256 before creating any file", async () => {
    const hashed = vi.fn(
      async () =>
        new Uint8Array(digest.match(/../g)!.map((v) => parseInt(v, 16))).buffer,
    );
    vi.stubGlobal("crypto", { subtle: { digest: hashed } });
    for (const h of [
      headers.set("Content-Type", "text/html"),
      headers.delete("X-Data-Origin"),
      headers.set("Content-Length", "2"),
      headers.delete("X-Content-SHA256"),
    ]) {
      await expect(verifiedFile(ready, response(h))).rejects.toThrow();
    }
    await expect(
      verifiedFile({ ...ready, state: "queued" }, response(headers)),
    ).rejects.toThrow();
    expect(hashed).not.toHaveBeenCalled();
    expect((await verifiedFile(ready, response(headers))).size).toBe(3);
    hashed.mockResolvedValueOnce(new Uint8Array(32).buffer);
    await expect(verifiedFile(ready, response(headers))).rejects.toThrow();
  });
});
