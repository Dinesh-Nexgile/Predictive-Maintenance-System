import { DecimalPipe } from '@angular/common';
import { Component, computed, DestroyRef, inject, linkedSignal, signal, viewChild } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { ApiClient, Problem, ProblemHandler } from '../core/api';
import { GlyphComponent } from '../core/login-machine';
import { SessionStore, Types } from '../core/session';
import { ClockComponent, LoadStateComponent, ProblemPanelComponent, SiteDatePipe } from '../shared/display';
import { PmAlertService } from './alerts';
import { ScopedQuery, words } from './assets';
import { equipmentDomains, fixtureDomain, playbackDatasets } from './equipment-domains';
import { DemoModeComponent, FeedFeedbackComponent, FeedService, ResetActionComponent } from './feed';
import { Outcome } from './job-service';
import { BeforeAfterChartComponent } from './jobs';
import { PlaybackMonitorComponent } from './playback-monitor';
import { PlaybackResultsComponent } from './playback-results';
import { PmUpdateService } from './updates';
import { live } from './work';

const signalNames: Readonly<Record<string, string>> = {
  D: 'Deviation index', H: 'Heat index', I: 'Current', Q: 'Inspection error', W: 'Wear index',
};

@Component({
  selector: 'app-unified-playback',
  imports: [RouterLink, DecimalPipe, ClockComponent, SiteDatePipe, DemoModeComponent, FeedFeedbackComponent,
    ResetActionComponent, PlaybackMonitorComponent, PlaybackResultsComponent, BeforeAfterChartComponent,
    LoadStateComponent, ProblemPanelComponent, GlyphComponent],
  providers: live,
  templateUrl: './unified-playback.html',
  styleUrls: ['./quick-assessment.css', './unified-playback.css'],
})
export class UnifiedPlaybackPageComponent {
  readonly feed = inject(FeedService);
  private readonly api = inject(ApiClient);
  private readonly alertService = inject(PmAlertService);
  private readonly errors = inject(ProblemHandler);
  private readonly session = inject(SessionStore);
  private readonly owner = inject(DestroyRef);
  readonly alertCompletion = new ScopedQuery<Types['AlertCompletionView']>();
  readonly confirming = signal<string | null>(null);
  readonly closureProblem = signal<Problem | null>(null);
  readonly closureNotice = signal('');
  readonly refreshing = signal(false);
  readonly fragment = toSignal(inject(ActivatedRoute).fragment);
  readonly settingsOpen = linkedSignal(() => this.fragment() === 'simulation-settings');
  readonly resetOpen = linkedSignal(() => this.fragment() === 'simulation-settings');
  readonly visualization = viewChild(PlaybackMonitorComponent);
  readonly domains = equipmentDomains;
  readonly dataset = signal('');
  readonly result = computed(() => this.feed.view()?.quick_assessment);
  readonly loaded = computed(() => this.feed.view()?.pending === 'refresh-playback'
    ? undefined : this.feed.view()?.loaded_dataset ?? this.result()?.domain);
  readonly loadedName = computed(() => this.domains.find(({ code }) => code === this.loaded())?.name);
  readonly visibleResult = computed(() => this.result()?.domain === this.loaded() ? this.result() : undefined);
  readonly choices = computed(() => playbackDatasets(
    this.feed.view()?.fixture, this.feed.reset() ? this.feed.view()?.fixtures ?? [] : [],
  ));
  readonly selected = computed(() => this.choices().some(item => item.code === this.dataset())
    ? this.dataset() : this.loaded() || fixtureDomain(this.feed.view()?.fixture) || '');
  readonly switchTarget = computed(() => this.choices().find(item => item.code === this.selected())?.target);
  readonly repair = computed(() => this.result()?.repair);
  readonly datasetRepairs = computed(() => this.visibleResult()?.dataset_repairs ?? []);
  readonly busyRepair = computed(() =>
    [this.repair(), ...this.datasetRepairs()].some((work) =>
      work && ['advancing', 'servicing', 'verifying'].includes(work.phase)),
  );
  readonly repairReady = computed(() => this.feed.control() && this.feed.intervalReady() && !this.busyRepair());
  readonly canStart = computed(() => {
    const repair = this.repair();
    return this.feed.intervalReady() && !this.busyRepair() &&
      (!repair?.job_id || repair.alert_closed || ['verified', 'follow_up', 'awaiting_evidence'].includes(repair.phase));
  });
  readonly canLoad = computed(() => this.canStart() && this.result()?.status !== 'paused');
  readonly elapsed = computed(() => {
    const result = this.result();
    if (!result) return null;
    return Math.max(0, ((result.finished_at ? Date.parse(result.finished_at) : this.feed.now()) - Date.parse(result.started_at)) / 1000);
  });
  readonly evidence = computed(() => this.repair()?.evidence as Outcome['basis'] | undefined);
  readonly words = words;
  readonly assessmentStatus = computed(() => {
    const result = this.result();
    if (!result) return 'Choose an equipment dataset';
    switch (result.status) {
      case 'running': return result.life_hours != null ? 'Confirming the recommended action'
        : result.alert_id ? 'Estimating remaining life' : 'Checking for changes';
      case 'paused': return 'Simulation paused';
      case 'complete': return 'Model assessment complete';
      case 'limit_reached': return 'Sensor reached its operating limit';
      case 'insufficient_evidence': return 'Demo window ended';
    }
  });
  readonly repairStatuses = {
    planning: 'Waiting for planner to approve an action',
    assignment: 'Waiting for planner to assign a technician',
    booking_wait: 'Waiting for the booked repair window',
    advancing: 'Advancing to the booked repair window',
    acceptance: 'Waiting for technician to accept',
    servicing: 'Repair in progress',
    completion: 'Waiting for technician to submit repair',
    review: 'Work completed · ready for verification',
    verifying: 'Checking post-repair readings',
    verified: 'Repair verified · ready to close',
    follow_up: 'Follow-up required',
    awaiting_evidence: 'Awaiting verification',
  } as const;

