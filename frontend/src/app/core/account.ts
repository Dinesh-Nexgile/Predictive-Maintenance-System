import { Component, inject, signal, ViewEncapsulation } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators as V } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ApiClient, AuthService, HealthStore, Problem, ProblemHandler } from './api';
import { GlyphComponent } from './login-machine';
import { SessionStore } from './session';
import { FieldErrorComponent, ProblemPanelComponent, MethodLabelComponent } from '../shared/display';

@Component({
  selector: 'app-login',
  // The login stylesheet is prefixed for this screen, including its nested SVG components.
  encapsulation: ViewEncapsulation.None,
  styleUrl: './login.css',
  imports: [GlyphComponent, ReactiveFormsModule, FieldErrorComponent, ProblemPanelComponent],
  template: ` <div class="access-screen">
    <svg class="access-waves" aria-hidden="true" viewBox="0 0 1440 240" preserveAspectRatio="none">
      @for (n of [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]; track n) {
        <path
          [attr.d]="'M-20 ' + (16 + n * 9) + ' C340 355 790 ' + (38 + n * 15) + ' 1460 ' + (210 - n * 13)"
        />
      }
    </svg>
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
      <span>AIMI <strong>Labs</strong></span>
      <span class="access-product">Predictive Maintenance</span>
    </header>
    <div class="access-copy">
      <h2>Stay ahead of <span>downtime.</span></h2>
      <ol class="access-steps" aria-label="How predictive maintenance works">
        <li><app-glyph path="M2 12h5l3-9 4 18 3-9h5" />Monitor equipment</li>
        <li>
          <app-glyph path="M3 4v16h18M6 15l5-6 4 3 6-8m-5 0h5v5" />
          Predict failures
        </li>
        <li>
          <app-glyph path="M4 5h16v16H4zM8 3v4m8-4v4M4 10h16m-11 5 2 2 4-4" />
          Plan repairs
        </li>
      </ol>
      <div class="access-scene">
        <!-- Extend the forecast's signal into the surrounding page. -->
        <svg class="access-telemetry" aria-hidden="true" viewBox="-600 0 2736 1024">
          <g transform="translate(768 494)">
            <circle r="406" />
            <circle r="454" stroke-dasharray="2 12" stroke-width="8" />
            <circle r="519" stroke-dasharray="10 14" />
            <circle r="623" />
          </g>
          <defs>
            <path
              id="login-wave"
              pathLength="100"
              d="M-600 476h256l22-12 12 19 21-7h66l22 10 15-28 21 82 25-148 26 100 13-16h92
                 l16-9 23 17 27-8h51l18-22 18 46 15-23 15 3 24-96 27 163 23-89 14 18h48
                 l15-8 16 18 24-10h93"
            />
          </defs>
          @for (scale of [1, -1]; track scale) {
            <g class="sensor-wave" [attr.transform]="scale === 1 ? null : 'translate(1536 0) scale(-1 1)'">
              <use href="#login-wave" />
              <use href="#login-wave" class="wave-pulse" />
              <circle cx="458" cy="476" r="8" />
            </g>
          }
        </svg>
        <img
          src="login-domains-v1.png"
          width="1536"
          height="1024"
          fetchpriority="high"
          alt="Aviation, naval, land and manufacturing equipment connected to a maintenance forecast."
        />
        <!-- Match the artwork's native coordinates so moving parts stay aligned as it scales. -->
        <svg class="access-equipment" aria-hidden="true" viewBox="0 0 1536 1024">
          <defs>
            <clipPath id="login-canopy">
              <path d="M158 245 Q224 169 309 174 Q334 174 345 190 Q330 212 212 249 Q174 258 158 245" />
            </clipPath>
            <clipPath id="login-windings">
              <path
                d="M1228 741 Q1233 667 1319 666 L1326 695 Q1252 727 1279 820 L1319 875
                       Q1241 859 1228 813 Q1264 776 1228 741"
              />
            </clipPath>
            <linearGradient id="login-glint" gradientTransform="rotate(20 .5 .5)">
              <stop stop-color="white" stop-opacity="0" />
              <stop offset=".55" stop-color="white" stop-opacity=".85" />
              <stop offset="1" stop-color="white" stop-opacity="0" />
            </linearGradient>
          </defs>
          <g class="flight-trails">
            <path d="M545 156 Q649 128 786 56 M548 173 Q674 130 731 113 M637 308 L788 240" />
            <path d="M550 187 L743 124 M646 296 L769 239" />
          </g>
          <g clip-path="url(#login-canopy)">
            <rect class="canopy-light" x="82" y="163" width="70" height="98" fill="url(#login-glint)" />
          </g>
          <g class="ship-wake">
            <path d="M1512 386 Q1454 376 1426 365 T1362 341 Q1302 346 1230 325 T1048 283 T846 229" />
            <path d="M1499 399 Q1434 397 1380 372 T1240 342 Q1194 352 1110 319 T888 276" />
            <path d="M1450 404 Q1412 396 1372 389 T1284 364 Q1244 360 1168 341 T1010 311 T837 280" />
          </g>
          <g class="tank-drive">
            <path
              d="M43 787 Q54 867 122 885 L269 932 Q342 963 390 819 M465 889 L540 899 Q633 923 655 788"
            />
            @for (
              wheel of [
                [129, 842, 25],
                [162, 852, 30],
                [201, 861, 34],
                [246, 875, 36],
                [294, 884, 39],
              ];
              track $index
            ) {
              <g [attr.transform]="'translate(' + wheel[0] + ' ' + wheel[1] + ') scale(.49 1)'">
                <circle [attr.r]="wheel[2]" pathLength="100" />
              </g>
            }
          </g>
          <g clip-path="url(#login-windings)">
            <rect class="coil-light" x="1216" y="656" width="119" height="228" fill="#ff9b28" />
          </g>
          <g class="motor-shaft" transform="translate(1360 777) scale(.72 1)">
            <circle r="78" pathLength="100" />
            <circle r="54" pathLength="100" />
          </g>
          <g class="motor-shaft" transform="translate(1481 782) scale(.53 1)">
            <circle r="21" pathLength="100" />
          </g>
        </svg>
        <svg class="access-signals" aria-hidden="true" viewBox="0 0 1536 1024">
          <g class="signal-source">
            <circle cx="444" cy="201" r="19" />
            <path pathLength="100" d="M444 201 C530 252 501 325 543 365" />
          </g>
          <g class="signal-source">
            <circle cx="1108" cy="241" r="19" />
            <path pathLength="100" d="M1108 241 C1023 270 1064 318 1017 365" />
          </g>
          <g class="signal-source">
            <circle cx="290" cy="790" r="19" />
            <path pathLength="100" d="M290 790 C413 663 336 548 458 535" />
          </g>
          <g class="signal-source">
            <circle cx="1123" cy="743" r="19" />
            <path pathLength="100" d="M1123 743 C1106 676 1140 603 1078 557" />
          </g>
          <path
            class="signal-history"
            pathLength="100"
            d="M496 592 505 587 514 590 527 581 537 587 548 575 562 586 570 574 579 565
               587 575 596 567 608 581 616 571 622 574 634 560 642 567 654 549 662 561
               672 552 683 564 689 554 695 557 700 549 707 554 716 540 723 549 730 543
               740 550 748 542 754 545 760 539 767 540"
          />
          <circle class="signal-reading" cx="767" cy="540" r="17" />
          <path class="signal-projection" pathLength="100" d="M767 540 C864 526 963 508 1024 458" />
          <circle class="signal-target" cx="1024" cy="458" r="25" />
        </svg>
      </div>
    </div>
    <section class="access-panel" aria-labelledby="access-title">
      <form [formGroup]="form" (ngSubmit)="submit(username, password)">
        <div class="access-heading">
          <div class="access-mark" aria-hidden="true">
            <svg
              width="32"
              height="32"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 32 32"
              stroke-width="1.9"
              stroke-linejoin="round"
            >
              <path d="M16 3 27 7v8c0 6-5 11-11 14C10 26 5 21 5 15V7z" />
              <path d="m11 15 3.5 3.5L21 12" stroke-linecap="round" />
            </svg>
          </div>
          <h1 id="access-title">Sign in</h1>
          <p class="access-intro">Access your maintenance workspace.</p>
        </div>
        @if (session.message()) {
          <div class="notice" role="status">{{ session.message() }}</div>
        }
        <app-problem [problem]="error()" />
        <label for="login-user">Username</label>
        <div class="credential">
          <app-glyph path="M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2" /><input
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
          <app-glyph path="M5 10h14v11H5ZM8 10V6a4 4 0 1 1 8 0v4M12 14v3" />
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
          <app-glyph path="M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 5 2c-1 1-2 1-2 3m0 3h.01" />
          Where do I find my credentials?
        </summary>
        <p>
          Open the local <code>demo-accounts.txt</code> file in the demo folder, or contact the
          administrator who created your account.
        </p>
      </details>
    </section>
    <footer class="access-footer">
      <div role="status">
        @if (refreshing()) {
          Checking services…
        } @else if (health.status(); as state) {
          @if (state.worker !== 'ready') {
            <span class="caution">Worker offline</span>
          } @else if (state.model_status === 'degraded') {
            <span class="caution">Limited service</span>
          }
        } @else {
          <span class="caution">Service status unavailable</span>
        }
      </div>
      <div class="access-status">
        @if (health.status(); as state) {
          <div class="access-feed" role="status" [attr.data-feed]="state.feed">
            <svg aria-hidden="true" viewBox="0 0 94 32" stroke="currentColor" stroke-width="3" stroke-linecap="round">
              <path d="M2 15v2 M17 10v12 M32 14v4 M47 7v18 M62 11v10 M77 9v14 M92 15v2" />
              <path d="M7 14v4 M22 6v20 M37 13v6 M52 2v28 M67 14v4 M82 12v8" />
              <path d="M12 13v6 M27 11v10 M42 10v12 M57 5v22 M72 12v8 M87 14v4" />
            </svg>
            Sensor feed {{ state.feed === 'ready' ? 'active' : state.feed }}
          </div>
        }
        <button
          type="button"
          aria-label="Refresh service status"
          title="Refresh service status"
          (click)="refreshHealth()"
          [disabled]="refreshing()"
        >
          <app-glyph path="M20 11a8 8 0 1 0-2 6M20 4v7h-7" />
        </button>
      </div>
    </footer>
  </div>`,
})
export class LoginPageComponent {
  readonly session = inject(SessionStore);
  readonly error = signal<Problem | null>(null);
  readonly reveal = signal(false);
  readonly caps = signal(false);
  readonly health = inject(HealthStore);
  readonly refreshing = signal(false);

  async refreshHealth() {
    if (this.refreshing()) return;
    this.refreshing.set(true);
    try {
      await this.health.read();
    } catch {
      // HealthStore clears the stale reading and the status line offers a retry.
    } finally {
      this.refreshing.set(false);
    }
  }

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
