import { Component, inject } from '@angular/core';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialog, MatDialogRef } from '@angular/material/dialog';
import { FormControl, ReactiveFormsModule, Validators } from '@angular/forms';
import { FieldErrorComponent } from './display';
import { firstValueFrom } from 'rxjs';

export interface Decision {
  action: string;
  summary: string;
  timedSummary?: boolean;
  reason?: boolean;
}
@Component({
  selector: 'app-reason-dialog',
  imports: [MatDialogModule, ReactiveFormsModule, FieldErrorComponent],
  template: ` <form (submit)="$event.preventDefault(); confirm()">
    <h2 mat-dialog-title>{{ data.action }}</h2>
    <mat-dialog-content
      ><p class="summary" [class.time-text]="data.timedSummary">{{ data.summary }}</p>
      @if (data.reason) {
        <label>Reason<textarea rows="3" [formControl]="reason" required maxlength="1000"></textarea></label>
        <app-field-error [control]="reason" message="Enter a reason." />
      }
    </mat-dialog-content>
    <mat-dialog-actions
      ><button type="button" class="quiet" mat-dialog-close>Cancel</button>
      <button class="primary" type="submit">{{ data.action }}</button></mat-dialog-actions
    >
  </form>`,
})
export class ReasonDialogComponent {
  readonly data = inject<Decision>(MAT_DIALOG_DATA);
  readonly ref = inject(MatDialogRef<ReasonDialogComponent>);
  readonly reason = new FormControl('', {
    nonNullable: true,
    validators: [Validators.required, Validators.pattern(/\S/)],
  });
  confirm() {
    if (this.data.reason && this.reason.invalid) {
      this.reason.markAsTouched();
      return;
    }
    this.ref.close(this.data.reason ? this.reason.value.trim() : true);
  }
}
export function decide(dialog: MatDialog, data: Decision): Promise<string | true | undefined> {
  return firstValueFrom(
    dialog.open(ReasonDialogComponent, { data, width: '460px', autoFocus: 'first-tabbable' }).afterClosed(),
  );
}
