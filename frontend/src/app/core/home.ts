import { Session } from './session';

export function workspaceHome(session: Session | null): string {
  if (!session) return '/login';
  if (session.user.must_change_password) return '/account/password';

  const has = (permission: string) => session.permissions.includes(permission);
  if (has('pm.asset.read')) {
    if (session.user.assignments.some((assignment) => assignment.role_code === 'PM_PLANNER'))
      return '/pm/dashboard';
    if (has('pm.alert.manage')) return '/pm/assets';
    if (has('pm.job.execute')) return '/pm/jobs';
    if (session.user.assignments.some((assignment) => assignment.role_code === 'PM_LEADER'))
      return '/pm/readiness';
    return '/pm/alerts';
  }
  if (has('core.user.manage')) return '/admin/users';
  if (has('core.audit.read')) return '/admin/audit';
  if (has('core.config.manage')) return '/admin/settings';
  if (has('pm.master.manage')) return '/admin/master-data';
  if (has('pm.model.read')) return '/pm/models';
  return '/account';
}
