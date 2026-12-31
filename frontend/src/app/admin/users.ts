import { PageRefreshDirective } from '../shared/page-refresh';
import { ChangeDetectorRef, Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators as V } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { firstValueFrom } from 'rxjs';
import { Types } from '../core/session';
import { AdminPage } from './page';
import {
  FieldErrorComponent,
  LoadStateComponent,
  ProblemPanelComponent,
  EmptyStateComponent,
  DataTableComponent,
} from '../shared/display';
import { decide } from '../shared/dialog';

type User = Types['UserView'];
type Page = Types['UserPage'];
type Grant = Types['GrantRole'];
@Component({
  selector: 'app-role-assignment-dialog',
  imports: [ReactiveFormsModule, MatDialogModule, FieldErrorComponent],
  template: ` <form [formGroup]="form" (ngSubmit)="grant()">
    <h2 mat-dialog-title>Grant role</h2>
    <mat-dialog-content>
      <p>Grant access to {{ data.user.username }}. This ends their current sessions.</p>
      <label
        >Role<select formControlName="role_code" required>
          <option value="">Select a role</option>
          @for (option of data.roles; track option.code) {
            <option [value]="option.code">{{ option.name }} · {{ option.code }}</option>
          }
        </select></label
      >
      <app-field-error [control]="form.controls.role_code" />
      @if (role()?.scope_kind === 'asset_group') {
        <label
          >Asset group<select formControlName="asset_group_id" required>
            <option value="">Select a group</option>
            @for (group of data.groups; track group.id) {
              <option [value]="group.id">{{ group.name }}</option>
            }
          </select></label
        >
        <app-field-error [control]="form.controls.asset_group_id" />
      } @else if (role()) {
        <p>This role applies globally.</p>
      }
      @if (duplicate()) {
        <p class="field-error" role="alert">This assignment already exists.</p>
      }
    </mat-dialog-content>
    <mat-dialog-actions
      ><button type="button" mat-dialog-close>Cancel</button
      ><button type="submit" class="primary">Grant role</button></mat-dialog-actions
    >
  </form>`,
})
export class RoleAssignmentDialogComponent {
  readonly data = inject<{ user: User; roles: Page['roles']; groups: Page['groups'] }>(MAT_DIALOG_DATA);
  private readonly dialog = inject(MatDialogRef<RoleAssignmentDialogComponent, Grant>);
  readonly form = inject(FormBuilder).nonNullable.group({
    role_code: ['', V.required],
    asset_group_id: [''],
  });
  constructor() {
    const view = inject(ChangeDetectorRef);
    this.form.events.pipe(takeUntilDestroyed()).subscribe(() => view.markForCheck());
  }
  role() {
    return this.data.roles.find((r) => r.code === this.form.controls.role_code.value);
  }
  assignment(): Grant {
    return {
      role_code: this.form.controls.role_code.value,
      asset_group_id:
        this.role()?.scope_kind === 'asset_group' ? this.form.controls.asset_group_id.value : null,
    };
  }
  duplicate() {
    const item = this.assignment();
    return this.data.user.assignments.some(
      (a) => a.role_code === item.role_code && a.asset_group_id === item.asset_group_id,
    );
  }
  grant() {
    if (this.form.invalid || this.duplicate()) {
      this.form.markAllAsTouched();
      return;
    }
    this.dialog.close(this.assignment());
  }
}

