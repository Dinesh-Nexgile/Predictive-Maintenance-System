import { DatePipe } from '@angular/common';
import { Component, computed, inject, signal, ViewEncapsulation } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators as V } from '@angular/forms';
import { Router } from '@angular/router';
import { ApiClient, AuthService, Problem, ProblemHandler } from './api';
import { GlyphComponent } from './login-machine';
import { loginZoom } from './desktop-viewport';
import { SessionStore } from './session';
import { workspaceHome } from './home';
import { FieldErrorComponent, ProblemPanelComponent } from '../shared/display';
import { PageRefreshDirective } from '../shared/page-refresh';

@Component({
  selector: 'app-login',
  host: {
    '[style.--login-zoom]': 'scale()',
    '(window:resize)': 'resize()',
  },
  // The login stylesheet is prefixed for this screen, including its nested SVG components.
  encapsulation: ViewEncapsulation.None,
  styleUrl: './login.css',
  imports: [GlyphComponent, ReactiveFormsModule, FieldErrorComponent, ProblemPanelComponent],
  template: ` <div class="access-screen">
    <header class="access-brand">
      <svg
        aria-hidden="true"
        width="44"
        height="48"
        viewBox="0 0 44 48"
        fill="none"
        stroke="currentColor"
        stroke-width="2.7"
        stroke-linejoin="round"
        stroke-linecap="round"
      >
        <path d="M4 18v-5L22 3l18 10v5M4 30v5l18 10 18-10v-5" />
        <path d="M2 25h11l5-11 7 20 5-12 2 3h10" />
      </svg>
      <span class="access-wordmark">
        <strong>Predictive Maintenance</strong>
        <span>AIMI Labs</span>
      </span>
    </header>
    <section class="access-panel" aria-labelledby="access-title">
      <form [formGroup]="form" (ngSubmit)="submit(username, password)">
        <header class="access-heading">
          <h1 id="access-title">Sign in</h1>
          <p>Access your maintenance workspace.</p>
        </header>
        @if (session.message()) {
          <div class="notice" role="status">{{ session.message() }}</div>
        }
        <app-problem [problem]="error()" />
        <label for="login-user">Username</label>
        <div class="credential">
          <app-glyph path="M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2" />
          <input
            #username
            id="login-user"
            placeholder="Enter your username"
            aria-describedby="login-user-error"
            [attr.aria-invalid]="
              form.controls.username.invalid &&
              (form.controls.username.touched || form.controls.username.dirty)
            "
            formControlName="username"
            required
            maxlength="80"
            autocomplete="username"
            autocapitalize="none"
            spellcheck="false"
          />
        </div>
        <app-field-error
          id="login-user-error"
          [control]="form.controls.username"
          message="Use letters, numbers, periods, underscores or hyphens."
        />
        <label for="login-password">Password</label>
        <div class="credential">
          <app-glyph path="M7 10V7a5 5 0 0 1 10 0v3M6 10h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2ZM12 15v2" />
          <input
            #password
            id="login-password"
            placeholder="Enter your password"
            aria-describedby="login-password-error caps-notice"
            [attr.aria-invalid]="
              form.controls.password.invalid &&
              (form.controls.password.touched || form.controls.password.dirty)
            "
            (keydown)="updateCaps($event)"
            (keyup)="updateCaps($event)"
            (blur)="caps.set(false)"
            formControlName="password"
            required
            maxlength="512"
            [type]="reveal() ? 'text' : 'password'"
            autocomplete="current-password"
          />
          <button
            class="access-reveal"
            type="button"
            [attr.aria-label]="reveal() ? 'Hide password' : 'Show password'"
            (click)="reveal.set(!reveal())"
          >
            <svg
              aria-hidden="true"
              width="20"
              height="20"
              viewBox="0 0 24 24"
              stroke="currentColor"
              fill="none"
              stroke-width="1.8"
            >
              <path d="M2 12Q12-3 22 12Q12 27 2 12Z" />
              <circle cx="12" cy="12" r="3" />
              @if (reveal()) {
                <path d="M3 3 21 21" />
              }
            </svg>
          </button>
        </div>
        <app-field-error id="login-password-error" [control]="form.controls.password" />
        <div id="caps-notice" role="status">
          @if (caps()) {
            <span class="caps"><app-glyph path="m3 13 9-10 9 10h-5v4H8v-4zM8 21h8" />Caps Lock is on</span>
          }
        </div>
        <button
          type="submit"
          class="login-action"
          [class.busy]="session.phase() === 'authenticating'"
          [disabled]="session.phase() === 'authenticating'"
        >
          {{ session.phase() === 'authenticating' ? 'Signing in…' : 'Sign in' }}
          <svg
            aria-hidden="true"
            width="20"
            height="20"
            viewBox="0 0 24 24"
            stroke="currentColor"
            fill="none"
            stroke-width="1.8"
          >
            <path d="M4 12H20M13 5l7 7-7 7" />
          </svg>
        </button>
      </form>
      <details class="access-help">
        <summary>
          <app-glyph path="M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9 9a3 3 0 0 1 6 0c0 2-3 2-3 5M12 17h.01" />
          Need help signing in?
        </summary>
        <p>
          Open the local <code>demo-accounts.txt</code> file in the demo folder, or contact the
          administrator who created your account.
        </p>
      </details>
    </section>
    <section class="access-copy" aria-labelledby="access-copy-title">
      <h2 id="access-copy-title">Stay ahead of <span>downtime.</span></h2>
      <p>Predict when aircraft, ships, trucks,<br />and factory machinery need service.</p>
    </section>
    <ul class="access-features" role="list">
      <li>
        <app-glyph path="M2 12h5l3-9 5 18 3-9h4" />
        <span>Monitor health</span>
        <p>Track sensor trends.</p>
      </li>
      <li>
        <app-glyph path="M3 3v18h18M7 15l5-5 3 3 6-7m-5 0h5v5" />
        <span>Predict faults</span>
        <p>Spot early signs of wear.</p>
      </li>
      <li>
        <app-glyph path="M6 3v4m12-4v4M4 6h16a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Zm-1 4h18m-13 5 2 2 4-4" />
        <span>Schedule repairs</span>
        <p>Choose a service window.</p>
      </li>
    </ul>
  </div>`,
})
export class LoginPageComponent {
  readonly scale = signal(loginZoom());
  resize() {
    this.scale.set(loginZoom());
  }

