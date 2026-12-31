import { computed, DestroyRef, inject, Injectable, signal } from '@angular/core';
import type { components } from './contract.generated';
export type Types = components['schemas'];
export type Session = Types['SessionView'];

// Order is not authority. Normalize permission and group order before comparing
// independently fetched views of the same session.
function accessKey(view: Session) {
  const scope = [...view.permissions].sort().map((p) => [p, [...(view.scopes[p] ?? [])].sort()]);
  return JSON.stringify([view.user.id, view.user.must_change_password, scope]);
}

export type Phase =
  'checking' | 'anonymous' | 'authenticating' | 'change-required' | 'active' | 'expiring' | 'expired';

@Injectable({ providedIn: 'root' })
export class SessionStore {
  readonly current = signal<Session | null>(null);
  readonly phase = signal<Phase>('checking');
  readonly message = signal('');
  readonly demoResume = signal<'/pm/playback' | '/pm/playback/supervised' | '/pm/playback/visualization' | null>(null);
  readonly user = computed(() => this.current()?.user);
  readonly initials = computed(() => {
    const name = this.user()?.display_name.trim() || this.user()?.username || '';
    return name.split(/\s+/).slice(0, 2).map(part => Array.from(part)[0] ?? '').join('').toUpperCase();
  });
  readonly epoch = signal(0);
  readonly remaining = signal(0);
  // Keep editors separate. Never retain a password or session token in a draft.
  private readonly drafts = new Map<string, { access: string; data: Record<string, string> }>();
  private readonly channel =
    typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('aimi-session') : null;

  constructor() {
    const timer = setInterval(() => this.tick(), 1000);
    if (this.channel)
      this.channel.onmessage = ({ data }) => {
        if (data === 'signed-out') this.drafts.clear();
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
    const previous = this.current();
    const access = accessKey(view);
    if (previous && (previous.csrf_token !== view.csrf_token || accessKey(previous) !== access)) {
      // Route guards ran for the previous identity. Detach the old page before
      // accepting credentials for a different identity or permission set.
      this.drafts.clear();
      this.end('expired', 'Access changed. Sign in to check your permissions.');
      return;
    }
    if (!previous) this.epoch.update((x) => x + 1);
    this.current.set(view);
    this.message.set('');
    this.tick();
    for (const [key, draft] of this.drafts) {
      if (draft.access !== access || !this.can(key)) this.drafts.delete(key);
    }
    if (broadcast) this.channel?.postMessage('changed');
  }
  end(phase: 'expired' | 'anonymous', message = '', broadcast = false) {
    this.epoch.update((x) => x + 1);
    this.current.set(null);
    this.phase.set(phase);
    this.message.set(message);
    this.demoResume.set(null);
    if (phase === 'anonymous') this.drafts.clear();
    if (broadcast) this.channel?.postMessage(phase === 'anonymous' ? 'signed-out' : 'changed');
  }
  touch() {
    this.current.update((s) => s && { ...s, idle_expires_at: new Date(Date.now() + 3600000).toISOString() });
    this.tick();
  }
  can(permission: string) {
    return !!this.current()?.permissions.includes(permission);
  }
  remember(permission: string, data: Record<string, string>) {
    const current = this.current();
    if (current && this.can(permission)) this.drafts.set(permission, { access: accessKey(current), data });
  }
  recover(permission: string) {
    const current = this.current();
    const draft = this.drafts.get(permission);
    if (!current || draft?.access !== accessKey(current) || !this.can(permission)) return;
    return draft.data;
  }
  forget(permission: string) {
    this.drafts.delete(permission);
  }
}
