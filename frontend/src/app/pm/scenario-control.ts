import { Component, computed, inject, input, signal } from "@angular/core";
import { FormsModule } from "@angular/forms";
import { ApiClient, Problem, ProblemHandler } from "../core/api";
import { Types } from "../core/session";
import { decide } from "../shared/dialog";
import { ProblemPanelComponent } from "../shared/display";
import { FeedService } from "./feed";
import { WorkPage, WorkStatusComponent } from "./work";

const presets = {
  drift: {
    label: "Primary signal drift",
    code: "S05",
    variant: "directional",
    days: 30,
  },
  gap: {
    label: "Missing primary readings",
    code: "S06",
    variant: "default",
    days: 7,
  },
} as const;

@Component({
  selector: "app-scenario-control",
  imports: [FormsModule, WorkStatusComponent, ProblemPanelComponent],
  template: `
    <app-work-status [page]="this" />
    <app-problem [problem]="commandProblem()" />
    @if (data()) {
      <p>
        Configure a scenario while the equipment simulator is paused. Starting
        the scenario also starts the simulator.
      </p>
      <div class="actions">
        <label
          >Scenario
          <select [(ngModel)]="preset" [disabled]="busy()">
            <option value="drift">Primary signal drift (30 days)</option>
            <option value="gap">Missing primary readings (7 days)</option>
          </select>
        </label>
        <button
          type="button"
          [disabled]="!canConfigure()"
          (click)="configure()"
        >
          Configure scenario
        </button>
      </div>
      @if (feed.view()?.state === "running") {
        <p>Pause the equipment simulation to configure another scenario.</p>
      }
      @for (item of scenarios(); track item.id) {
        <div class="line">
          <span>Scenario · {{ item.state }}</span>
          <div class="actions">
            @if (item.state === "ready" || item.state === "paused") {
              <button
                type="button"
                class="primary"
                [disabled]="!canChange()"
                (click)="
                  command(item, item.state === 'ready' ? 'start' : 'resume')
                "
              >
                {{
                  item.state === "ready" ? "Start scenario" : "Resume scenario"
                }}
              </button>
            }
            @if (
              item.state === "running" ||
              item.state === "paused" ||
              item.state === "ready"
            ) {
              <button
                type="button"
                [disabled]="!canChange()"
                (click)="command(item, 'stop')"
              >
                Stop scenario
              </button>
            }
          </div>
        </div>
      }
    }
  `,
})
export class ScenarioControlComponent extends WorkPage<Types["RunView"]> {
  readonly part = input.required<Types["ComponentView"]>();
  readonly feed = inject(FeedService);
  private readonly api = inject(ApiClient);
  private readonly errors = inject(ProblemHandler);
  readonly busy = signal(false);
  readonly commandProblem = signal<Problem | null>(null);
  readonly scenarios = computed(
    () =>
      this.data()?.scenarios.filter(
        (item) => item.component_id === this.part().id,
      ) ?? [],
  );
  readonly canChange = computed(
    () =>
      this.ready() &&
      !this.busy() &&
      this.feed.control() &&
      !this.feed.blocked() &&
      this.feed.view()?.version === this.data()?.version,
  );
  readonly canConfigure = computed(
    () => this.canChange() && this.feed.view()?.state === "paused",
  );
  preset: keyof typeof presets = "drift";
  private retry?: { request: string; key: string };

  constructor() {
    super();
    this.watch(["feed"], async (options) => {
      const feed = await this.api.get("/api/v1/pm/feed", options);
      if (!options.signal.aborted) this.feed.accept(feed);
      return this.api.get("/api/v1/pm/runs/{id}", {
        ...options,
        id: feed.run_id,
      });
    });
    void this.refresh();
  }

  async configure() {
    const run = this.data();
    const part = this.part();
    const revision = part.revision;
    if (!this.canConfigure() || !run || revision === null) return;
    const preset = presets[this.preset];
    await this.apply(async () => {
      const profiles = await this.api.get("/api/v1/pm/profiles", {
        query: {
          component_id: part.id,
          cursor: String(revision - 1),
          limit: "1",
        },
      });
      if (this.owner.destroyed || !this.feed.control()) return;
      const profile = profiles.items.find(
        (item) => item.revision === revision && item.code === part.profile,
      );
      const driver = profile?.signals.find(
        (channel) => channel.slot === "primary",
      );
      if (
        !profile ||
        !driver ||
        !part.signals.some((channel) => channel.code === driver.code)
      ) {
        this.notice.set(
          "This component has no matching primary signal in its profile.",
        );
        return;
      }
      const body = {
        run_id: run.id,
        expected_version: run.version,
        component_id: part.id,
        profile_id: profile.profile_id,
        code: preset.code,
        variant: preset.variant,
        channels: [driver.code],
        days: preset.days,
        severity: 1,
        start_at: new Date(Date.parse(run.clock) + 3_600_000).toISOString(),
      };
      await this.api.post("/api/v1/pm/runs/{id}/scenarios", body, {
        id: run.id,
        version: run.version,
        key: this.key(body),
      });
      this.notice.set(
        `${preset.label} configured for ${driver.name}. Start the scenario to publish simulated readings.`,
      );
    });
  }

  async command(
    item: Types["ScenarioView"],
    action: Types["ScenarioAction"]["action"],
  ) {
    const run = this.data();
    if (!this.canChange() || !run) return;
    if (
      action === "stop" &&
      !(await decide(this.dialog, {
        action: "Stop scenario",
        summary:
          "End this scenario? The simulator keeps the last condition already recorded for this equipment.",
      }))
    )
      return;
    if (this.owner.destroyed || !this.canChange()) return;
    await this.apply(async () => {
      const body = { run_id: run.id, expected_version: run.version, action };
      await this.api.post("/api/v1/pm/scenarios/{id}/commands", body, {
        id: item.id,
        version: item.version,
        key: this.key([item.id, item.version, body]),
      });
      this.notice.set(
        "Scenario command accepted. Check the scenario state and updated readings.",
      );
    });
  }

  private key(payload: unknown) {
    const request = JSON.stringify(payload);
    if (this.retry?.request !== request)
      this.retry = { request, key: crypto.randomUUID() };
    return this.retry.key;
  }

  private async apply(operation: () => Promise<void>) {
    this.busy.set(true);
    this.notice.set("");
    this.commandProblem.set(null);
    try {
      await operation();
      this.retry = undefined;
    } catch (error) {
      this.commandProblem.set(this.errors.parse(error));
    } finally {
      if (!this.owner.destroyed) await this.refresh();
      this.busy.set(false);
    }
  }
}