@Component({
  selector: 'app-users',
  imports: [
    PageRefreshDirective,
    ReactiveFormsModule,
    FieldErrorComponent,
    LoadStateComponent,
    ProblemPanelComponent,
    EmptyStateComponent,
    DataTableComponent,
  ],
  template: `
    <header class="page-header">
      <div class="page-header-heading">
        <p class="eyebrow">Administration</p>
        <h1>Users & roles</h1>
      </div>
      <div class="page-header-actions">
        <button class="primary" (click)="startCreate()" [disabled]="!result.data() || busy()">
          New user
        </button>
        <button type="button" appPageRefresh [disabled]="busy()">Refresh</button>
      </div>
    </header>
    <app-load-state [state]="result" />
    @if (note()) {
      <p class="notice" role="status">{{ note() }}</p>
    }
    <app-problem [problem]="problem()" />
    @if (result.data(); as page) {
      @if (creating()) {
        <form class="panel" [formGroup]="create" (ngSubmit)="add()">
          <h2>Create account</h2>
          <div class="columns">
            <div>
              <label
                >Username<input formControlName="username" maxlength="80" required autocomplete="off"
              /></label>
              <app-field-error
                [control]="create.controls.username"
                message="Use letters, numbers, underscores, dots or hyphens."
              />
            </div>
            <div>
              <label>Display name<input formControlName="display_name" maxlength="120" required /></label>
              <app-field-error [control]="create.controls.display_name" message="Enter a name." />
            </div>
          </div>
          <label
            >Temporary password<input
              formControlName="password"
              type="password"
              required
              maxlength="512"
              autocomplete="new-password"
          /></label>
          <app-field-error [control]="create.controls.password" message="Enter at least 10 characters." />
          <label
            ><input type="checkbox" formControlName="must_change_password" /> Require password change on next
            sign-in</label
          >
          <div class="actions">
            <button type="submit" class="primary" [disabled]="busy()">Create account</button
            ><button type="button" (click)="close()" [disabled]="busy()">Cancel</button>
          </div>
        </form>
      }
      @if (selected(); as user) {
        <section class="panel">
          <div class="line">
            <h2>{{ user.username }}</h2>
            <button class="quiet" (click)="close()" [disabled]="busy()">Close editor</button>
          </div>
          @if (changes().length) {
            <div class="warning" role="alert">
              <h3>Review account changes</h3>
              @for (change of changes(); track change) {
                <p>{{ change }}</p>
              }
              <div class="actions">
                <button type="button" (click)="review()">Keep draft on current version</button>
                <button type="button" (click)="editUser(user)">Use server values</button>
              </div>
            </div>
          }
          <form [formGroup]="edit" (ngSubmit)="save(user)">
            <label>Display name<input formControlName="display_name" maxlength="120" required /></label>
            <app-field-error [control]="edit.controls.display_name" message="Enter a name." />
            <div class="actions">
              <button class="primary" type="submit" [disabled]="busy() || !!changes().length">
                Save name
              </button>
              <button
                type="button"
                class="danger"
                (click)="toggle(user)"
                [disabled]="busy() || !!changes().length"
              >
                {{ user.status === 'active' ? 'Disable account' : 'Enable account' }}
              </button>
            </div>
          </form>
          <hr />
          <h3>Active roles</h3>
          @for (item of user.assignments; track item.id) {
            <div class="line">
              <span>{{ item.role_code }} · {{ groupName(item.asset_group_id) }}</span>
              @if (session.can('core.role.manage')) {
                <button
                  type="button"
                  class="quiet"
                  (click)="revoke(user, item)"
                  [disabled]="busy() || !!changes().length"
                >
                  Revoke
                </button>
              }
            </div>
          } @empty {
            <p>No assigned roles.</p>
          }
          @if (session.can('core.role.manage')) {
            <button type="button" (click)="grant(user, page)" [disabled]="busy() || !!changes().length">
              Grant role
            </button>
          }
        </section>
      }
      <section class="panel">
        <h2>Accounts · {{ page.total }}</h2>
        @if (page.items.length) {
          <app-data-table label="Accounts">
            <table>
              <thead>
                <tr>
                  <th>User</th>
                  <th>Status</th>
                  <th>Roles</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                @for (user of page.items; track user.id) {
                  <tr>
                    <td>
                      <strong>{{ user.display_name }}</strong><small>{{ user.username }}</small>
                    </td>
                    <td>{{ user.status }}</td>
                    <td>{{ user.assignments.length }}</td>
                    <td>
                      <button
                        type="button"
                        [disabled]="busy() || result.loading()"
                        (click)="editUser(user)"
                        [attr.aria-label]="'Manage ' + user.username"
                      >
                        Manage
                      </button>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </app-data-table>
        } @else {
          <app-empty-state title="No users" />
        }
        <div class="actions">
          @if (cursor) {
            <button (click)="refresh('')" [disabled]="busy() || result.loading()">First page</button>
          }
          @if (page.next_cursor) {
            <button (click)="refresh(page.next_cursor)" [disabled]="busy() || result.loading()">
              Next page
            </button>
          }
        </div>
      </section>
    }`,
})
export class UserAdminPageComponent extends AdminPage<Page> {
  readonly creating = signal(false);
  readonly changes = signal<string[]>([]);
  private readonly fb = inject(FormBuilder).nonNullable;
  private name() {
    return this.fb.control('', [V.required, V.pattern(/\S/)]);
  }
  readonly edit = this.fb.group({ display_name: this.name() });
  readonly create = this.fb.group({
    username: ['', [V.required, V.pattern(/^[a-zA-Z0-9._-]+$/)]],
    display_name: this.name(),
    password: ['', [V.required, V.minLength(10)]],
    must_change_password: true,
  });
  readonly selected = signal<User | null>(null);
  cursor = '';
  constructor() {
    super('core.user.manage');
    const draft = this.session.recover(this.permission);
    if (draft?.['mode'] === 'create') {
      this.creating.set(true);
      this.create.patchValue({ username: draft['username'], display_name: draft['name'] });
    }
    this.create.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => {
      if (!this.creating()) return;
      const { username, display_name } = this.create.getRawValue();
      this.session.remember(this.permission, { mode: 'create', username, name: display_name });
    });
    this.edit.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => {
      const user = this.selected();
      if (!user || !this.edit.dirty) return;
      this.session.remember(this.permission, {
        mode: 'edit',
        id: user.id,
        cursor: this.cursor,
        name: this.edit.controls.display_name.value,
        version: String(user.version),
      });
    });
    void this.refresh(draft?.['cursor'] || '').then(() => {
      if (draft?.['mode'] === 'edit') {
        const user = this.result.data()?.items.find((row) => row.id === draft['id']);
        if (user) {
          this.editUser(user);
          this.edit.markAsDirty();
          this.edit.patchValue({ display_name: draft['name'] });
          if (user.version !== Number(draft['version']))
            this.changes.set(['The account changed. Current name · ' + user.display_name]);
        }
      }
    });
  }
  groupName(id: string | null) {
    return id === null
      ? 'Global'
      : this.result.data()?.groups.find((g) => g.id === id)?.name || 'Unspecified';
  }
  async refresh(cursor = this.cursor) {
    if (!(await this.load(() => this.api.get('/api/v1/admin/users', { query: cursor ? { cursor } : {} }))))
      return;
    this.cursor = cursor;
    const page = this.result.data()!;
    this.result.partial.set(!!page.next_cursor);
    const old = this.selected();
    if (old) {
      const current = page.items.find((u) => u.id === old.id);
      if (!current) {
        this.close();
        this.note.set('The selected account is no longer on this page.');
      } else if (old.version !== current.version) {
        this.selected.set(current);
        const changes = [
          'Display name · ' + old.display_name + ' → ' + current.display_name,
          'Status · ' + old.status + ' → ' + current.status,
        ];
        if (JSON.stringify(old.assignments) !== JSON.stringify(current.assignments))
          changes.push('Assigned roles changed. Review active roles.');
        this.changes.set(changes);
      }
    }
  }
  review() {
    this.changes.set([]);
    this.problem.set(null);
  }
  close() {
    this.creating.set(false);
    this.selected.set(null);
    this.review();
    this.create.reset();
    this.edit.reset();
    this.session.forget(this.permission);
    this.note.set('');
  }
  startCreate() {
    this.close();
    this.creating.set(true);
  }
  editUser(user: User) {
    this.close();
    this.selected.set(user);
    this.edit.reset({ display_name: user.display_name });
  }
  async add() {
    if (this.create.invalid) {
      this.create.markAllAsTouched();
      return;
    }
    const body = this.create.getRawValue();
    const added = await this.submit(() => this.api.post('/api/v1/admin/users', body), this.create);
    if (added) {
      this.close();
      await this.refresh('');
      this.note.set('Created ' + added.username + '. Grant a role to provide access.');
    }
  }
  async save(user: User) {
    if (this.edit.invalid || this.changes().length) {
      this.edit.markAllAsTouched();
      return;
    }
    const body = this.edit.getRawValue();
    const updated = await this.submit(
      () => this.api.patch('/api/v1/admin/users/{id}', body, { id: user.id, version: user.version }),
      this.edit,
    );
    await this.finish(updated, true);
  }
  async toggle(user: User) {
    const disable = user.status === 'active';
    const action = disable ? 'Disable account' : 'Enable account';
    if (
      !(await decide(this.dialog, {
        action,
        summary:
          user.username +
          (disable ? ' will lose access and all active sessions.' : ' will be able to sign in.'),
      }))
    )
      return;
    const updated = await this.submit(() =>
      this.api.patch(
        '/api/v1/admin/users/{id}',
        { status: disable ? 'disabled' : 'active' },
        { id: user.id, version: user.version },
      ),
    );
    await this.finish(updated);
  }
  async grant(user: User, page: Page) {
    const body: Grant | undefined = await firstValueFrom(
      this.dialog
        .open(RoleAssignmentDialogComponent, {
          width: '480px',
          data: { user, roles: page.roles, groups: page.groups },
        })
        .afterClosed(),
    );
    if (!body) return;
    const updated = await this.submit(() =>
      this.api.post('/api/v1/admin/users/{id}/role-assignments', body, {
        id: user.id,
        version: user.version,
      }),
    );
    await this.finish(updated);
  }
  async revoke(user: User, item: Types['AssignmentView']) {
    const reason = await decide(this.dialog, {
      action: 'Revoke role',
      reason: true,
      summary:
        'Remove ' +
        item.role_code +
        ' (' +
        this.groupName(item.asset_group_id) +
        ') from ' +
        user.username +
        ' and end their sessions.',
    });
    if (typeof reason !== 'string') return;
    const updated = await this.submit(() =>
      this.api.post(
        '/api/v1/admin/role-assignments/{id}/revoke',
        { reason },
        { id: item.id, version: user.version },
      ),
    );
    await this.finish(updated);
  }
  private async finish(user?: User, nameSaved = false) {
    if (!user) {
      if (this.problem()?.code === 'VERSION_CONFLICT') await this.refresh();
      return;
    }
    this.selected.set(user);
    if (nameSaved) {
      this.edit.reset({ display_name: user.display_name });
      this.session.forget(this.permission);
    }
    this.note.set('Changes saved for ' + user.username + '.');
    await this.refresh();
  }
}
