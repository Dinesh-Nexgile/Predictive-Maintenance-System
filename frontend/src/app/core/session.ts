import { computed, DestroyRef, inject, Injectable, signal } from '@angular/core';
import type { components } from './contract.generated';
export type Types = components['schemas'];
export type Session = Types['SessionView'];

export type Phase =
  'checking' | 'anonymous' | 'authenticating' | 'change-required' | 'active' | 'expiring' | 'expired';

@Injectable({ providedIn: 'root' })
export class SessionStore {
  readonly current = signal<Session | null>(null);
  readonly phase = signal<Phase>('checking');
  readonly message = signal('');
  readonly user = computed(() => this.current()?.user);
  readonly epoch = signal(0);
  readonly remaining = signal(0);
  // In-memory text only. Never retain passwords or protected response objects here.
  private draft?: { id: string; permission: string; data: Record<string, string> };
  private readonly channel =
    typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('aimi-session') : null;

  constructor() {
    const timer = setInterval(() => this.tick(), 1000);
    if (this.channel)
      this.channel.onmessage = () => {
        if (this.current()) this.end('expired', 'Session changed in another tab. Sign in again.');
      };
    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      this.channel?.close();
    });
  }

  tick(now = Date.now()) {
    const session = this.current();
    if (!session) return;
    const seconds = Math.ceil(
      (Math.min(Date.parse(session.expires_at), Date.parse(session.idle_expires_at)) - now) / 1000,
    );
    this.remaining.set(Math.max(0, seconds));
    if (seconds <= 0) this.end('expired', 'Your session ended. Sign in to continue.');
    else
      this.phase.set(
        seconds <= 120 ? 'expiring' : session.user.must_change_password ? 'change-required' : 'active',
      );
  }
  accept(view: Session, broadcast = false) {
    this.epoch.update((x) => x + 1);
    this.current.set(view);
    this.message.set('');
    this.tick();
    if (this.draft && (this.draft.id !== view.user.id || !this.can(this.draft.permission)))
      this.draft = undefined;
    if (broadcast) this.channel?.postMessage('changed');
  }
  end(phase: 'expired' | 'anonymous', message = '', broadcast = false) {
    this.epoch.update((x) => x + 1);
    this.current.set(null);
    this.phase.set(phase);
    this.message.set(message);
    if (phase === 'anonymous') this.draft = undefined;
    if (broadcast) this.channel?.postMessage('changed');
  }
  touch() {
    this.current.update((s) => s && { ...s, idle_expires_at: new Date(Date.now() + 3600000).toISOString() });
    this.tick();
  }
  can(permission: string) {
    return !!this.current()?.permissions.includes(permission);
  }
  remember(permission: string, data: Record<string, string>) {
    const id = this.user()?.id;
    if (id && this.can(permission)) this.draft = { id, permission, data };
  }
  recover(permission: string) {
    if (this.draft?.id !== this.user()?.id || this.draft?.permission !== permission || !this.can(permission))
      return;
    const data = this.draft.data;
    this.draft = undefined;
    return data;
  }
  forget() {
    this.draft = undefined;
  }
}
