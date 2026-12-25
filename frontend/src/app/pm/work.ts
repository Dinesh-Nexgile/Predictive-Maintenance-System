import { Component, computed, DestroyRef, ElementRef, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { AbstractControl, FormBuilder, FormGroup, Validators } from '@angular/forms';
import { MatDialog, MatDialogRef } from '@angular/material/dialog';
import { ActivatedRoute, Router } from '@angular/router';
import { Problem, ProblemHandler } from '../core/api';
import { SessionStore } from '../core/session';
import { LoadStateComponent, ProblemPanelComponent } from '../shared/display';
import { compact, ScopedQuery } from './assets';
import { FeedFeedbackComponent, FeedService } from './feed';
import { PmUpdateService, Subscription } from './updates';

export const live = [FeedService, PmUpdateService];

export interface ReadOptions {
  signal: AbortSignal;
  background: boolean;
}
export function granted(session: SessionStore, permission: string, group: string) {
  return session.can(permission) && !!session.current()?.scopes[permission]?.includes(group);
}

export function siteInput(value: string | null | undefined) {
  return value ? new Date(Date.parse(value) + 330 * 60000).toISOString().slice(0, 19) : '';
}
export function toInstant(value: string) {
  return new Date(value + '+05:30').toISOString();
}
export function siteTime(control: AbstractControl) {
  const value = control.value;
  return value &&
    (!/^\d{4}-/.test(value) ||
      !Number.isFinite(Date.parse(value + '+05:30')) ||
      !siteInput(toInstant(value)).startsWith(value))
    ? { date: true }
    : null;
}
export const required = [Validators.required, Validators.pattern(/\S/)];
export interface Page<T> {
  items: T[];
  total: number;
  next_cursor: string | null;
}
export async function collect<T>(load: (query: Record<string, string>) => Promise<Page<T>>) {
  const items: T[] = [];
  let cursor: string | null = null;
  do {
    const page: Page<T> = await load({ limit: '200', ...(cursor ? { cursor } : {}) });
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}

// A route owns its subscription. Its dialog reads the same query, so a poll
// can update a comparison without changing the version the user has seen.
export class WorkPage<T> {
  readonly session = inject(SessionStore);
  readonly dialog = inject(MatDialog);
  readonly route = inject(ActivatedRoute);
  readonly router = inject(Router);
  readonly updates = inject(PmUpdateService);
  readonly state = new ScopedQuery<T>();
  readonly data = this.state.data;
  readonly ready = computed(() => !!this.data() && !this.state.problem());
  readonly notice = signal('');
  readonly formBuilder = inject(FormBuilder).nonNullable;
  readonly owner = inject(DestroyRef);
  private fetch!: (options: ReadOptions) => Promise<T>;
  watch(topics: string[], fetch: (options: ReadOptions) => Promise<T>, visible?: Subscription['visible']) {
    this.fetch = fetch;
    this.updates.subscribe({
      topics,
      visible,
      refetch: () => this.refresh(true),
      clear: () => {
        this.state.clear();
        // A route can finish tearing down after the next editor has opened.
        // Material handles navigation and the shell handles session expiry.
        if (!this.owner.destroyed && !this.session.can('pm.asset.read')) this.dialog.closeAll();
      },
    });
  }
  routeChanged(read: () => void) {
    this.route.url.pipe(takeUntilDestroyed(this.owner)).subscribe(() => {
      this.state.clear();
      this.notice.set('');
      read();
      void this.refresh();
    });
  }
  refresh(background = false) {
    return this.state.read((signal) => this.fetch({ signal, background }));
  }
  can(permission: string, group: string) {
    return this.ready() && granted(this.session, permission, group);
  }
}

@Component({
  selector: 'app-work-status',
  imports: [FeedFeedbackComponent, LoadStateComponent],
  template: `<app-feed-feedback /><app-load-state [state]="page().state" />
    @if (page().notice()) {
      <p class="notice" role="status">{{ page().notice() }}</p>
    }`,
})
export class WorkStatusComponent {
  readonly page = input.required<Pick<WorkPage<unknown>, 'state' | 'notice'>>();
}

export class Queue<T> extends WorkPage<Page<T>> {
  private activeFilters!: FormGroup;
  query: Record<string, string> = {};
  start(
    filters: FormGroup,
    topics: string[],
    fetch: (query: Record<string, string>, options: ReadOptions) => Promise<Page<T>>,
  ) {
    this.activeFilters = filters;
    this.watch(topics, (options) => fetch(this.query, options));
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.owner)).subscribe((params) => {
      this.state.clear();
      filters.reset();
      for (const key of Object.keys(filters.controls))
        if (params.has(key)) filters.get(key)?.setValue(params.get(key));
      this.query = compact({ ...filters.getRawValue(), cursor: params.get('cursor') ?? '' });
      void this.refresh();
    });
  }
  apply(cursor = '') {
    const values = compact(this.activeFilters.getRawValue());
    const active = { ...this.query };
    delete active['cursor'];
    // A page cursor is valid only for the applied filter set.
    if (JSON.stringify(values) !== JSON.stringify(active)) cursor = '';
    const queryParams = compact({ ...values, cursor });
    if (JSON.stringify(queryParams) === JSON.stringify(this.query)) void this.refresh();
    else void this.router.navigate([], { relativeTo: this.route, queryParams });
  }
}

