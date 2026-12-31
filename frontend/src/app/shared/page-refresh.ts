import { DOCUMENT } from '@angular/common';
import { Directive, inject } from '@angular/core';

@Directive({
  selector: 'button[appPageRefresh]',
  host: { class: 'page-refresh', '(click)': 'reload()' },
})
export class PageRefreshDirective {
  private readonly document = inject(DOCUMENT);

  reload() {
    const location = this.document.location;
    const url = new URL(location.href);
    if (url.searchParams.has('cursor')) {
      url.searchParams.delete('cursor');
      location.replace(url.href);
      return;
    }
    location.reload();
  }
}
