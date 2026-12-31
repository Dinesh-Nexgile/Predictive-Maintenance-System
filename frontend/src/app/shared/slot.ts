import { Component, inject } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { EmptyStateComponent } from './display';

@Component({
  selector: 'app-slot',
  imports: [RouterLink, EmptyStateComponent],
  template: `
    <header class="page-header"><h1>{{ data['title'] }}</h1></header>
    <app-empty-state [title]="data['description'] || 'This feature is not installed.'">
      <a routerLink="/account">Return to my account</a>
    </app-empty-state>`,
})
export class SlotComponent {
  readonly data = inject(ActivatedRoute).snapshot.data;
}
