import { Component, computed, effect, input, signal } from "@angular/core";
import { Types } from "../core/session";

type Run = Types["PlaybackView"];
type Phase = Run["phase"];

const phases = {
  Healthy: {
    milestone: 0,
    title: "Ready to start",
    detail: "Enter the technician password, confirm the run, and select Start playback.",
  },
  Monitoring: {
    milestone: 1,
    title: "Monitoring equipment",
    detail: "The app is checking sensor readings for unusual changes.",
  },
  Warning: {
    milestone: 2,
    title: "Warning detected",
    detail: "Playback is reviewing the warning and the remaining-life estimate.",
  },
  Proposed: {
    milestone: 3,
    title: "Planning maintenance",
    detail: "The app is comparing service windows and checking parts, crew and equipment availability.",
  },
  Booked: {
    milestone: 4,
    title: "Service window booked",
    detail: "Playback will start the assigned job at the scheduled time.",
  },
  Working: {
    milestone: 5,
    title: "Maintenance in progress",
    detail: "Playback is recording the technician’s simulated work and checks.",
  },
  Evidence: {
    milestone: 6,
    title: "Verifying the repair",
    detail: "The app is checking the technician’s test and the readings collected after service.",
  },
  Review: {
    milestone: 6,
    title: "Follow-up needed",
    detail: "The post-service evidence needs another review.",
  },
  Summary: {
    milestone: 7,
    title: "Preparing the report",
    detail: "The app is saving the verified outcome and equipment availability.",
  },
} as const satisfies Record<
  Phase,
  { milestone: number; title: string; detail: string }
>;

function estimatedProgress(run: Run, milestone: number, elapsed: number) {
  if (run.state === "done") return 100;
  if (run.state === "ready" || run.state === "unavailable") return 0;
  const last = phases.Summary.milestone;
  const lower = Math.min(99, Math.floor((milestone / last) * 100));
  const upper = Math.min(99, Math.floor(((milestone + 1) / last) * 100) - 1);
  const timed = run.target_seconds && run.target_seconds > 0
    ? Math.floor((elapsed / (run.target_seconds * 1000)) * 100)
    : lower;
  return Math.min(upper, Math.max(lower, timed));
}

@Component({
  selector: "app-playback-timeline",
  templateUrl: "./playback-timeline.html",
  styleUrl: "./playback-timeline.css",
})
export class PlaybackTimelineComponent {
  readonly run = input.required<Run>();
  private readonly displayedProgress = signal(0);
  readonly playbackPercent = this.displayedProgress.asReadonly();

  private readonly milestone = computed(() => {
    const run = this.run();
    return run.steps.reduce<number>((furthest, { phase }) => {
      return Object.hasOwn(phases, phase)
        ? Math.max(furthest, phases[phase as Phase].milestone)
        : furthest;
    }, phases[run.phase].milestone);
  });

  readonly status = computed(() => {
    const run = this.run();
    if (run.state === "paused") {
      const rejected = run.message.includes("Invalid username or password");
      return {
        title: "Playback paused",
        detail: rejected ? "Check the technician password and select Resume playback." : run.message,
      };
    }
    if (run.state === "stopped") {
      return { title: "Playback stopped", detail: run.message };
    }
    if (run.state === "done") {
      return {
        title: "Equipment returned to service",
        detail: "The repair passed verification. The outcome and PDF report are ready to review.",
      };
    }
    if (run.state === "running" && run.phase === "Healthy") {
      return { title: "Starting playback", detail: "The app is checking the technician sign-in before starting the sensor feed." };
    }
    if (run.phase === "Evidence" && run.outcome === "resolved") {
      return {
        title: "Post-service checks passed",
        detail: "The verified alert is closed. Playback is preparing the report.",
      };
    }
    return phases[run.phase];
  });

  constructor() {
    let runId: string | undefined;
    effect((onCleanup) => {
      const run = this.run();
      const milestone = this.milestone();
      const reported = estimatedProgress(run, milestone, run.elapsed_ms);
      if (runId !== run.run_id || run.state === "ready") {
        runId = run.run_id;
        this.displayedProgress.set(reported);
      }
      if (run.state !== "running") {
        this.displayedProgress.update((current) => Math.max(current, reported));
        return;
      }

      const receivedAt = performance.now();
      const reducedMotion = globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      const timer = setInterval(() => {
        // Estimate progress within the last verified milestone using active time.
        const elapsed = run.elapsed_ms + performance.now() - receivedAt;
        const next = estimatedProgress(run, milestone, elapsed);
        this.displayedProgress.update((current) =>
          Math.max(current, reducedMotion ? next : Math.min(next, current + 1)),
        );
      }, 75);
      onCleanup(() => clearInterval(timer));
    });
  }
}
