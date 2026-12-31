import { computed, effect, inject, Injectable, signal, untracked } from '@angular/core';
import { ApiClient } from '../core/api';
import { SessionStore } from '../core/session';

@Injectable({ providedIn: 'root' })
export class AlertCountStore {
  private readonly api = inject(ApiClient);
  private readonly session = inject(SessionStore);
  private readonly viewers = signal(0);
  private readonly latest = signal<{ epoch: number; total: number } | null>(null);
  private readonly active = computed(() => this.viewers() > 0 && this.session.can('pm.asset.read')
    && !this.session.user()?.must_change_password);
  readonly count = computed(() => {
    const snapshot = this.latest();
    return snapshot?.epoch === this.session.epoch() ? snapshot.total : null;
  });
  readonly label = computed(() => {
    const count = this.count();
    return count === null ? null : `${count} active ${count === 1 ? 'alert' : 'alerts'}`;
  });

  constructor() {
    effect((onCleanup) => {
      const epoch = this.session.epoch();
      if (!this.active()) {
        this.latest.set(null);
        return;
      }
      let request: AbortController | undefined;
      const poll = async () => {
        if (document.hidden || request) return;
        const current = (request = new AbortController());
        try {
          const { total } = await this.api.get('/api/v1/pm/alerts', {
            query: { limit: '1' }, background: true, signal: current.signal,
          });
          if (!current.signal.aborted && this.session.epoch() === epoch) this.latest.set({ epoch, total });
        } catch {
          // Keep the most recent count through temporary connection failures.
        } finally {
          if (request === current) request = undefined;
        }
      };
      const timer = setInterval(poll, 5000);
      document.addEventListener('visibilitychange', poll);
      untracked(() => void poll());
      onCleanup(() => {
        request?.abort();
        clearInterval(timer);
        document.removeEventListener('visibilitychange', poll);
      });
    });
  }

  watch() {
    this.viewers.update((value) => value + 1);
    return () => this.viewers.update((value) => value - 1);
  }
}
