import { inject } from '@angular/core';
import { CanActivateFn, Router, Routes } from '@angular/router';
import { SessionStore } from './core/session';
import { workspaceHome } from './core/home';

export const signedIn: CanActivateFn = (route, state) => {
  const store = inject(SessionStore),
    router = inject(Router);
  if (!store.current()) return router.createUrlTree(['/login']);
  if (store.user()?.must_change_password && state.url !== '/account/password')
    return router.createUrlTree(['/account/password']);
  const permission = route.data['permission'];
  return !permission || store.can(permission) || router.createUrlTree(['/denied']);
};
export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: () => workspaceHome(inject(SessionStore).current()) },
  {
    path: 'login',
    canActivate: [() => {
      const session = inject(SessionStore).current();
      return session ? inject(Router).parseUrl(workspaceHome(session)) : true;
    }],
    loadComponent: () => import('./core/account').then((m) => m.LoginPageComponent),
  },
  {
    path: 'account',
    canActivate: [signedIn],
    loadComponent: () => import('./core/account').then((m) => m.AccountPageComponent),
  },
  {
    path: 'account/password',
    canActivate: [signedIn],
    loadComponent: () => import('./core/account').then((m) => m.PasswordPageComponent),
  },
  { path: 'admin', loadChildren: () => import('./admin/routes').then((m) => m.adminRoutes) },
  { path: 'pm', loadChildren: () => import('./pm/routes').then((m) => m.pmRoutes) },
  {
    path: 'denied',
    canActivate: [signedIn],
    data: { title: 'Access denied', description: 'This account does not have permission to open this page.' },
    loadComponent: () => import('./shared/slot').then((m) => m.SlotComponent),
  },
  {
    path: '**',
    canActivate: [signedIn],
    data: { title: 'Page not found', description: 'Check the address or return to your account.' },
    loadComponent: () => import('./shared/slot').then((m) => m.SlotComponent),
  },
];
