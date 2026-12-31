import { PageRefreshDirective } from '../shared/page-refresh';
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiClient } from '../core/api';
import { GlyphComponent } from '../core/login-machine';
import { SessionStore } from '../core/session';
import { LoadStateComponent } from '../shared/display';
import { PmAssetService, ScopedQuery } from './assets';
import { ALL_EQUIPMENT_FIXTURE, equipmentDomains, fixtureDomain } from './equipment-domains';
import { datasetName, FeedService } from './feed';
import { PmUpdateService } from './updates';

@Component({
  selector: 'app-planner-dashboard',
  imports: [PageRefreshDirective, GlyphComponent, LoadStateComponent, RouterLink],
  providers: [FeedService, PmUpdateService],
  templateUrl: './dashboard.html',
  styleUrl: './dashboard.css',
})
export class PlannerDashboardComponent {
  private readonly api = inject(ApiClient);
  private readonly assets = inject(PmAssetService);
  private readonly updates = inject(PmUpdateService);
  readonly session = inject(SessionStore);
  readonly feed = inject(FeedService);
  readonly domains = equipmentDomains;
  readonly counts = new ScopedQuery<Record<string, number>>();
  readonly previewCounts = new ScopedQuery<Record<string, number>>();
  readonly dataset = computed(() => datasetName(this.feed.view()?.fixture));
  readonly loadedDomain = computed(() => fixtureDomain(this.feed.view()?.fixture));
  readonly assetCount = computed(() => {
    const counts = this.counts.data();
    return counts ? Object.values(counts).reduce((total, count) => total + count, 0) : null;
  });

  constructor() {
    this.updates.subscribe({
      topics: ['asset', 'component'],
      refetch: () => this.loadCounts(true),
      clear: () => {
        this.counts.clear();
        this.previewCounts.clear();
      },
    });
    void this.refresh();
  }

  async refresh() {
    await Promise.all([
      this.loadCounts(false),
      this.feed.refresh().then(() => {
        if (this.feed.view()?.fixture === ALL_EQUIPMENT_FIXTURE) return;
        return this.previewCounts.read(async (signal) => Object.fromEntries(
          await Promise.all(this.domains.map(async ({ code }) => {
            const catalogue = await this.assets.catalogue(code, signal);
            const total = catalogue.fixtures.reduce((count, fixture) => count + fixture.items.length, 0);
            return [code, total] as const;
          })),
        ));
      }),
    ]);
  }

  private loadCounts(background: boolean) {
    return this.counts.read(async (signal) => {
      const counts = await Promise.all(this.domains.map(async ({ code }) => {
        const page = await this.api.get('/api/v1/pm/assets', {
          query: { domain: code, limit: '1' },
          signal,
          background,
        });
        return [code, page.total] as const;
      }));
      return Object.fromEntries(counts);
    });
  }
}
