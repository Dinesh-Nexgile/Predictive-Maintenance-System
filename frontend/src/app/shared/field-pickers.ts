import { ComponentRef, Directive, ViewContainerRef, inject } from '@angular/core';
import type { FieldPopupComponent } from './field-popup';

type Field = HTMLSelectElement | HTMLInputElement;

function pickerField(target: EventTarget | null): Field | undefined {
  if (!(target instanceof HTMLElement) || target.matches(':disabled') || target.closest('app-field-popup')) return;
  if (target instanceof HTMLSelectElement && !target.multiple && target.size <= 1) return target;
  if (target instanceof HTMLInputElement && !target.readOnly &&
      (target.type === 'date' || target.type === 'datetime-local')) return target;
  return;
}

// Delegate from the shell so dynamically added form rows and dialogs share the same picker.
// The original controls keep their labels, form bindings, validation and native keyboard editing.
@Directive({
  host: {
    '(document:mousedown)': 'mouseDown($event)',
    '(document:click)': 'click($event)',
    '(document:keydown)': 'key($event)',
    '(document:pointerdown)': 'outside($event)',
    '(document:focusin)': 'outside($event)',
  },
})
export class FieldPickersDirective {
  private readonly views = inject(ViewContainerRef);
  private active?: Field;
  private popup?: ComponentRef<FieldPopupComponent>;

  mouseDown(event: MouseEvent) {
    const field = pickerField(event.target);
    if (event.button === 0 && field instanceof HTMLSelectElement) {
      // The system menu normally opens on mouse down, before click is delivered.
      event.preventDefault();
      field.focus({ preventScroll: true });
    }
  }

  click(event: MouseEvent) {
    const field = pickerField(event.target);
    if (!field || event.defaultPrevented || event.button !== 0) return;
    event.preventDefault();
    this.toggle(field);
  }

  key(event: KeyboardEvent) {
    const field = pickerField(event.target);
    if (!field || event.defaultPrevented || event.ctrlKey || event.metaKey) return;
    if (event.key === ' ' || event.key === 'F4' || (event.altKey && event.key === 'ArrowDown') ||
        (field instanceof HTMLSelectElement && event.key === 'Enter')) {
      event.preventDefault();
      if (!event.repeat) this.toggle(field);
    }
  }

  outside(event: Event) {
    if (!this.active || event.target === this.active ||
        (event.target instanceof Node && this.popup?.location.nativeElement.contains(event.target))) return;
    this.close(false);
  }

  private async toggle(field: Field) {
    const previous = this.active;
    this.close(false);
    if (previous === field) return;
    field.focus({ preventScroll: true });
    this.active = field;
    const { FieldPopupComponent } = await import('./field-popup');
    if (this.active !== field || !field.isConnected || field.matches(':disabled')) return;
    const popup = this.popup = this.views.createComponent(FieldPopupComponent);
    // Keep native modal dialogs and Material focus traps in the same focus scope.
    const scope = field.closest('dialog, mat-dialog-container') ?? document.body;
    scope.appendChild(popup.location.nativeElement);
    popup.instance.dismiss.subscribe(restore => this.close(restore));
    popup.instance.open(field);
  }

  private close(restore: boolean) {
    const field = this.active;
    this.active = undefined;
    this.popup?.destroy();
    this.popup = undefined;
    if (restore && field?.isConnected) field.focus({ preventScroll: true });
  }
}
