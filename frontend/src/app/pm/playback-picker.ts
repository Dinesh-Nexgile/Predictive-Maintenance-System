import { Component, computed, ElementRef, input, output, signal, viewChildren } from '@angular/core';
import { GlyphComponent } from '../core/login-machine';
import { words } from './assets';

export interface PlaybackPart {
  id: string;
  tag: string;
  name: string;
  condition: string;
  incomplete: boolean;
}

@Component({
  selector: 'app-playback-picker',
  imports: [GlyphComponent],
  templateUrl: './playback-picker.html',
  styleUrl: './playback-picker.css',
})
export class PlaybackPickerComponent {
  readonly parts = input.required<readonly PlaybackPart[]>();
  readonly selectedId = input.required<string>();
  readonly selected = output<string>();
  readonly words = words;
  readonly index = computed(() => this.parts().findIndex(part => part.id === this.selectedId()));
  readonly current = computed(() => this.parts()[this.index()]);
  readonly search = signal('');
  readonly condition = signal('');
  readonly pageSize = 6;
  private readonly page = signal(0);
  private readonly buttons = viewChildren<ElementRef<HTMLButtonElement>>('row');

  readonly conditions = computed(() => {
    const counts = new Map<string, number>();
    for (const part of this.parts()) {
      counts.set(part.condition, (counts.get(part.condition) ?? 0) + 1);
    }
    if (this.condition() && !counts.has(this.condition())) counts.set(this.condition(), 0);
    return [{ key: '', count: this.parts().length },
      ...Array.from(counts, ([key, count]) => ({ key, count }))];
  });

  readonly matches = computed(() => {
    const terms = this.search().trim().toLowerCase().split(/\s+/);
    const condition = this.condition();
    return this.parts().filter(part => {
      if (condition && part.condition !== condition) return false;
      const text = (part.tag + ' ' + part.name).toLowerCase();
      return terms.every(term => text.includes(term));
    });
  });
  readonly start = computed(() => {
    const lastPage = Math.max(0, Math.ceil(this.matches().length / this.pageSize) - 1);
    return Math.min(lastPage, this.page()) * this.pageSize;
  });
  readonly rows = computed(() => this.matches().slice(this.start(), this.start() + this.pageSize));

  step(direction: -1 | 1) {
    const count = this.parts().length;
    if (!count) return;
    const index = this.index();
    const next = index < 0 ? (direction === 1 ? 0 : count - 1) : (index + direction + count) % count;
    this.selected.emit(this.parts()[next].id);
  }

  open(dialog: HTMLDialogElement, search: HTMLInputElement) {
    this.filter('', '');
    this.page.set(Math.floor(Math.max(0, this.index()) / this.pageSize));
    dialog.showModal();
    search.focus();
  }

  filter(text: string, condition: string) {
    this.search.set(text);
    this.condition.set(condition);
    this.page.set(0);
  }

  movePage(direction: -1 | 1) {
    this.page.set(this.start() / this.pageSize + direction);
  }

  focusRow(event: Event, index: number, field: HTMLInputElement) {
    event.preventDefault();
    if (index < 0) field.focus();
    else this.buttons()[index]?.nativeElement.focus();
  }

  choose(dialog: HTMLDialogElement, part: PlaybackPart | undefined) {
    if (!part) return;
    dialog.close();
    this.selected.emit(part.id);
  }
}
