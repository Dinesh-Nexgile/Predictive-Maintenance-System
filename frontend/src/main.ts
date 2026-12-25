import { inject, provideAppInitializer } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { provideRouter, withInMemoryScrolling } from '@angular/router';
import { AuthService, clientHeaders } from './app/core/api';
import { ShellComponent } from './app/core/shell';
import { routes } from './app/routes';

bootstrapApplication(ShellComponent, {
  providers: [
    provideHttpClient(withInterceptors([clientHeaders])),
    provideRouter(routes, withInMemoryScrolling({ scrollPositionRestoration: 'enabled' })),
    provideAppInitializer(() => inject(AuthService).start(location.pathname)),
  ],
}).catch(() => {
  const root = document.querySelector('app-root');
  if (root) root.textContent = 'SYNTHETIC DATA · DEMONSTRATION — Unable to start the local workspace.';
});
