import { afterNextRender, Component, computed, effect, ElementRef, inject, Injector, signal, viewChild } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { CdkTrapFocus } from '@angular/cdk/a11y';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { MatDialog } from '@angular/material/dialog';
import { AlertCountStore } from '../pm/alert-count';
import { FieldPickersDirective } from '../shared/field-pickers';
import { ClockComponent } from '../shared/display';
import { SessionStore } from './session';
import { AuthService, HealthStore } from './api';
import { workspaceHome } from './home';
import { workspaceSections } from './navigation';

const accountIcon = 'M12 13a5 5 0 1 0 0-10a5 5 0 1 0 0 10M3 21q1-6 9-6t9 6';

function measureSidebarMode() {
  if (window.matchMedia?.('(min-width: 560px)').matches ?? window.innerWidth >= 560) return 'docked';
  // A zoomed desktop tab can have a phone-sized viewport inside a wide window.
  return window.outerWidth >= 560 && window.matchMedia?.('(any-pointer: fine)').matches
    ? 'rail' : 'drawer';
}

@Component({
  selector: 'app-root',
  hostDirectives: [FieldPickersDirective],
  styleUrl: './workspace.css',
  host: {
    '(document:pointerdown)': 'closeProfileOnOutsidePress($event)',
    '(window:resize)': 'updateSidebarMode()',
  },
  imports: [RouterOutlet, RouterLink, RouterLinkActive, NgTemplateOutlet, CdkTrapFocus, ClockComponent],
  template: `
    <a href="#content" class="skip" (click)="$event.preventDefault(); skipToContent(content)">Skip to content</a>
    @if (session.user(); as me) {
      <div class="workspace">
        <div class="body" [attr.inert]="drawerOpen() ? '' : null">
          <header class="topline">
            <div class="topline-context">
              <a class="brand" [routerLink]="homeRoute()" [class.compact-brand]="sidebarCollapsed()"
                [attr.title]="sidebarCollapsed() ? 'Predictive Maintenance · AIMI Labs' : null">
                <span class="brand-icon" aria-hidden="true">
                  <svg viewBox="0 0 44 48" fill="none" stroke="currentColor" stroke-width="3.3" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M4 18v-5L22 3l18 10v5M4 30v5l18 10 18-10v-5" />
                    <path d="M2 25h11l5-11 7 20 5-12 2 3h10" />
                  </svg>
                </span>
                <span class="brand-wordmark" [class.sr-only]="sidebarCollapsed()">
                  <strong>Predictive Maintenance</strong>
                  <span>AIMI Labs</span>
                </span>
                <span class="sr-only">Home</span>
              </a>
              @if (sections().length) {
                <button
                  #menu
                  type="button"
                  class="menu-toggle"
                  aria-label="Menu"
                  aria-controls="workspace-menu"
                  [attr.aria-expanded]="sidebarOpen()"
                  [title]="sidebarToggleTitle()"
                  (click)="toggleMenu()"
                  (keydown.escape)="dismissMenu()"
                >
                  <svg aria-hidden="true" viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                    <rect x="3" y="4" width="18" height="16" rx="2" />
                    <path d="M9 4v16" />
                    <path [attr.d]="sidebarOpen() ? 'm16 9-3 3 3 3' : 'm13 9 3 3-3 3'" />
                  </svg>
                </button>
              }
            </div>
            <app-clock class="workspace-time" [showCurrentTime]="true" [compact]="true" />
            <div
              #profile
              class="profile-disclosure"
              (focusout)="leaveProfileFocus($event, profile)"
              (keydown.escape)="dismissProfile(profileButton)"
            >
              <ng-template #profileName>
                <strong>{{ me.display_name }}</strong>
                <small><span aria-hidden="true">&#64;</span>{{ me.username }}</small>
              </ng-template>
              <button
                #profileButton
                type="button"
                class="profile-trigger"
                aria-controls="profile-actions"
                [attr.aria-expanded]="profileOpen()"
                (click)="toggleProfile()"
              >
                <span class="avatar" aria-hidden="true">{{ initials() }}</span>
                <span class="sr-only">Account menu for</span>
                <span class="profile-name">
                  <ng-container [ngTemplateOutlet]="profileName" />
                </span>
                <svg class="profile-chevron" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="m6 9 6 6 6-6" />
                </svg>
              </button>
              <div id="profile-actions" class="profile-menu" [hidden]="!profileOpen()">
                <div class="profile-summary" aria-hidden="true">
                  <ng-container [ngTemplateOutlet]="profileName" />
                </div>
                <a
                  [routerLink]="me.must_change_password ? '/account/password' : '/account'"
                  routerLinkActive="current"
                  ariaCurrentWhenActive="page"
                  (click)="openAccount(content)"
                >
                  <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
                    <path [attr.d]="accountIcon" />
                  </svg>
                  My account
                </a>
                <button type="button" (click)="logout()">
                  <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h5M16 7l5 5-5 5m5-5H9" />
                  </svg>
                  Sign out
                </button>
              </div>
            </div>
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
        @if (sections().length) {
          <div class="sidebar-backdrop" aria-hidden="true" [class.open]="drawerOpen()" (click)="dismissMenu()"></div>
          <aside
            id="workspace-menu"
            class="workspace-sidebar"
            [class.open]="sidebarVisible()"
            [class.collapsed]="sidebarCollapsed()"
            [attr.role]="drawerOpen() ? 'dialog' : null"
            [attr.aria-modal]="drawerOpen() ? 'true' : null"
            [attr.aria-labelledby]="drawerOpen() ? 'workspace-menu-title' : null"
            [attr.inert]="sidebarVisible() ? null : ''"
            [attr.aria-hidden]="sidebarVisible() ? null : 'true'"
            [cdkTrapFocus]="drawerOpen()"
            (keydown.escape)="dismissMenu()"
          >
            <div class="sidebar-header">
              <p id="workspace-menu-title">Navigation</p>
              <button
                #drawerClose
                type="button"
                class="drawer-close quiet"
                aria-label="Close sidebar"
                (click)="dismissMenu()"
              >
                <svg aria-hidden="true" viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
                  <path d="m6 6 12 12M18 6 6 18" />
                </svg>
              </button>
            </div>
            <div class="sidebar-menu">
              <nav aria-label="Workspace">
                @if (featureSections().length) {
                  <div class="feature-links">
                    @for (section of featureSections(); track section.label) {
                      <ng-container [ngTemplateOutlet]="navGroup" [ngTemplateOutletContext]="{ $implicit: section }" />
                    }
                  </div>
                }
                @if (demoSection(); as demo) {
                  <div class="demo-dock">
                    <ng-container [ngTemplateOutlet]="navGroup" [ngTemplateOutletContext]="{ $implicit: demo }" />
                  </div>
                }
                <ng-template #navGroup let-section>
                  <div class="nav-section" role="group" [attr.aria-label]="section.label">
                    <p class="nav-label" aria-hidden="true">{{ section.label }}</p>
                    @for (link of section.links; track link.path) {
                      @let isAlerts = link.path === '/pm/alerts';
                      @let count = isAlerts ? alerts.count() : null;
                      <div class="nav-item">
                        <a
                          class="nav-link"
                          [class.has-alert-count]="count !== null && count > 0"
                          [routerLink]="link.path"
                          routerLinkActive="current"
                          ariaCurrentWhenActive="page"
                          [routerLinkActiveOptions]="{ exact: !link.path.startsWith('/pm/') }"
                          [attr.aria-label]="link.label"
                          [attr.aria-description]="isAlerts ? alerts.label() : null"
                          [attr.title]="sidebarCollapsed() ? (isAlerts && alerts.label() ? alerts.label() : link.label) : null"
                          (click)="closeMenu(content)"
                        >
                          <span class="nav-icon" aria-hidden="true">
                            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                              <path [attr.d]="link.icon" />
                            </svg>
                          </span>
                          <span class="nav-text">{{ link.label }}</span>
                          @if (section.label === 'Demo') {
                            <span class="nav-arrow" aria-hidden="true">›</span>
                          }
                        </a>
                        <!-- The changing count describes the link and is separate from its stable name. -->
                        @if (count !== null && count > 0) {
                          <span class="nav-alert-count" aria-hidden="true">{{ count > 99 ? '99+' : count }}</span>
                        }
                      </div>
                    }
                  </div>
                </ng-template>
              </nav>
            </div>
          </aside>
        }
      </div>
    }
    <main
      #content id="content" tabindex="-1"
      [class.signed-in]="session.user()" [class.has-sidebar]="sidebarDocked()"
      [class.sidebar-collapsed]="sidebarCollapsed() || sidebarMode() === 'rail'" [attr.inert]="drawerOpen() ? '' : null"
    >
      <router-outlet />
    </main>
  `,
})
export class ShellComponent {
  readonly session = inject(SessionStore);
  readonly auth = inject(AuthService);
  readonly health = inject(HealthStore);
  readonly alerts = inject(AlertCountStore);
  readonly router = inject(Router);
  private readonly dialog = inject(MatDialog);
  private readonly injector = inject(Injector);
  readonly sidebarMode = signal(measureSidebarMode());
  private readonly compactSidebar = computed(() => this.sidebarMode() !== 'docked');
  private readonly menu = viewChild<ElementRef<HTMLButtonElement>>('menu');
  private readonly drawerClose = viewChild<ElementRef<HTMLButtonElement>>('drawerClose');
  private readonly desktopMenuOpen = signal(true);
  private readonly mobileMenuOpen = signal(false);
  readonly accountIcon = accountIcon;
  readonly homeRoute = computed(() => workspaceHome(this.session.current()));
  readonly profileOpen = signal(false);
  readonly initials = this.session.initials;
  readonly sections = computed(() => workspaceSections(this.session.current()));
  private readonly hasAlerts = computed(() => this.sections().some(({ links }) => links.some(({ path }) => path === '/pm/alerts')));
  readonly drawerOpen = computed(() => this.compactSidebar() && this.mobileMenuOpen() && this.sections().length > 0);
  readonly sidebarOpen = computed(() => this.compactSidebar() ? this.drawerOpen() : this.desktopMenuOpen());
  readonly sidebarDocked = computed(() => this.sidebarMode() !== 'drawer' && this.sections().length > 0);
  readonly sidebarCollapsed = computed(() => this.sidebarDocked() && !this.sidebarOpen());
  readonly sidebarVisible = computed(() => this.sidebarDocked() || this.drawerOpen());
  readonly sidebarToggleTitle = computed(() => {
    if (this.compactSidebar()) return this.drawerOpen() ? 'Close sidebar' : 'Open sidebar';
    return this.desktopMenuOpen() ? 'Collapse sidebar' : 'Expand sidebar';
  });
  readonly featureSections = computed(() => this.sections().filter((section) => section.label !== 'Demo'));
  readonly demoSection = computed(() => this.sections().find((section) => section.label === 'Demo'));

