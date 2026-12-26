import { Component, effect, inject } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { MatDialog } from '@angular/material/dialog';
import { SyntheticBannerComponent, ClockComponent } from '../shared/display';
import { SessionStore } from './session';
import { AuthService, HealthStore } from './api';
@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, SyntheticBannerComponent, ClockComponent],
  template: `
    <a href="#content" class="skip" (click)="$event.preventDefault(); content.focus()">Skip to content</a>
    <app-synthetic-banner />
    @if (session.user(); as me) {
      <div class="workspace">
        <aside>
          <a class="brand" routerLink="/account"><img src="aimi.svg" alt="" width="40" height="40" />AIMI</a>
          <nav aria-label="Workspace">
            @for (link of links; track link.path) {
              @if (
                (!link.permission || session.can(link.permission)) &&
                (!me.must_change_password || link.path === '/account/password')
              ) {
                <a
                  [routerLink]="link.path"
                  routerLinkActive="current"
                  ariaCurrentWhenActive="page"
                  [routerLinkActiveOptions]="{ exact: !link.path.startsWith('/pm/') }"
                >
                  <svg
                    aria-hidden="true"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.7"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  >
                    <path [attr.d]="link.icon" />
                  </svg>
                  {{ link.label }}</a
                >
              }
            }
          </nav>
          <section class="profile">
            <strong>{{ me.display_name }}</strong><span>{{ me.username }}</span>
            <button type="button" class="outline" (click)="logout()">Sign out</button>
          </section>
        </aside>
        <div class="body">
          <header class="topline">
            <span>Predictive maintenance</span>
            @if (!router.lastSuccessfulNavigation()?.finalUrl?.toString()?.startsWith('/pm/assets')) {
              <app-clock [clock]="health.status()?.synthetic_at ?? null" />
            }
          </header>
          @if (session.phase() === 'expiring') {
            <div role="alert" class="warning">
              Session expires in {{ session.remaining() }} seconds.
              <button class="quiet" (click)="auth.refresh()">Stay signed in</button>
            </div>
          }
          @if (session.message()) {
            <p role="alert" class="problem">{{ session.message() }}</p>
          }
        </div>
      </div>
    }
    <main #content id="content" tabindex="-1" [class.signed-in]="session.user()"><router-outlet /></main>
  `,
})
export class ShellComponent {
  readonly session = inject(SessionStore);
  readonly auth = inject(AuthService);
  readonly health = inject(HealthStore);
  readonly router = inject(Router);
  private readonly dialog = inject(MatDialog);
  readonly links = [
    { path: '/account', label: 'My account', icon: 'M12 13a5 5 0 1 0 0-10a5 5 0 1 0 0 10M3 21q1-6 9-6t9 6' },
    {
      path: '/pm/assets',
      label: 'Equipment',
      permission: 'pm.asset.read',
      icon: 'M4 3h16v18H4zM7 8h3l2-3 2 6 1-3h2M7 15h10m-10 3h6',
    },
    {
      path: '/pm/alerts',
      label: 'Alerts',
      permission: 'pm.asset.read',
      icon: 'M5 16h14l-1-3V9a6 6 0 0 0-12 0v4zM10 20q2 2 4 0M12 7v3m0 3v.1',
    },
    {
      path: '/pm/schedule',
      label: 'Schedule',
      permission: 'pm.asset.read',
      icon: 'M3 5h18v16H3zM3 10h18M7 3v4m10-4v4M7 14h3m3 3h3',
    },
    {
      path: '/pm/planning-inputs',
      label: 'Planning inputs',
      permission: 'pm.planning.manage',
      icon: 'M3 5h18v16H3zM3 10h18M7 3v4m10-4v4M12 13v5m-2.5-2.5h5',
    },
    {
      path: '/pm/jobs',
      label: 'My jobs',
      permission: 'pm.asset.read',
      icon: 'M8 4H4v17h16V4h-4M8 2h8v5H8zM8 14l3 3 5-6',
    },
    {
      path: '/pm/readiness',
      label: 'Readiness',
      permission: 'pm.asset.read',
      icon: 'M3 18a10 10 0 1 1 18 0zM12 15l4-6M6 12h1m5-6v1m6 5h1',
    },
    {
      path: '/pm/costs',
      label: 'Cost impact',
      permission: 'pm.asset.read',
      icon: 'M6 4h12M6 8h12M8 4h2a4 4 0 0 1 0 8H7l8 8',
    },
    {
      path: '/pm/decisions',
      label: 'Decision history',
      permission: 'pm.history.read',
      icon: 'M3 10a9 9 0 1 1 1 7M3 5v5h5M12 7v5l3 2',
    },
    {
      path: '/pm/what-if',
      label: 'What-if planning',
      permission: 'pm.plan.edit',
      icon: 'M4 5h4v4H4zM8 7h5m0 0v11h4M13 7h4m1-2h3v4h-3zm0 11h3v4h-3z',
    },
    {
      path: '/pm/resources',
      label: 'Resources',
      permission: 'pm.asset.read',
      icon: 'M3 3h18v18H3zM3 10h18M10 10v11M7 6h3',
    },
    {
      path: '/pm/recurring',
      label: 'Recurring issues',
      permission: 'pm.asset.read',
      icon: 'M5 6a9 9 0 0 1 16 5M3 13a9 9 0 0 0 16 5M5 2v5h5m9 15v-5h-5',
    },
    {
      path: '/pm/forecast-review',
      label: 'Forecast review',
      permission: 'pm.asset.read',
      icon: 'M3 4v16h18M6 13l5-6 4 4 6-7M13 16l2 2 6-6',
    },
    {
      path: '/pm/continuity',
      label: 'Continuity',
      permission: 'pm.asset.read',
      icon: 'M3 12h4l3-8 4 16 3-8h4',
    },
    {
      path: '/pm/playback',
      label: 'Playback',
      permission: 'pm.feed.control',
      icon: 'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M10 8l6 4-6 4z',
    },
    {
      path: '/pm/models',
      label: 'Models',
      permission: 'pm.model.read',
      icon: 'M3 19h18M5 16V9h3v7zM11 16V4h3v12zM17 16v-5h3v5z',
    },
    {
      path: '/admin/master-data',
      label: 'Master data',
      permission: 'pm.master.manage',
      icon: 'M3 6q9-6 18 0v12q-9 6-18 0zM3 6q9 6 18 0M3 12q9 6 18 0',
    },
    {
      path: '/admin/users',
      label: 'Users & roles',
      permission: 'core.user.manage',
      icon: 'M8 13a4 4 0 1 0 0-8a4 4 0 1 0 0 8M1 21q1-6 7-6t7 6m0-16a4 4 0 0 1 0 8m2 2q5 1 6 6',
    },
    {
      path: '/admin/settings',
      label: 'Settings',
      permission: 'core.config.manage',
      icon: 'M3 6h7m4 0h7M3 12h12m4 0h2M3 18h3m4 0h11M10 4v4M15 10v4M6 16v4',
    },
    {
      path: '/admin/audit',
      label: 'Audit trail',
      permission: 'core.audit.read',
      icon: 'M5 2h14v20H5ZM8 7h8M8 12h8M8 17h5',
    },
    {
      path: '/account/password',
      label: 'Change password',
      icon: 'M5 10h14v11H5ZM8 10V6a4 4 0 1 1 8 0v4M12 14v3',
    },
  ];
  constructor() {
    effect(() => {
      if (this.session.user()?.id && !this.health.status()) void this.health.read().catch(() => {});
    });
    effect(() => {
      if (this.session.phase() === 'expired') {
        this.dialog.closeAll();
        void this.router.navigateByUrl('/login', { replaceUrl: true });
      }
    });
  }
  async logout() {
    await this.auth.signOut();
    if (!this.session.current()) {
      this.dialog.closeAll();
      await this.router.navigateByUrl('/login', { replaceUrl: true });
    }
  }
}
