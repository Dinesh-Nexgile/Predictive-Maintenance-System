import { Routes } from '@angular/router';
import { signedIn } from '../routes';
// Feature owners replace only the loader for their page when the service is available.
export const pmRoutes: Routes = [
  ['assets', 'Equipment'],
  ['assets/:aid', 'Equipment details'],
  ['alerts', 'Alerts'],
  ['alerts/:id', 'Alert details'],
  ['schedule', 'Schedule'],
  ['planning-inputs', 'Planning inputs', 'pm.planning.manage'],
  ['jobs', 'My jobs'],
  ['jobs/:jid', 'Job details'],
  ['readiness', 'Readiness'],
  ['costs', 'Cost impact'],
  ['what-if', 'What-if planning', 'pm.plan.edit'],
  ['recurring', 'Recurring issues'],
  ['recurring/:id', 'Shared finding'],
  ['resources', 'Resources'],
  ['forecast-review', 'Forecast review'],
  ['continuity', 'Continuity'],
  ['models', 'Models', 'pm.model.read'],
  ['history', 'Decision history', 'pm.history.read'],
].map(([path, title, permission = 'pm.asset.read']) => ({
  path,
  data: { title, permission },
  canActivate: [signedIn],
  loadComponent:
    path === 'assets'
      ? () => import('./asset-list').then((m) => m.AssetListPageComponent)
      : path === 'assets/:aid'
        ? () => import('./asset-detail').then((m) => m.AssetDetailPageComponent)
        : path === 'models'
          ? () => import('./models').then((m) => m.ModelPageComponent)
          : () => import('../shared/slot').then((m) => m.SlotComponent),
}));