  constructor() {
    inject(PmUpdateService).subscribe({
      topics: ['alert', 'job', 'outcome'],
      refetch: () => this.loadAlertCompletion(true),
      clear: () => {
        this.dataset.set('');
        this.alertCompletion.clear();
      },
    });
    this.owner.onDestroy(() => this.alertCompletion.clear());
    void this.feed.refresh();
    void this.loadAlertCompletion();
  }

  private loadAlertCompletion(background = false) {
    return this.alertCompletion.read((signal) => this.api.get('/api/v1/pm/feed/alert-completion', { signal, background }));
  }

  async refresh() {
    if (this.refreshing() || this.feed.loading() || this.feed.pending()) return;
    this.refreshing.set(true);
    try {
      await Promise.all([this.feed.refresh(), this.loadAlertCompletion()]);
      if (!this.feed.control() || this.feed.blocked()) return;
      await this.feed.command('refresh-playback');
      if (this.feed.commandError()?.code === 'VERSION_CONFLICT')
        await this.feed.command('refresh-playback');
      if (!this.feed.commandError()) this.dataset.set('');
    } finally {
      this.refreshing.set(false);
    }
  }

  method(method: string | null | undefined) {
    return method === 'model' ? 'Trained model' : method === 'observed' ? 'Observed sensor limit' : 'Sensor analysis';
  }

  signalName(signal: string) {
    return signalNames[signal] ?? signal;
  }

  domainName(domain: string) {
    return this.choices().find(({ code }) => code === domain)?.name ??
      this.domains.find(({ code }) => code === domain)?.name ?? domain;
  }

  repairStatus(work: Types['RepairView']) {
    if (work.alert_closed) return work.phase === 'verified' ? 'Repair verified · alert closed' : 'Alert closed';
    return this.repairStatuses[work.phase];
  }

  canVerify(work: Types['RepairView']) {
    return !!work.job_id && !work.alert_closed && (work.phase === 'review' || work.phase === 'awaiting_evidence');
  }

  verify(work: Types['RepairView']) {
    if (work.job_id && this.canVerify(work) && this.repairReady())
      void this.feed.command('repair', { action: 'verify', job_id: work.job_id });
  }

  completionStatus(work: Types['CompletedRepair']) {
    if (work.status === 'ready_to_close') return 'Verified · ready to close';
    if (work.status === 'follow_up') return 'Follow-up required';
    const verifying = [this.repair(), ...this.datasetRepairs()].some((item) =>
      item?.job_id === work.job_id && item.phase === 'verifying');
    return verifying ? 'Verification running' : 'Awaiting verification';
  }

  canConfirm(work: Types['CompletedRepair']) {
    return work.status === 'ready_to_close' &&
      this.session.can('pm.alert.manage') && this.session.current()?.scopes['pm.alert.manage']?.includes(work.group_id);
  }

  async confirmClosure(work: Types['CompletedRepair']) {
    if (this.confirming() || !this.canConfirm(work)) return;
    this.confirming.set(work.alert_id);
    this.closureProblem.set(null);
    this.closureNotice.set('');
    try {
      await this.alertService.confirmRepair(work.alert_id, {
        job_id: work.job_id,
        completion_id: work.completion_id,
      }, work.alert_version);
      this.closureNotice.set('Alert closed for ' + work.tag + ' · ' + work.component + '.');
    } catch (error) {
      this.closureProblem.set(this.errors.parse(error));
    } finally {
      if (!this.owner.destroyed) await Promise.all([this.loadAlertCompletion(), this.feed.refresh()]);
      this.confirming.set(null);
    }
  }
}