  readonly session = inject(SessionStore);
  readonly error = signal<Problem | null>(null);
  readonly reveal = signal(false);
  readonly caps = signal(false);

  updateCaps(event: KeyboardEvent) {
    this.caps.set(event.getModifierState('CapsLock'));
  }
  readonly form = inject(FormBuilder).nonNullable.group({
    username: ['', [V.required, V.pattern(/^[a-zA-Z0-9._-]+$/)]],
    password: ['', V.required],
  });
  private readonly auth = inject(AuthService);
  private readonly errors = inject(ProblemHandler);
  private readonly router = inject(Router);
  async submit(username?: HTMLInputElement, password?: HTMLInputElement) {
    if (this.session.phase() === 'authenticating') return;
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      (this.form.controls.username.invalid ? username : password)?.focus();
      return;
    }
    this.error.set(null);
    this.reveal.set(false);
    this.session.message.set('');
    try {
      await this.auth.signIn(this.form.getRawValue());
      this.form.reset();
      const resume = this.session.demoResume();
      this.session.demoResume.set(null);
      const destination = resume && this.session.can('pm.feed.control') && !this.session.user()?.must_change_password
        ? resume
        : workspaceHome(this.session.current());
      await this.router.navigateByUrl(destination, { replaceUrl: true });
    } catch (error) {
      const p = this.errors.show(error, this.form);
      this.error.set(p.status === 401 ? { ...p, title: 'Username or password is incorrect.' } : p);
    }
  }
}

@Component({
  selector: 'app-password-form',
  imports: [ReactiveFormsModule, ProblemPanelComponent, FieldErrorComponent],
  styles: ['form { max-inline-size: 33rem; }'],
  template: ` <form [formGroup]="form" (ngSubmit)="submit()">
      @if (session.user()?.must_change_password) {
        <p class="notice">Choose a new password to continue.</p>
      }
      <app-problem [problem]="error()" />
      <label
        >Current password<input
          type="password"
          required
          formControlName="current_password"
          autocomplete="current-password"
          maxlength="512"
      /></label>
      <app-field-error [control]="form.controls.current_password" />
      <label
        >New password<input
          type="password"
          required
          formControlName="new_password"
          autocomplete="new-password"
          maxlength="512"
          aria-describedby="password-rule"
      /></label>
      <small id="password-rule">Use at least 10 characters.</small>
      <app-field-error [control]="form.controls.new_password" message="Enter at least 10 characters." />
      <p>Changing your password signs you out of every session.</p>
      <div class="actions">
        <button type="submit" class="primary" [disabled]="saving()">
          {{ saving() ? 'Updating…' : 'Change password' }}
        </button>
      </div>
    </form>`,
})
export class PasswordFormComponent {
  readonly session = inject(SessionStore);
  readonly error = signal<Problem | null>(null);
  readonly saving = signal(false);
  readonly form = inject(FormBuilder).nonNullable.group({
    current_password: ['', V.required],
    new_password: ['', [V.required, V.minLength(10)]],
  });
  private readonly api = inject(ApiClient);
  private readonly errors = inject(ProblemHandler);
  private readonly router = inject(Router);
  async submit() {
    if (this.form.invalid || this.saving()) {
      this.form.markAllAsTouched();
      return;
    }
    this.saving.set(true);
    try {
      await this.api.post('/api/v1/auth/password', this.form.getRawValue());
      this.form.reset();
      this.session.end('anonymous', 'Password changed. Sign in again.', true);
      await this.router.navigateByUrl('/login', { replaceUrl: true });
    } catch (e) {
      this.error.set(this.errors.show(e, this.form));
    } finally {
      this.saving.set(false);
    }
  }
}

