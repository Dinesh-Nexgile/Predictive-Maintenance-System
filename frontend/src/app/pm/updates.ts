import { DestroyRef, effect, inject, Injectable, signal } from '@angular/core';
import { ApiClient } from '../core/api';
import { SessionStore, Types } from '../core/session';
import { FeedService } from './feed';

type Delta = Types['Updates']['items'][number];
export interface Subscription {
  topics: readonly string[];
  visible?: (item: Delta) => boolean;
  editing?: () => string | null;
  refetch: (items: Delta[], reload: boolean) => Promise<boolean>;
  clear: () => void;
}

// One instance per operational route. Registration is explicit, so authentication,
// administration, and metadata routes never start a background client.
@Injectable()
export class PmUpdateService {
  private readonly session = inject(SessionStore);
  private readonly api = inject(ApiClient);
  private readonly feed = inject(FeedService);
  private readonly epoch = this.session.epoch();
  private readonly targets = new Set<Subscription>();
  private readonly owner = inject(DestroyRef);
  private cursor?: string;
  private run?: string;
  private request?: AbortController;
  private timer?: ReturnType<typeof setInterval>;
  readonly changed = signal(new Set<string>());
  readonly edited = signal(new Set<string>());
  private highlight?: ReturnType<typeof setTimeout>;
  private valid() {
    return !this.owner.destroyed && this.epoch === this.session.epoch() && this.session.can('pm.asset.read');
  }
  constructor() {
    effect(() => {
      if (!this.valid()) this.stop();
    });
    this.owner.onDestroy(() => this.stop());
  }
  private stop() {
    clearInterval(this.timer);
    clearTimeout(this.highlight);
    this.request?.abort();
    this.cursor = undefined;
    this.run = undefined;
    this.targets.forEach((t) => t.clear());
    this.targets.clear();
    document.removeEventListener('visibilitychange', this.visibility);
  }
  private readonly visibility = () => {
    clearInterval(this.timer);
    if (document.hidden) {
      this.request?.abort();
      return;
    }
    void this.poll();
    this.timer = setInterval(() => void this.poll(), 3000);
  };
  subscribe(target: Subscription) {
    if (!this.valid()) return;
    this.targets.add(target);
    if (this.targets.size === 1) {
      document.addEventListener('visibilitychange', this.visibility);
      this.visibility();
    }
    return () => {
      this.targets.delete(target);
      if (!this.targets.size) this.stop();
    };
  }
  acknowledge(id: string) {
    this.edited.update((previous) => {
      const next = new Set(previous);
      next.delete(id);
      return next;
    });
  }
  async poll() {
    if (
      !this.valid() ||
      document.hidden ||
      this.feed.pending() === 'reset' ||
      (this.request && !this.request.signal.aborted)
    )
      return;
    const request = (this.request = new AbortController());
    const active = () => !request.signal.aborted && this.valid() && !document.hidden;
    try {
      const response = await this.api.get('/api/v1/pm/updates', {
        query: this.cursor ? { after: this.cursor } : {},
        background: true,
        signal: request.signal,
      });
      if (!active()) return;
      if (this.run && response.run_id !== this.run) {
        this.stop();
        this.feed.changedRun();
        return;
      }
      this.run = response.run_id;
      if (response.feed) this.feed.accept(response.feed);
      if (!active()) return;
      const distinct = [
        ...new Map(
          response.items.map((entry) => [JSON.stringify([entry.topic, entry.object_id]), entry]),
        ).values(),
      ];
      const changed = new Set<string>();
      const loaded = await Promise.all(
        [...this.targets].map(async (target) => {
          const matching = distinct.filter(
            (row) => target.topics.includes(row.topic) && (!target.visible || target.visible(row)),
          );
          if (!response.reload && !matching.length) return true;
          const editing = target.editing?.();
          if (editing && (response.reload || matching.some((row) => row.object_id === editing)))
            this.edited.update((ids) => new Set(ids).add(editing));
          matching.forEach((row) => changed.add(row.object_id));
          return target.refetch(matching, response.reload);
        }),
      );
      // Never lose a change if the subsequent scoped query failed.
      if (active() && loaded.every(Boolean)) {
        this.cursor = response.after;
        if (changed.size) {
          clearTimeout(this.highlight);
          this.changed.set(changed);
          this.highlight = setTimeout(() => this.changed.set(new Set()), 1600);
        }
      }
    } catch (error) {
      if (active()) this.feed.fail(error);
    } finally {
      if (this.request === request) this.request = undefined;
    }
  }
}