  updateSidebarMode() {
    this.sidebarMode.set(measureSidebarMode());
  }

  leaveProfileFocus(event: FocusEvent, profile: HTMLElement) {
    if (!(event.relatedTarget instanceof Node) || !profile.contains(event.relatedTarget))
      this.closeProfile();
  }

  toggleProfile() {
    this.mobileMenuOpen.set(false);
    this.profileOpen.update((open) => !open);
  }

  dismissProfile(trigger: HTMLButtonElement) {
    if (!this.profileOpen()) return;
    this.closeProfile();
    trigger.focus();
  }

  closeProfileOnOutsidePress(event: PointerEvent) {
    if (this.profileOpen() && event.target instanceof Element && !event.target.closest('.profile-disclosure'))
      this.closeProfile();
  }

  openAccount(content: HTMLElement) {
    this.closeProfile();
    if (this.drawerOpen()) this.closeMenu(content);
    else content.focus({ preventScroll: true });
  }

  private closeProfile() {
    this.profileOpen.set(false);
  }

  toggleMenu() {
    this.closeProfile();
    if (!this.compactSidebar()) {
      this.desktopMenuOpen.update((open) => !open);
    } else if (this.drawerOpen()) {
      this.dismissMenu();
    } else {
      this.mobileMenuOpen.set(true);
      afterNextRender(() => {
        if (this.drawerOpen()) this.drawerClose()?.nativeElement.focus({ preventScroll: true });
      }, { injector: this.injector });
    }
  }