@Component({
  selector: 'app-password',
  imports: [PasswordFormComponent],
  template: `
    <header class="page-header">
      <div class="page-header-heading">
        <p class="eyebrow">My account</p>
        <h1>Change password</h1>
      </div>
    </header>
    <section class="panel narrow"><app-password-form /></section>
  `,
})
export class PasswordPageComponent {}

// Labels only. The session supplies the actual grants and their scope.
const permissionNames: Record<string, string> = {
  'core.audit.read': 'Read audit records',
  'core.config.manage': 'Manage system settings',
  'core.role.manage': 'Manage role assignments',
  'core.user.manage': 'Manage user accounts',
  'pm.action.approve': 'Approve maintenance actions',
  'pm.alert.manage': 'Manage equipment alerts',
  'pm.asset.read': 'View equipment and readings',
  'pm.availability.record': 'Record equipment availability',
  'pm.cost.adjust': 'Adjust cost estimates',
  'pm.feed.control': 'Control the sensor feed',
  'pm.feed.reset': 'Reset the sensor feed',
  'pm.feed.run': 'Run the sensor feed',
  'pm.finding.manage': 'Manage shared findings',
  'pm.history.read': 'View maintenance decisions',
  'pm.job.execute': 'Perform maintenance jobs',
  'pm.master.manage': 'Manage master data',
  'pm.model.activate': 'Activate models',
  'pm.model.read': 'View model details',
  'pm.plan.edit': 'Edit planning options',
  'pm.planning.manage': 'Manage planning constraints and resources',
  'pm.reading.ingest': 'Import sensor readings',
  'pm.review.record': 'Record prediction reviews',
  'pm.schedule.confirm': 'Confirm maintenance schedules',
};

const roleNames: Record<string, string> = {
  PLATFORM_ADMIN: 'Platform administrator',
  SECURITY_AUDITOR: 'Security auditor',
  PM_PLANNER: 'PM Planner',
  PM_TECHNICIAN: 'PM Technician',
  PM_LEADER: 'PM Leader',
  PM_REVIEWER: 'PM Reviewer',
  INGEST_SERVICE: 'Telemetry ingest service',
};

const roleName = (code: string) => roleNames[code] ?? code.replaceAll('_', ' ');

@Component({
  selector: 'app-account',
  imports: [DatePipe, GlyphComponent, PageRefreshDirective, PasswordFormComponent],
  templateUrl: './account.html',
  styleUrl: './account.css',
})
export class AccountPageComponent {
  readonly passwordOpen = signal(false);
  readonly session = inject(SessionStore);
  readonly roles = computed(() => [...new Set(this.session.user()?.assignments.map(role => role.role_code))].map(roleName));
  private readonly groupIds = computed(() => new Set(Object.values(this.session.current()?.scopes ?? {}).flat()));
  private readonly namedGroups = computed(() => new Map(this.session.current()?.groups?.map(group => [group.id, group.name])));
  readonly equipmentGroups = computed(() => {
    const assignments = this.session.user()?.assignments ?? [];
    return [...this.namedGroups()].filter(([id]) => this.groupIds().has(id)).map(([id, name]) => ({
      id, name,
      roles: [...new Set(assignments.filter(role => role.asset_group_id === id).map(role => roleName(role.role_code)))],
    }));
  });
  readonly permissions = computed(() => {
    const account = this.session.current();
    if (!account) return [];
    return account.permissions.map(code => {
      const groups = account.scopes[code] ?? [];
      const names = groups.map(id => this.namedGroups().get(id)).filter(name => name !== undefined);
      const scope = !groups.length ? 'Global' : groups.length === this.groupIds().size
        ? 'All assigned groups' : names.length === groups.length ? names.join(', ') : this.groupLabel(groups.length);
      return { code, name: permissionNames[code] ?? code, scope };
    }).sort((a, b) => a.name.localeCompare(b.name));
  });
  readonly scope = computed(() => {
    const groups = this.groupIds().size;
    const global = Object.values(this.session.current()?.scopes ?? {}).some(ids => !ids.length);
    if (!groups) return global ? 'Global' : 'No assigned scope';
    return (global ? 'Global and ' : '') + this.groupLabel(groups);
  });
  readonly remaining = computed(() => {
    const seconds = this.session.remaining();
    if (seconds < 60) return 'Less than 1 min';
    const minutes = Math.ceil(seconds / 60);
    const hours = Math.floor(minutes / 60);
    return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
  });
  private groupLabel(count: number) {
    return count === 1 ? '1 asset group' : count + ' asset groups';
  }
}
