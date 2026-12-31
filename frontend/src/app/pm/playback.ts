import { DatePipe, NgTemplateOutlet } from "@angular/common";
import { Component, computed, effect, ElementRef, inject, linkedSignal, signal, viewChild } from "@angular/core";
import { FormsModule, ReactiveFormsModule, Validators } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { ApiClient, Problem, ProblemHandler } from "../core/api";
import { GlyphComponent } from "../core/login-machine";
import { Types } from "../core/session";
import {
  BasisLabelComponent,
  ClockComponent,
  LoadStateComponent,
  MethodLabelComponent,
  ProblemPanelComponent,
  SITE_ZONE,
} from "../shared/display";
import { decide } from "../shared/dialog";
import { PageRefreshDirective } from "../shared/page-refresh";
import { words } from "./assets";
import { ALL_EQUIPMENT_FIXTURE } from "./equipment-domains";
import { datasetName, DemoModeComponent, FeedFeedbackComponent, FeedService, ResetActionComponent } from "./feed";
import { PlaybackMonitorComponent } from "./playback-monitor";
import { PlaybackResultsComponent } from "./playback-results";
import { PlaybackTimelineComponent } from "./playback-timeline";
import { QuickAssessmentComponent } from "./quick-assessment";
import { ReportDownloadComponent } from "./reports";
import { live, WorkPage } from "./work";

type View = Types["PlaybackView"];
type Action = "start" | Types["PlaybackCommand"]["action"];
const commandStates: Record<Action, readonly View["state"][]> = {
  start: ["ready"],
  resume: ["paused"],
  pause: ["running"],
  stop: ["running", "paused"],
  replay: ["stopped", "done"],
};

@Component({
  selector: "app-playback-page",
  providers: live,
  imports: [
    DatePipe,
    FormsModule,
    GlyphComponent,
    NgTemplateOutlet,
    ReactiveFormsModule,
    RouterLink,
    PageRefreshDirective,
    BasisLabelComponent,
    ClockComponent,
    LoadStateComponent,
    MethodLabelComponent,
    ProblemPanelComponent,
    DemoModeComponent,
    PlaybackMonitorComponent,
    PlaybackResultsComponent,
    PlaybackTimelineComponent,
    QuickAssessmentComponent,
    ResetActionComponent,
    FeedFeedbackComponent,
    ReportDownloadComponent,
  ],
  templateUrl: "./playback.html",
  styleUrl: "./playback.css",
})
export class PlaybackPageComponent extends WorkPage<View> {
  private readonly api = inject(ApiClient);
  private readonly errors = inject(ProblemHandler);
  readonly feed = inject(FeedService);
  readonly datasetName = datasetName;
  readonly combinedFixture = ALL_EQUIPMENT_FIXTURE;
  private readonly results = viewChild(PlaybackResultsComponent);
  readonly visualization = viewChild(PlaybackMonitorComponent);
  readonly selectedPart = computed(() => {
    const results = this.results();
    return results?.currentId() ?? "";
  });
  readonly showEvidence = computed(() => {
    const run = this.data();
    return !!run && run.state !== "ready" && !!(run.first_warning || run.alert_id || run.forecast_method || run.detectors?.length);
  });
  readonly words = words;
  private readonly unavailable = computed(() => this.data()?.state === "unavailable");
  readonly settingsOpen = linkedSignal(this.unavailable);
  private readonly journey = viewChild<ElementRef<HTMLElement>>("journey");
  readonly actorFilter = signal("All");
  readonly search = signal("");
  readonly siteZone = SITE_ZONE;
  readonly actionPageSize = signal(5);
  private readonly logRun = computed(() => this.data()?.run_id);
  readonly actions = computed(() => {
    const run = this.data();
    if (!run) return [];
    const query = this.search().trim().toLowerCase();
    return run.steps.map(step => ({
      ...step,
      actorName: step.actor === run.planner_id ? "Planner" : "Technician",
      label: words(step.action),
    })).filter(step =>
      (this.actorFilter() === "All" || this.actorFilter() === step.actorName) &&
      (!query || [step.seq, step.label, step.phase, step.actorName].join(" ").toLowerCase().includes(query))
    );
  });
  // Keep the reader's place when the same run receives new steps.
  private readonly requestedPage = linkedSignal<number>(() => {
    this.logRun();
    this.actorFilter();
    this.search();
    this.actionPageSize();
    return 1;
  });
  readonly actionPages = computed(() => Math.max(1, Math.ceil(this.actions().length / this.actionPageSize())));
  readonly actionPage = computed(() => Math.min(this.requestedPage(), this.actionPages()));
  readonly actionStart = computed(() => (this.actionPage() - 1) * this.actionPageSize());
  readonly visibleActions = computed(() => this.actions().slice(this.actionStart(), this.actionStart() + this.actionPageSize()));
  readonly pageNumbers = computed(() => {
    const total = this.actionPages();
    if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
    const middle = Math.max(3, Math.min(this.actionPage(), total - 2));
    return [1, ...(middle > 3 ? [null] : []), middle - 1, middle, middle + 1,
      ...(middle < total - 2 ? [null] : []), total];
  });

  goToActionPage(page: number, log: HTMLElement) {
    this.requestedPage.set(Math.min(Math.max(1, page), this.actionPages()));
    if (log.getBoundingClientRect().top < 72) log.scrollIntoView?.({ block: "start" });
  }
  readonly comparisonScale = computed(() => {
    const run = this.data();
    return Math.max(1, run?.actual_minutes ?? 0, run?.assumed_minutes ?? 0);
  });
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

  showResults() {
    const panel = this.journey()?.nativeElement;
    panel?.focus({ preventScroll: true });
    panel?.scrollIntoView({ block: "start" });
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
    const secret = this.password.value;
    const presentation = this.mode.value;
    const reason = this.reason.value.trim();
    this.password.reset();
    this.consent.reset();
    this.busy.set(true);
    this.failure.set(null);
    try {
      // A mode change or a processed interval can advance the same run while
      // the user is entering consent. Replay retains its confirmed version.
      const target = replay
        ? current
        : await this.api.get("/api/v1/pm/runs/{id}/playback", { id: current.run_id });
      if (this.owner.destroyed || this.data()?.run_id !== current.run_id || !this.feed.control())
        return;
      if (!commandStates[action].includes(target.state) || (signIn && (
        target.planner_id !== current.planner_id ||
        target.technician_id !== current.technician_id ||
        target.script_digest !== current.script_digest
      ))) {
        await this.refresh();
        return;
      }
      const base = { run_id: current.run_id, expected_version: target.version };
      const request = JSON.stringify([action, base, presentation, reason]);
      if (request !== this.retry?.request)
        this.retry = { request, key: crypto.randomUUID() };
      const params = { id: current.run_id, version: target.version, key: this.retry.key };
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
            mode: presentation,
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
            ...(replay ? { reason } : {}),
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
