import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators as V } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ApiClient, AuthService, HealthStore, Problem, ProblemHandler } from './api';
import { SessionStore } from './session';
import { FieldErrorComponent, ProblemPanelComponent, MethodLabelComponent } from '../shared/display';

@Component({
  selector: 'app-login',
  imports: [ReactiveFormsModule, FieldErrorComponent, ProblemPanelComponent],
  template: ` <div class="login">
    <section class="hero">
      <div class="brand"><img src="aimi.svg" width="40" height="40" alt="" />AIMI</div>
      <div class="hero-copy">
        <p class="eyebrow">Maintenance intelligence</p>
        <h2>Predictive <br />maintenance</h2>
      </div>
      <img class="rotor" src="rotor.svg" alt="" />
      <div class="local">
        <svg
          aria-hidden="true"
          viewBox="0 0 24 24"
          width="20"
          height="20"
          fill="none"
          stroke="currentColor"
          stroke-width="1.7"
        >
          <rect x="3" y="4" width="18" height="13" rx="2" />
          <path d="M12 17v4m-5 0h10" />
        </svg>
        Local workspace
      </div>
    </section>
    <section class="signin">
      <form [formGroup]="form" (ngSubmit)="submit()">
        <h1>Sign in</h1>
        <p class="intro">Use your local account to access AIMI.</p>
        @if (session.message()) {
          <div class="notice" role="status">{{ session.message() }}</div>
        }
        <app-problem [problem]="error()" />
        <label
          >Username<input
            formControlName="username"
            required
            maxlength="80"
            autocomplete="username"
            autocapitalize="none"
            spellcheck="false"
        /></label>
        <app-field-error [control]="form.controls.username" message="Check the username." />
        <label
          >Password
          <div class="password-box">
            <input
              formControlName="password"
              required
              maxlength="512"
              [type]="reveal() ? 'text' : 'password'"
              autocomplete="current-password"
            />
            <button
              class="reveal"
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
        </label>
        <app-field-error [control]="form.controls.password" />
        <button type="submit" class="primary login-action" [disabled]="session.phase() === 'authenticating'">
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
        <details>
          <summary>Where do I find my credentials?</summary>
          <p>
            Open the local <code>demo-accounts.txt</code> file in the demo folder, or contact the
            administrator who created your account.
          </p>
        </details>
      </form>
    </section>
  </div>`,
})
export class LoginPageComponent {
  readonly session = inject(SessionStore);
  readonly error = signal<Problem | null>(null);
  readonly reveal = signal(false);
  readonly form = inject(FormBuilder).nonNullable.group({
    username: ['', [V.required, V.pattern(/^[a-zA-Z0-9._-]+$/)]],
    password: ['', V.required],
  });
  private readonly auth = inject(AuthService);
  private readonly errors = inject(ProblemHandler);
  private readonly router = inject(Router);
  async submit() {
    if (this.form.invalid || this.session.phase() === 'authenticating') {
      this.form.markAllAsTouched();
      return;
    }
    this.error.set(null);
    this.session.message.set('');
    try {
      await this.auth.signIn(this.form.getRawValue());
      this.form.reset();
      await this.router.navigateByUrl(
        this.session.user()?.must_change_password ? '/account/password' : '/account',
        { replaceUrl: true },
      );
    } catch (error) {
      const p = this.errors.show(error, this.form);
      this.error.set(p.status === 401 ? { ...p, title: 'Username or password is incorrect.' } : p);
    }
  }
}

@Component({
  selector: 'app-password',
  imports: [ReactiveFormsModule, ProblemPanelComponent, FieldErrorComponent],
  template: ` <p class="eyebrow">My account</p>
    <h1>Change password</h1>
    <form class="panel narrow" [formGroup]="form" (ngSubmit)="submit()">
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
      <button type="submit" class="primary" [disabled]="saving()">Change password</button>
    </form>`,
})
export class PasswordPageComponent {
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
  selector: 'app-account',
  imports: [RouterLink, MethodLabelComponent],
  template: ` @if (session.user(); as user) {
    <p class="eyebrow">Workspace</p>
    <h1>My account</h1>
    <section class="panel">
      <div class="line">
        <div>
          <h2>{{ user.display_name }}</h2>
          <p>{{ user.username }}</p>
        </div>
        <a class="secondary" routerLink="/account/password">Change password</a>
      </div>
      <hr />
      <h3>Assigned roles</h3>
      <div class="actions">
        @for (role of roles(); track role) {
          <span class="tag">{{ role.replaceAll('_', ' ') }}</span>
        } @empty {
          <p>No roles assigned. Contact an administrator for access.</p>
        }
      </div>
    </section>
    <section class="panel">
      <h2>Local services</h2>
      @if (status(); as health) {
        <p>Worker · {{ health.worker }} &nbsp; Feed · {{ health.feed }}</p>
        <app-method-label
          [method]="
            health.model_status === 'statistical_fallback'
              ? 'Statistical fallback'
              : health.model_status === 'verified'
                ? 'Verified bundle · eligibility varies by profile'
                : 'Degraded bundle · statistical fallback'
          "
        />
      } @else if (failed()) {
        <p role="alert">Health information is unavailable.</p>
      } @else {
        <p>Loading…</p>
      }
    </section>
  }`,
})
export class AccountPageComponent {
  readonly session = inject(SessionStore);
  readonly status = inject(HealthStore).status;
  readonly failed = inject(HealthStore).failed;
  roles() {
    return [...new Set(this.session.user()?.assignments.map((role) => role.role_code))];
  }
}