export interface EditTarget {
  permission: string;
  draftId: string;
  available: () => boolean;
  version: () => string | number | undefined;
  refresh: () => Promise<boolean>;
}

// Backdrop and Escape dismiss only idle editors. A retry of the same command
// after a dropped response keeps its key. A changed command gets a fresh key.
export class WorkEditor {
  readonly session = inject(SessionStore);
  readonly dialogRef = inject(MatDialogRef);
  readonly fb = inject(FormBuilder).nonNullable;
  readonly errors = inject(ProblemHandler);
  readonly owner = inject(DestroyRef);
  readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly problem = signal<Problem | null>(null);
  readonly busy = signal(false);
  readonly restored = signal(false);
  readonly baseline = signal<string | number | undefined>(undefined);
  readonly conflict = signal(false);
  readonly changed = computed(() => this.conflict() || this.baseline() !== this.target.version());
  readonly blocked = computed(() => this.busy() || this.changed() || !this.target.available());
  target!: EditTarget;
  private controls!: AbstractControl;
  private retry?: { body: string; key: string };
  track(target: EditTarget, form: AbstractControl) {
    this.controls = form;
    this.target = target;
    this.baseline.set(target.version());
    const draft = this.session.recover(target.permission);
    if (draft?.['work'] === target.draftId) {
      this.baseline.set(JSON.parse(draft['version']));
      form.patchValue(JSON.parse(draft['fields']));
      this.restored.set(true);
    }
    form.valueChanges.pipe(takeUntilDestroyed(this.owner)).subscribe(() => this.remember());
    this.dialogRef
      .beforeClosed()
      .pipe(takeUntilDestroyed(this.owner))
      .subscribe(() => {
        if (this.session.current() && this.session.recover(target.permission)?.['work'] === target.draftId)
          this.session.forget(target.permission);
      });
  }
  private remember() {
    this.session.remember(this.target.permission, {
      work: this.target.draftId,
      fields: JSON.stringify(this.controls.getRawValue()),
      version: JSON.stringify(this.baseline() ?? null),
    });
  }
  review() {
    if (!this.target.available()) return;
    this.baseline.set(this.target.version());
    this.problem.set(null);
    this.conflict.set(false);
    this.remember();
    this.host.nativeElement.querySelector<HTMLElement>('input, select, textarea')?.focus();
  }
  valid() {
    this.controls.markAllAsTouched();
    if (this.controls.invalid)
      this.host.nativeElement
        .querySelector<HTMLElement>('input.ng-invalid, select.ng-invalid, textarea.ng-invalid')
        ?.focus();
    return !this.blocked() && this.controls.valid;
  }
  async commit(payload: unknown, write: (key: string) => Promise<unknown>) {
    if (!this.valid()) return;
    const body = JSON.stringify([this.baseline(), payload]);
    if (this.retry?.body !== body) this.retry = { body, key: crypto.randomUUID() };
    this.busy.set(true);
    this.dialogRef.disableClose = true;
    this.problem.set(null);
    try {
      const saved = await write(this.retry.key);
      if (!this.owner.destroyed) this.dialogRef.close(saved ?? true);
    } catch (error) {
      if (this.owner.destroyed) return;
      const problem = this.errors.show(error, this.controls);
      this.problem.set(problem);
      if (problem.status === 409 || problem.code === 'NOT_ASSIGNED') {
        this.conflict.set(true);
        await this.target.refresh();
      }
      this.host.nativeElement.querySelector('mat-dialog-content')?.scrollTo?.(0, 0);
    } finally {
      this.busy.set(false);
      this.dialogRef.disableClose = false;
    }
  }
}

@Component({
  selector: 'app-edit-status',
  imports: [ProblemPanelComponent],
  template: `
    @if (editor().restored()) {
      <p class="notice" role="status">Draft restored. Check your entries before saving.</p>
    }
    <app-problem [problem]="editor().problem()" />
    @if (!editor().target.available()) {
      <p class="warning" role="alert">
        This action is unavailable. Refresh to check access and current status.
      </p>
      <button type="button" (click)="editor().target.refresh()">Refresh record</button>
    } @else if (editor().changed()) {
      <div class="warning" role="alert">
        The record changed. Your entries are preserved.
        <ng-content />
        @if (reviewable()) {
          <button type="button" (click)="editor().review()">I reviewed the changes</button>
        }
      </div>
    }
  `,
})
export class EditStatusComponent {
  readonly editor = input.required<WorkEditor>();
  readonly reviewable = input(true);
}
