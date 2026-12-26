import {
  HttpClient,
  HttpContext,
  HttpContextToken,
  HttpErrorResponse,
  HttpInterceptorFn,
  HttpResponse,
} from '@angular/common/http';
import { inject, Injectable, signal } from '@angular/core';
import { AbstractControl } from '@angular/forms';
import { firstValueFrom, throwError, tap, filter, catchError, fromEvent, takeUntil } from 'rxjs';
import type { paths } from './contract.generated';
import { SessionStore, Types } from './session';

export interface Problem {
  status: number;
  code: string;
  title: string;
  correlation_id?: string;
  errors?: { field: string; message: string }[];
  retry_after?: number;
  current_version?: number;
}

@Injectable({ providedIn: 'root' })
export class ProblemHandler {
  parse(error: unknown): Problem {
    if (error instanceof HttpErrorResponse) {
      const p = error.error;
      if (p?.code && p.data_origin === 'synthetic') {
        return {
          ...p,
          status: error.status,
          retry_after: Number(error.headers.get('Retry-After')) || p.retry_after,
        };
      }
      return {
        status: error.status,
        code: 'UNAVAILABLE',
        title: 'Cannot reach the local service. Check that the demo is running.',
      };
    }
    return { status: 0, code: 'INTERRUPTED', title: 'Request interrupted. Try again.' };
  }
  show(error: unknown, form?: AbstractControl) {
    const p = this.parse(error);
    for (const { field, message } of p.errors ?? []) {
      const control = form?.get(field) ?? form?.get(field.split('.').at(-1)!);
      control?.setErrors({ server: message });
      control?.markAsTouched();
    }
    return p;
  }
}
const VERSION = new HttpContextToken<number | null>(() => null);
export const COMMAND = new HttpContextToken<string>(() => '');
const BACKGROUND = new HttpContextToken<boolean>(() => false);
export const clientHeaders: HttpInterceptorFn = (request, next) => {
  const session = inject(SessionStore);
  const epoch = session.epoch();
  const authEntry = request.url === '/api/v1/auth/login';
  const mutating = !['GET', 'HEAD', 'OPTIONS'].includes(request.method);
  if (!request.url.startsWith('/api/v1/') && request.url !== '/health')
    return throwError(() => Error('Only local API paths are allowed.'));
  const headers: Record<string, string> = { 'X-Correlation-ID': crypto.randomUUID() };
  if (request.context.get(BACKGROUND)) headers['X-Background-Refresh'] = '1';
  const token = session.current()?.csrf_token;
  if (mutating && token && !authEntry) headers['X-CSRF-Token'] = token;
  const version = request.context.get(VERSION);
  if (version !== null) headers['If-Match'] = '"' + version + '"';
  if (mutating && !authEntry)
    headers['Idempotency-Key'] = request.context.get(COMMAND) || crypto.randomUUID();
  return next(request.clone({ setHeaders: headers })).pipe(
    // A response from a previous sign-in must never replace the current user's state.
    filter(() => session.epoch() === epoch),
    tap((event) => {
      if (
        event instanceof HttpResponse &&
        request.url.startsWith('/api/v1/') &&
        !request.context.get(BACKGROUND) &&
        !authEntry &&
        session.current()
      )
        session.touch();
    }),
    catchError((error) => {
      if (session.epoch() === epoch && session.current() && !authEntry) {
        if (error.status === 401) session.end('expired', 'Your session ended. Sign in to continue.');
        else if (
          error.status === 403 &&
          error.error?.code !== 'NOT_ASSIGNED' &&
          !(request.url === '/api/v1/auth/password' && error.error?.code === 'PERMISSION_DENIED')
        )
          session.end(
            'expired',
            error.error?.code === 'CSRF_FAILED'
              ? 'Session verification failed. Sign in to continue.'
              : 'Access changed. Sign in to check your permissions.',
          );
      }
      return throwError(() => error);
    }),
  );
};