  dismissMenu() {
    if (!this.sidebarOpen()) return;
    this.closeProfile();
    if (this.compactSidebar()) this.mobileMenuOpen.set(false);
    else this.desktopMenuOpen.set(false);
    afterNextRender(() => this.menu()?.nativeElement.focus({ preventScroll: true }), { injector: this.injector });
  }

  closeMenu(content: HTMLElement) {
    if (!this.drawerOpen()) return;
    this.mobileMenuOpen.set(false);
    afterNextRender(() => content.focus({ preventScroll: true }), { injector: this.injector });
  }

  skipToContent(content: HTMLElement) {
    if (this.drawerOpen()) this.closeMenu(content);
    else content.focus();
  }

  constructor() {
    effect((onCleanup) => {
      if (this.hasAlerts()) onCleanup(this.alerts.watch());
    });
    effect(() => {
      if (!this.compactSidebar()) this.mobileMenuOpen.set(false);
    });
    effect(() => {
      if (this.session.user()?.id && !this.health.status()) void this.health.read().catch(() => {});
    });
    effect(() => {
      if (this.session.phase() === 'expired') {
        this.closeProfile();
        this.mobileMenuOpen.set(false);
        this.desktopMenuOpen.set(true);
        this.dialog.closeAll();
        void this.router.navigateByUrl('/login', { replaceUrl: true });
      }
    });
  }
  async logout() {
    await this.auth.signOut();
    if (!this.session.current()) {
      this.closeProfile();
      this.mobileMenuOpen.set(false);
      this.desktopMenuOpen.set(true);
      this.dialog.closeAll();
      await this.router.navigateByUrl('/login', { replaceUrl: true });
    }
  }
}
