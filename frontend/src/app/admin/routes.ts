import { Routes } from '@angular/router';
import { signedIn } from '../routes';
export const adminRoutes: Routes = [
  {
    path: 'users',
    data: { permission: 'core.user.manage' },
    canActivate: [signedIn],
    loadComponent: () => import('./users').then((m) => m.UserAdminPageComponent),
  },
  {
    path: 'settings',
    data: { permission: 'core.config.manage' },
    canActivate: [signedIn],
    loadComponent: () => import('./settings').then((m) => m.SettingsPageComponent),
  },
  {
    path: 'audit',
    data: { permission: 'core.audit.read' },
    canActivate: [signedIn],
    loadComponent: () => import('./audit').then((m) => m.AuditPageComponent),
  },
  {
    path: 'master-data',
    data: { title: 'Master data', permission: 'pm.master.manage' },
    canActivate: [signedIn],
    loadComponent: () => import('./master-data').then((m) => m.MasterDataPageComponent),
  },
];
