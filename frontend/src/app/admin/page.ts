import { DestroyRef, inject, signal } from '@angular/core';
import { AbstractControl } from '@angular/forms';
import { MatDialog } from '@angular/material/dialog';
import { ApiClient, ProblemHandler, Problem } from '../core/api';
import { SessionStore } from '../core/session';
import { LoadState } from '../shared/display';

export abstract class AdminPage<T> {
  readonly session = inject(SessionStore);
  protected readonly api = inject(ApiClient);
  protected readonly errors = inject(ProblemHandler);
  protected readonly dialog = inject(MatDialog);
  readonly result = new LoadState<T>();
  readonly busy = signal(false);
  readonly note = signal('');
  readonly problem = signal<Problem | null>(null);
  private readonly owner = inject(DestroyRef);
  protected constructor(protected readonly permission: string) {}
  protected load(fetch: () => Promise<T>) {
    const epoch = this.session.epoch();
    return this.result.load(
      fetch,
      (e) => this.errors.parse(e),
      () => !this.owner.destroyed && epoch === this.session.epoch() && this.session.can(this.permission),
    );
  }
  protected async submit<R>(perform: () => Promise<R>, form?: AbstractControl) {
    if (this.busy() || this.owner.destroyed || !this.session.can(this.permission)) return;
    this.problem.set(null);
    this.note.set('');
    this.busy.set(true);
    try {
      return await perform();
    } catch (error) {
      this.problem.set(this.errors.show(error, form));
      return;
    } finally {
      this.busy.set(false);
    }
  }
}
