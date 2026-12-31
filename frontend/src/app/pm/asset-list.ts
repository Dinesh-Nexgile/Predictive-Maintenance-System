import { PageRefreshDirective } from '../shared/page-refresh';
import { afterNextRender, Component, computed, effect, inject, Injector, signal, untracked } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ReactiveFormsModule } from '@angular/forms';
import { MatSelectModule } from '@angular/material/select';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { GlyphComponent } from '../core/login-machine';
import { Types } from '../core/session';
import {
  EmptyStateComponent,
  FieldErrorComponent,
  LoadStateComponent,
} from '../shared/display';
import {
  assetTopics,
  compact,
  PmAssetService,
  ScopedQuery,
} from './assets';
import { FeedService, SimulationStatusComponent } from './feed';
import { CatalogueReadingsComponent } from './catalogue-readings';
import { equipmentIcons, EquipmentTableComponent } from './equipment-table';
import { ALL_EQUIPMENT_FIXTURE, equipmentDomain, equipmentDomains, fixtureDomain } from './equipment-domains';
import { ReportActionComponent } from './reports';
import { PmUpdateService } from './updates';
import { Metric } from '../shared/metrics';

@Component({
  selector: 'app-asset-list',
  imports: [
    PageRefreshDirective,
    ReactiveFormsModule,
    MatSelectModule,
    RouterLink,
    LoadStateComponent,
    GlyphComponent,
    EquipmentTableComponent,
    CatalogueReadingsComponent,
    FieldErrorComponent,
    EmptyStateComponent,
    SimulationStatusComponent,
    ReportActionComponent,
  ],
  providers: [PmUpdateService, FeedService],
  templateUrl: './asset-list.html',
  styleUrl: './asset-list.css',
})
export class AssetListPageComponent {
  readonly selections = [
    { label: 'Group', all: 'All groups', key: 'group', options: 'groups' },
    { label: 'Site', all: 'All sites', key: 'site', options: 'sites' },
    { label: 'Equipment type', all: 'All types', key: 'equipment_type', options: 'equipment_types' },
  ] as const;
  readonly icons = equipmentIcons;
  readonly extra = [
    { label: 'Domain', key: 'domain' },
    { label: 'Parent', key: 'parent' },
    { label: 'Component', key: 'component' },
    { label: 'Profile', key: 'profile' },
    { label: 'Revision', key: 'revision' },
    { label: 'Method', key: 'method' },
  ] as const;
  readonly assets = inject(PmAssetService);
  readonly feed = inject(FeedService);
  readonly domain = signal<ReturnType<typeof equipmentDomain>>(undefined);
  readonly activeDomain = computed(() => {
    const feed = this.feed.view();
    return fixtureDomain(feed?.loaded_dataset ?? feed?.quick_assessment?.domain ?? feed?.fixture);
  });
  readonly domains = computed(() => this.feed.view() || this.feed.problem()
    ? equipmentDomains.filter(domain => domain.code !== this.activeDomain()) : []);
  // A bookmark or a link from Categories can still point to the active domain.
  readonly category = computed(() => this.domain()?.code === this.activeDomain() ? undefined : this.domain());
  readonly result = new ScopedQuery<Types['AssetPage']>();
  readonly pageCount = computed(() => Math.max(
    this.assets.previous.length + 1,
    Math.ceil((this.result.data()?.total ?? 0) / this.assets.pageSize),
  ));
  readonly catalogue = new ScopedQuery<Types['EquipmentCatalogue']>();
  readonly liveCategory = computed(() =>
    this.feed.view()?.fixture === ALL_EQUIPMENT_FIXTURE ? this.category()?.code : undefined,
  );
  readonly currentDomain = computed(() =>
    !this.domain() && this.feed.view()?.fixture === ALL_EQUIPMENT_FIXTURE ? this.activeDomain() : undefined,
  );
  private requestedCurrent?: string;
  readonly showCatalogue = computed(() =>
    !!this.category() && !this.liveCategory(),
  );
  readonly otherDatasets = computed(() =>
    this.catalogue.data()?.fixtures.filter((dataset) => dataset.fixture !== this.feed.view()?.fixture) ?? [],
  );
  readonly catalogueOnly = computed(() => {
    return this.showCatalogue() && !!this.feed.view() && this.result.data()?.total === 0;
  });
  readonly conditions = computed<Metric[]>(() => {
    const counts = { healthy: 0, watch: 0, critical: 0, unassessed: 0 };
    for (const { condition } of this.result.data()?.items ?? []) {
      switch (condition) {
        case 'healthy':
        case 'watch':
        case 'critical':
          counts[condition]++;
          break;
        default:
          counts.unassessed++;
      }
    }
    return [
      { label: 'Healthy', value: counts.healthy, tone: 'good' },
      { label: 'Watch', value: counts.watch, tone: 'watch' },
      { label: 'Critical', value: counts.critical, tone: 'critical' },
      { label: 'Unassessed', value: counts.unassessed, tone: 'neutral' },
    ];
  });
  readonly updates = inject(PmUpdateService);
  private readonly injector = inject(Injector);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  expanded = this.extra.some((f) => !!this.assets.filters.controls[f.key].value);
  get extraFilterCount() {
    return this.extra.filter(({ key }) => this.assets.filters.controls[key].value.trim()
      && (key !== 'domain' || this.assets.filters.controls.domain.value !== this.domain()?.code)).length;
  }
  constructor() {
    // A different tab can load another domain without changing the current URL.
    effect(() => {
      const current = this.currentDomain();
      if (this.requestedCurrent === current) return;
      untracked(() => {
        this.assets.previous = [];
        delete this.assets.query['cursor'];
        this.result.clear();
        void this.refresh(true);
      });
    });
    effect(() => {
      const sampleDomain = this.showCatalogue() ? this.category()?.code : undefined;
      untracked(() => {
        this.catalogue.clear();
        if (sampleDomain) void this.loadCatalogue(sampleDomain);
      });
    });
    this.updates.subscribe({
      topics: assetTopics,
      refetch: () => this.refresh(true),
      clear: () => {
        this.result.clear();
        this.catalogue.clear();
      },
    });
    this.route.queryParamMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      const domain = equipmentDomain(params.get('domain'));
      this.domain.set(domain);
      if (domain && this.assets.query['domain'] !== domain.code) {
        this.assets.reset();
        this.assets.filters.controls.domain.setValue(domain.code);
        this.assets.query = { domain: domain.code };
        this.expanded = false;
        this.result.clear();
      } else if (!domain && this.assets.linkedDomain && this.assets.query['domain'] === this.assets.linkedDomain) {
        this.assets.reset();
        this.expanded = false;
        this.result.clear();
      }
      this.assets.linkedDomain = domain?.code;
      void this.refresh();
    });
  }
  remember() {
    this.assets.position = window.scrollY;
  }
  private loadCatalogue(domain: (typeof equipmentDomains)[number]['code']) {
    return this.catalogue.read((signal) => this.assets.catalogue(domain, signal));
  }
  async refresh(background = false) {
    this.requestedCurrent = this.currentDomain();
    const ok = await this.result.read((signal) =>
      this.assets.page(signal, background, this.requestedCurrent));
    if (ok && this.assets.position) {
      const top = this.assets.position;
      this.assets.position = 0;
      afterNextRender(() => window.scrollTo({ top }), { injector: this.injector });
    }
    return ok;
  }
  search() {
    const filters = this.assets.filters;
    if (filters.invalid) {
      this.expanded = true;
      filters.markAllAsTouched();
      return;
    }
    this.assets.query = compact(filters.getRawValue());
    this.assets.previous = [];
    this.result.clear();
    const linkedDomain = this.route.snapshot.queryParamMap.get('domain');
    if (linkedDomain && linkedDomain !== this.assets.query['domain']) {
      void this.router.navigate([], {
        relativeTo: this.route,
        queryParams: { domain: null },
        queryParamsHandling: 'merge',
        replaceUrl: true,
      });
      return;
    }
    void this.refresh();
  }
  reset() {
    this.assets.reset();
    this.expanded = false;
    this.search();
  }
  next(cursor: string | null) {
    if (!cursor) return;
    this.assets.previous.push(this.assets.query['cursor'] ?? '');
    this.assets.query = { ...this.assets.query, cursor };
    this.result.clear();
    void this.refresh();
  }
  back() {
    const cursor = this.assets.previous.pop();
    this.assets.query = compact({ ...this.assets.query, cursor: cursor ?? '' });
    this.result.clear();
    void this.refresh();
  }
}
