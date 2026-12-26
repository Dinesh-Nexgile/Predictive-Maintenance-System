import { Component, effect, inject, signal } from "@angular/core";
import { FormsModule, ReactiveFormsModule, Validators } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { ApiClient, Problem, ProblemHandler } from "../core/api";
import { Types } from "../core/session";
import {
  BasisLabelComponent,
  ClockComponent,
  LoadStateComponent,
  ProblemPanelComponent,
  SiteDatePipe,
} from "../shared/display";
import { decide } from "../shared/dialog";
import { FeedService, ResetActionComponent } from "./feed";
import { ReportDownloadComponent } from "./reports";
import { live, WorkPage } from "./work";

type View = Types["PlaybackView"];
type Action = "start" | Types["PlaybackCommand"]["action"];

@Component({
  selector: "app-playback-page",
  providers: live,
  imports: [
    FormsModule,
    ReactiveFormsModule,
    RouterLink,
    BasisLabelComponent,
    ClockComponent,
    LoadStateComponent,
    ProblemPanelComponent,
    SiteDatePipe,
    ResetActionComponent,
    ReportDownloadComponent,
  ],
  templateUrl: "./playback.html",
  styles: [
    `
      :host {
        display: block;
        overflow-wrap: anywhere;
      }
      .progress {
        display: flex;
        flex-wrap: wrap;
        gap: 0.55rem;
        padding: 0;
        list-style: none;
      }
      .progress li {
        border-bottom: 0.18rem solid var(--line);
        padding: 0.45rem 0.6rem;
      }
      [aria-current="step"] {
        color: white;
        background: var(--navy);
        font-weight: 700;
      }
      .inspect {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(19rem, 100%), 1fr));
        gap: 1rem;
      }
      .inspect > * {
        min-width: 0;
      }
      .proof {
        padding-inline-start: 1.25rem;
      }
      .proof li {
        margin-bottom: 0.55rem;
      }
      .brief {
        border-inline-start: 0.3rem solid var(--teal);
      }
      .prompt {
        display: grid;
        gap: 0.8rem;
      }
      code {
        white-space: normal;
      }
    `,
  ],
})
export class PlaybackPageComponent extends WorkPage<View> {
  private readonly api = inject(ApiClient);
  private readonly errors = inject(ProblemHandler);
  readonly feed = inject(FeedService);
  readonly phases = [
    "Healthy",
    "Monitoring",
    "Warning",
    "Proposed",
    "Booked",
    "Working",
    "Evidence",
    "Summary",
  ];
  readonly mode = this.formBuilder.control<View["mode"]>("standard");
  readonly password = this.formBuilder.control("", [
    Validators.required,
    Validators.maxLength(256),
  ]);
  readonly consent = this.formBuilder.control(false, Validators.requiredTrue);
  readonly reason = this.formBuilder.control("", [
    Validators.required,
    Validators.pattern(/\S/),
    Validators.maxLength(500),
  ]);
  readonly busy = signal(false);
  readonly failure = signal<Problem | null>(null);
  private retry?: { request: string; key: string };

  constructor() {
    super();
    this.watch(["feed", "job", "condition", "booking"], async (options) => {
      const feed =
        this.feed.view() ?? (await this.api.get("/api/v1/pm/feed", options));
      this.feed.accept(feed);
      const next = await this.api.get("/api/v1/pm/runs/{id}/playback", {
        ...options,
        id: feed.run_id,
      });
      if (!options.signal.aborted && !this.mode.dirty)
        this.mode.setValue(next.mode);
      return next;
    });
    void this.refresh();
    let identity: string | undefined;
    effect(() => {
      const run = this.data();
      const next =
        run && this.feed.control() && this.session.can("pm.feed.control")
          ? JSON.stringify([
              run.run_id,
              run.planner_id,
              run.technician_id,
              run.script_digest,
            ])
          : undefined;
      if (identity !== next) {
        this.password.reset();
        this.consent.reset();
        this.reason.reset();
        this.retry = undefined;
        identity = next;
      }
    });
    this.owner.onDestroy(() => this.password.reset());
  }

  seconds(ms: number) {
    return Math.floor(ms / 1000);
  }

  async send(action: Action) {
    const current = this.data();
    if (!this.ready() || !current || !this.feed.control() || this.busy())
      return;
    const signIn = action === "start" || action === "resume";
    const replay = action === "replay";
    if (signIn) {
      this.password.markAsTouched();
      this.consent.markAsTouched();
      if (this.password.invalid || this.consent.invalid) return;
    }
    if (replay) {
      this.reason.markAsTouched();
      if (this.reason.invalid) return;
      if (
        !(await decide(this.dialog, {
          action: "Archive and replay",
          summary:
            "Archive the database, replace the run with a fresh copy of this fixture and sign everyone out? Unsaved changes will be lost. Only the five newest archives are kept.",
        }))
      )
        return;
    }
    if (
      action === "stop" &&
      !(await decide(this.dialog, {
        action: "Stop playback",
        summary:
          "End this script permanently? The feed and all accepted work remain in place.",
      }))
    )
      return;
    if (this.owner.destroyed || this.busy()) return;
    const base = { run_id: current.run_id, expected_version: current.version };
    const request = JSON.stringify([
      action,
      base,
      this.mode.value,
      this.reason.value,
    ]);
    if (request !== this.retry?.request)
      this.retry = { request, key: crypto.randomUUID() };
    const params = {
      id: current.run_id,
      version: current.version,
      key: this.retry.key,
    };
    const secret = this.password.value;
    this.password.reset();
    this.consent.reset();
    this.busy.set(true);
    this.failure.set(null);
    try {
      let result: View | Types["ResetReceipt"];
      if (action === "start") {
        if (!current.journey || !current.planner_id || !current.technician_id)
          return;
        result = await this.api.post(
          "/api/v1/pm/runs/{id}/playback",
          {
            ...base,
            fixture: current.fixture,
            journey: current.journey,
            script_digest: current.script_digest,
            planner_id: current.planner_id,
            technician_id: current.technician_id,
            mode: this.mode.value,
            consent: true,
            technician_password: secret,
          },
          params,
        );
      } else {
        result = await this.api.post(
          "/api/v1/pm/runs/{id}/commands",
          {
            ...base,
            action,
            confirm: replay,
            consent: signIn,
            ...(signIn ? { technician_password: secret } : {}),
            ...(replay ? { reason: this.reason.value.trim() } : {}),
          },
          params,
        );
      }
      this.retry = undefined;
      if ("signed_out" in result && result.signed_out) {
        this.state.clear();
        this.reason.reset();
        this.feed.changedRun();
        return;
      }
    } catch (error) {
      this.failure.set(this.errors.parse(error));
    } finally {
      this.busy.set(false);
    }
    if (!this.owner.destroyed && this.session.can("pm.feed.control"))
      await this.refresh();
  }
}
