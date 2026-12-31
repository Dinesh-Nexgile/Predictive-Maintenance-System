import {
  ChangeDetectorRef, Component, DestroyRef, ElementRef, inject, output, viewChild,
} from '@angular/core';
import { CdkListbox, CdkOption } from '@angular/cdk/listbox';
import { MatCalendar, MatCalendarHeader } from '@angular/material/datepicker';
import { provideNativeDateAdapter } from '@angular/material/core';
import { GlyphComponent } from '../core/login-machine';

type Field = HTMLInputElement | HTMLSelectElement;

const monthLabel = new Intl.DateTimeFormat('en', { month: 'long', year: 'numeric' });

@Component({
  selector: 'app-calendar-heading',
  imports: [GlyphComponent],
  template: `
    <button type="button" class="period" (click)="currentPeriodClicked()"
      [attr.aria-label]="period + ' · ' + periodButtonLabel">
      <span aria-live="polite">{{ period }}</span>
      <app-glyph path="m6 9 6 6 6-6" />
    </button>
    <button type="button" [attr.aria-label]="prevButtonLabel"
      [disabled]="!previousEnabled()" (click)="previousClicked()">
      <app-glyph path="m15 6-6 6 6 6" />
    </button>
    <button type="button" [attr.aria-label]="nextButtonLabel"
      [disabled]="!nextEnabled()" (click)="nextClicked()">
      <app-glyph path="m9 6 6 6-6 6" />
    </button>
  `,
})
class CalendarHeadingComponent extends MatCalendarHeader<Date> {
  get period() {
    return this.calendar.currentView === 'month' ? monthLabel.format(this.calendar.activeDate) : this.periodButtonText;
  }
}

// Form values are local calendar dates. Never convert a local day through UTC.
function localDate(value: string): Date | null {
  if (!value) return null;
  const [year, month, day] = value.split('T')[0].split('-').map(Number);
  return new Date(year, month - 1, day);
}

function dayString(day: Date) {
  return [day.getFullYear().toString().padStart(4, '0'), (day.getMonth() + 1).toString().padStart(2, '0'),
    day.getDate().toString().padStart(2, '0')].join('-');
}

@Component({
  selector: 'app-field-popup',
  imports: [CdkListbox, CdkOption, MatCalendar],
  providers: [provideNativeDateAdapter()],
  host: {
    popover: 'manual',
    '(keydown)': 'key($event)',
    '(click)': 'confirmCurrent($event)',
    '(window:resize)': 'position()',
  },
  template: `
    @if (select) {
      <div cdkListbox [attr.aria-label]="label" [cdkListboxValue]="selection"
        (cdkListboxValueChange)="choose($event.value[0])" class="field-options">
        @for (option of options; track option) {
          <div [cdkOption]="option" [cdkOptionDisabled]="option.matches(':disabled')"
            [cdkOptionTypeaheadLabel]="option.label">{{ option.label }}</div>
        }
      </div>
    } @else {
      <div class="field-calendar" role="dialog" [attr.aria-label]="label">
        <mat-calendar [headerComponent]="heading" [selected]="day" [startAt]="day" [minDate]="min" [maxDate]="max"
          (selectedChange)="pickDay($event)" />
        @if (timed) {
          <label class="field-time">Time
            <input type="time" required [step]="step" [value]="time"
              (input)="changeTime($event)" (keydown.enter)="apply()" />
          </label>
        }
        <div class="calendar-actions">
          <button type="button" class="quiet" (click)="commit('')">Clear</button>
          <button type="button" [disabled]="!todayAllowed" (click)="pickDay(today)">Today</button>
          @if (timed) {
            <button type="button" class="primary" [disabled]="!canApply()" (click)="apply()">Apply</button>
          }
        </div>
      </div>
    }
  `,
})
export class FieldPopupComponent {
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly change = inject(ChangeDetectorRef);
  private readonly destroy = inject(DestroyRef);
  private readonly calendar = viewChild(MatCalendar<Date>);
  private gap = 6;
  readonly dismiss = output<boolean>();
  readonly heading = CalendarHeadingComponent;
  private field!: Field;
  label = '';
  select?: HTMLSelectElement;
  options: HTMLOptionElement[] = [];
  selection: HTMLOptionElement[] = [];
  readonly today = new Date();
  todayAllowed = true;
  min: Date | null = null;
  max: Date | null = null;
  day: Date | null = null;
  timed = false;
  step = '60';
  time = '';

