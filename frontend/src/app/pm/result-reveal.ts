import { afterNextRender, DestroyRef, Directive, ElementRef, inject, signal } from '@angular/core';

@Directive({
  selector: '[appResultReveal]',
  host: { '[class.result-in-view]': 'visible()' },
})
export class ResultRevealDirective {
  protected readonly visible = signal(false);

  constructor() {
    const element = inject(ElementRef<HTMLElement>).nativeElement;
    const owner = inject(DestroyRef);
    afterNextRender(() => {
      if (typeof IntersectionObserver === 'undefined') {
        this.visible.set(true);
        return;
      }
      const observer = new IntersectionObserver(([entry]) => {
        if (!entry?.isIntersecting) return;
        this.visible.set(true);
        observer.disconnect();
      }, { threshold: 0.15 });
      observer.observe(element);
      owner.onDestroy(() => observer.disconnect());
    });
  }
}