type Routes<M extends string> = {
  [P in keyof paths]: M extends keyof paths[P] ? (NonNullable<paths[P][M]> extends never ? never : P) : never;
}[keyof paths];
type Params = {
  version?: number;
  key?: string;
  id?: string;
  query?: Record<string, string>;
  background?: boolean;
  signal?: AbortSignal;
};
type Result<T> = T extends { responses: infer R }
  ? R[keyof R & (200 | 201 | 202)] extends { content: { 'application/json': infer D } }
    ? D
    : never
  : never;
type Body<T> = T extends { requestBody: { content: { 'application/json': infer B } } } ? B : undefined;

@Injectable({ providedIn: 'root' })
export class ApiClient {
  private readonly http = inject(HttpClient);
  private send<T>(method: string, route: string, params: Params, body?: unknown) {
    const context = new HttpContext();
    if (params.version !== undefined) context.set(VERSION, params.version);
    if (params.key) context.set(COMMAND, params.key);
    if (params.background) context.set(BACKGROUND, true);
    const path = route.replace(/\{\w+\}/g, () => encodeURIComponent(params.id ?? ''));
    params.signal?.throwIfAborted();
    const call = this.http.request<T>(method, path, { params: params.query, context, body });
    return firstValueFrom(params.signal ? call.pipe(takeUntil(fromEvent(params.signal, 'abort'))) : call);
  }
  get<P extends Routes<'get'>>(route: P, params: Params = {}) {
    return this.send<Result<paths[P]['get']>>('GET', route, params);
  }
  post<P extends Routes<'post'>>(route: P, body: Body<paths[P]['post']>, params: Params = {}) {
    return this.send<Result<paths[P]['post']>>('POST', route, params, body);
  }
  patch<P extends Routes<'patch'>>(route: P, body: Body<paths[P]['patch']>, params: Params = {}) {
    return this.send<Result<paths[P]['patch']>>('PATCH', route, params, body);
  }
  put<P extends Routes<'put'>>(route: P, body: Body<paths[P]['put']>, params: Params = {}) {
    return this.send<Result<paths[P]['put']>>('PUT', route, params, body);
  }
}

@Injectable({ providedIn: 'root' })
export class HealthStore {
  readonly status = signal<Types['Health'] | null>(null);
  readonly failed = signal(false);
  private readonly api = inject(ApiClient);
  async read() {
    try {
      this.status.set(await this.api.get('/health'));
      this.failed.set(false);
    } catch (error) {
      this.status.set(null);
      this.failed.set(true);
      throw error;
    }
  }
}

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly health = inject(HealthStore);
  private readonly api = inject(ApiClient);
  private readonly session = inject(SessionStore);
  private readonly errors = inject(ProblemHandler);
  async start(path: string) {
    // Cold sign-in must not create an authorization denial for an anonymous browser.
    if (path !== '/' && path !== '/login') return this.refresh();
    try {
      await this.health.read();
      this.session.end('anonymous');
    } catch (error) {
      this.session.end('anonymous', this.errors.parse(error).title);
    }
  }
  async signIn(body: Types['Login']) {
    this.session.phase.set('authenticating');
    try {
      this.session.accept(await this.api.post('/api/v1/auth/login', body), true);
    } catch (error) {
      this.session.phase.set('anonymous');
      throw error;
    }
  }
  async refresh() {
    const epoch = this.session.epoch();
    try {
      this.session.accept(await this.api.get('/api/v1/auth/me'));
    } catch (error) {
      if (epoch !== this.session.epoch()) return;
      const p = this.errors.parse(error);
      if (!this.session.current()) this.session.end('anonymous', p.status === 401 ? '' : p.title);
      else this.session.message.set(p.title);
    }
  }
  async signOut() {
    const session = this.session.current();
    try {
      await this.api.post('/api/v1/auth/logout', undefined);
      this.session.end('anonymous', 'Signed out.', true);
    } catch {
      // A lost response cannot prove server-side revocation. Erase local authority
      // without claiming success or clearing a newer account that won the race.
      if (this.session.current() && session?.csrf_token !== this.session.current()?.csrf_token) return;
      this.session.end(
        'anonymous',
        'Local access cleared. The service could not confirm sign-out. Close this browser profile before leaving the device.',
        true,
      );
    }
  }
}