  open(field: Field) {
    this.field = field;
    this.label = field.getAttribute('aria-label') || field.labels?.[0]?.firstChild?.textContent?.trim() ||
      (field instanceof HTMLSelectElement ? 'Select an option' : 'Choose a date');
    if (field instanceof HTMLSelectElement) {
      this.select = field;
      this.gap = parseFloat(getComputedStyle(field).getPropertyValue('--dropdown-gap')) || 8;
      this.options = Array.from(field.options).filter(option => !option.hidden);
      this.selection = Array.from(field.selectedOptions);
    } else {
      this.timed = field.type === 'datetime-local';
      this.step = field.step || '60';
      this.time = field.value.split('T')[1] || '00:00';
      this.day = localDate(field.value);
      this.min = localDate(field.min);
      this.max = localDate(field.max);
      const today = dayString(this.today);
      this.todayAllowed = (!this.min || today >= dayString(this.min)) && (!this.max || today <= dayString(this.max));
    }
    field.classList.add('picker-open');
    this.change.detectChanges();
    this.host.showPopover();
    this.position();
    if (this.select) {
      const target = this.host.querySelector<HTMLElement>('[aria-selected=true]:not([aria-disabled=true])')
        ?? this.host.querySelector<HTMLElement>('[role=option]:not([aria-disabled=true])')
        ?? this.host.querySelector<HTMLElement>('[role=listbox]');
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: 'nearest' });
    } else this.calendar()?.focusActiveCell();

    const layout = new ResizeObserver(() => this.position());
    layout.observe(field);
    layout.observe(this.host);
    const scroll = (event: Event) => {
      if (event.target instanceof Node && !this.host.contains(event.target)) this.position();
    };
    document.addEventListener('scroll', scroll, true);
    this.destroy.onDestroy(() => {
      document.removeEventListener('scroll', scroll, true);
      layout.disconnect();
      field.classList.remove('picker-open');
      if (this.host.matches(':popover-open')) this.host.hidePopover();
      this.host.remove();
    });
  }

  position() {
    const rect = this.field.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const height = window.innerHeight;
    if (!rect.width || rect.bottom < 0 || rect.top > height) {
      this.dismiss.emit(false);
      return;
    }
    const style = this.host.style;
    if (this.select) style.width = Math.min(width - 16, Math.max(160, rect.width)) + 'px';
    const margin = 8 + this.gap;
    const below = height - rect.bottom - margin;
    const above = rect.top - margin;
    const room = Math.max(above, below);
    // A short screen can still fit a scrollable list without covering the field.
    style.maxHeight = this.select ? `min(17rem, ${Math.min(height - 16, Math.max(Math.floor(room), 58))}px)`
      : (height - 16) + 'px';
    const h = this.host.offsetHeight;
    const w = this.host.offsetWidth;
    let x = Math.max(8, Math.min(rect.left, width - w - 8));
    let y = h <= below ? rect.bottom + this.gap : rect.top - h - this.gap;
    if (h > room) {
      y = Math.max(8, Math.min(height - h - 8, rect.top + (rect.height - h) / 2));
      if (rect.right + w + margin <= width) x = rect.right + this.gap;
      else if (rect.left >= w + margin) x = rect.left - w - this.gap;
      else x = (width - w) / 2;
    }
    style.top = Math.round(y) + 'px';
    style.left = Math.round(x) + 'px';
  }

  // CDK and Material emit changes only for a different selection. Reselecting
  // the current option or day should still close a single-choice picker.
  confirmCurrent(event: Event) {
    if (this.destroy.destroyed || this.timed || !(event.target instanceof Element)) return;
    if (event.target.closest('[role=option][aria-selected=true]:not([aria-disabled=true]), mat-month-view [aria-pressed=true]')) {
      event.preventDefault();
      this.dismiss.emit(true);
    }
  }

  key(event: KeyboardEvent) {
    if (event.key === 'Escape' || (event.altKey && event.key === 'ArrowUp')) {
      event.preventDefault();
      event.stopPropagation();
      this.dismiss.emit(true);
    } else if (event.key === 'Enter' || event.key === ' ') {
      this.confirmCurrent(event);
    } else if (event.key === 'Tab') {
      const stops = this.host.querySelectorAll<HTMLElement>('button:enabled:not([tabindex="-1"]), input:enabled');
      if (this.select || event.target === (event.shiftKey ? stops[0] : stops[stops.length - 1]))
        this.dismiss.emit(true);
    }
  }

  choose(option: HTMLOptionElement | undefined) {
    if (option && this.select && option.closest('select') === this.select && !option.matches(':disabled')) {
      this.commit(option.value);
    } else this.dismiss.emit(true);
  }

  pickDay(day: Date | null) {
    if (!day) return;
    this.day = day;
    if (!this.timed) this.commit(dayString(day));
  }

  changeTime(event: Event) {
    const input = event.target as HTMLInputElement;
    this.time = input.validity.valid ? input.value : '';
  }

  private value() {
    return this.day && this.time ? dayString(this.day) + 'T' + this.time : '';
  }

  canApply() {
    const value = this.value();
    const field = this.field as HTMLInputElement;
    return !!value && (!field.min || value >= field.min) && (!field.max || value <= field.max);
  }

  apply() {
    if (this.canApply()) this.commit(this.value());
  }

  commit(value: string) {
    const field = this.field;
    if (field.isConnected && !field.matches(':disabled, input[readonly]') && field.value !== value) {
      field.value = value;
      field.dispatchEvent(new Event('input', { bubbles: true }));
      field.dispatchEvent(new Event('change', { bubbles: true }));
    }
    this.dismiss.emit(true);
  }
}
