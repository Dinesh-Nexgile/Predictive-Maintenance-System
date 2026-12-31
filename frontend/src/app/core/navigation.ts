import type { Session } from './session';

const featureLinks = [
  {
    path: '/pm/live',
    section: 'Operations',
    label: 'Live monitoring',
    permission: 'pm.asset.read',
    icon: 'M2 13h5l3-9 4 16 3-7h5M3 5v3m18 8v3',
  },
  {
    path: '/pm/dashboard',
    section: 'Operations',
    label: 'Dashboard',
    permission: 'pm.asset.read',
    icon: 'M3 3h18v18H3zM7 16v-4m5 4V8m5 8v-6',
  },
  {
    path: '/pm/categories',
    section: 'Operations',
    label: 'Categories',
    permission: 'pm.asset.read',
    icon: 'M3 3h8v8H3zM13 3h8v5h-8zM13 10h8v11h-8zM3 13h8v8H3z',
  },
  {
    path: '/pm/assets',
    section: 'Operations',
    label: 'Equipment',
    permission: 'pm.asset.read',
    icon: 'M4 3h16v18H4zM7 8h3l2-3 2 6 1-3h2M7 15h10m-10 3h6',
  },
  {
    path: '/pm/alerts',
    section: 'Operations',
    label: 'Alerts',
    permission: 'pm.asset.read',
    icon: 'M5 16h14l-1-3V9a6 6 0 0 0-12 0v4zM10 20q2 2 4 0M12 7v3m0 3v.1',
  },
  {
    path: '/pm/schedule',
    section: 'Planning',
    label: 'Schedule',
    permission: 'pm.asset.read',
    icon: 'M3 5h18v16H3zM3 10h18M7 3v4m10-4v4M7 14h3m3 3h3',
  },
  {
    path: '/pm/planning-inputs',
    section: 'Planning',
    label: 'Planning inputs',
    permission: 'pm.planning.manage',
    icon: 'M3 5h18v16H3zM3 10h18M7 3v4m10-4v4M12 13v5m-2.5-2.5h5',
  },
  {
    path: '/pm/jobs',
    section: 'Operations',
    label: 'My jobs',
    permission: 'pm.asset.read',
    icon: 'M8 4H4v17h16V4h-4M8 2h8v5H8zM8 14l3 3 5-6',
  },
  {
    path: '/pm/readiness',
    section: 'Operations',
    label: 'Readiness',
    permission: 'pm.asset.read',
    icon: 'M3 18a10 10 0 1 1 18 0zM12 15l4-6M6 12h1m5-6v1m6 5h1',
  },
  {
    path: '/pm/costs',
    section: 'Planning',
    label: 'Cost impact',
    permission: 'pm.asset.read',
    icon: 'M6 4h12M6 8h12M8 4h2a4 4 0 0 1 0 8H7l8 8',
  },
  {
    path: '/pm/decisions',
    section: 'Analysis',
    label: 'Decision history',
    permission: 'pm.history.read',
    icon: 'M3 10a9 9 0 1 1 1 7M3 5v5h5M12 7v5l3 2',
  },
  {
    path: '/pm/what-if',
    section: 'Planning',
    label: 'What-if planning',
    permission: 'pm.plan.edit',
    icon: 'M4 5h4v4H4zM8 7h5m0 0v11h4M13 7h4m1-2h3v4h-3zm0 11h3v4h-3z',
  },
  {
    path: '/pm/resources',
    section: 'Planning',
    label: 'Resources',
    permission: 'pm.asset.read',
    icon: 'M3 3h18v18H3zM3 10h18M10 10v11M7 6h3',
  },
  {
    path: '/pm/recurring',
    section: 'Analysis',
    label: 'Recurring issues',
    permission: 'pm.asset.read',
    icon: 'M5 6a9 9 0 0 1 16 5M3 13a9 9 0 0 0 16 5M5 2v5h5m9 15v-5h-5',
  },
  {
    path: '/pm/forecast-review',
    section: 'Analysis',
    label: 'Forecast review',
    permission: 'pm.asset.read',
    icon: 'M3 4v16h18M6 13l5-6 4 4 6-7M13 16l2 2 6-6',
  },
  {
    path: '/pm/continuity',
    section: 'Operations',
    label: 'Continuity',
    permission: 'pm.asset.read',
    icon: 'M3 12h4l3-8 4 16 3-8h4',
  },
  {
    path: '/pm/playback',
    section: 'Demo',
    label: 'Playback',
    permission: 'pm.feed.control',
    icon: 'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M10 8l6 4-6 4z',
  },
  {
    path: '/pm/models',
    section: 'Analysis',
    label: 'Models',
    permission: 'pm.model.read',
    icon: 'M3 19h18M5 16V9h3v7zM11 16V4h3v12zM17 16v-5h3v5z',
  },
  {
    path: '/admin/master-data',
    section: 'Administration',
    label: 'Master data',
    permission: 'pm.master.manage',
    icon: 'M3 6q9-6 18 0v12q-9 6-18 0zM3 6q9 6 18 0M3 12q9 6 18 0',
  },
  {
    path: '/admin/users',
    section: 'Administration',
    label: 'Users & roles',
    permission: 'core.user.manage',
    icon: 'M8 13a4 4 0 1 0 0-8a4 4 0 1 0 0 8M1 21q1-6 7-6t7 6m0-16a4 4 0 0 1 0 8m2 2q5 1 6 6',
  },
  {
    path: '/admin/settings',
    section: 'Administration',
    label: 'Settings',
    permission: 'core.config.manage',
    icon: 'M3 6h7m4 0h7M3 12h12m4 0h2M3 18h3m4 0h11M10 4v4M15 10v4M6 16v4',
  },
  {
    path: '/admin/audit',
    section: 'Administration',
    label: 'Audit trail',
    permission: 'core.audit.read',
    icon: 'M5 2h14v20H5ZM8 7h8M8 12h8M8 17h5',
  },
];

const roleMenus = new Map<string, readonly string[]>([
  ['PM_TECHNICIAN', [
    '/pm/jobs', '/pm/assets', '/pm/schedule',
  ]],
  ['PM_PLANNER', [
    '/pm/dashboard', '/pm/live', '/pm/categories', '/pm/alerts', '/pm/assets', '/pm/readiness', '/pm/continuity',
    '/pm/schedule', '/pm/planning-inputs', '/pm/resources', '/pm/what-if', '/pm/costs',
    '/pm/decisions', '/pm/recurring', '/pm/forecast-review', '/pm/models', '/pm/playback',
  ]],
  ['PM_LEADER', [
    '/pm/readiness', '/pm/live', '/pm/assets', '/pm/alerts', '/pm/schedule', '/pm/costs', '/pm/recurring',
  ]],
  ['PM_REVIEWER', [
    '/pm/forecast-review', '/pm/decisions', '/pm/recurring', '/pm/models',
    '/pm/assets', '/pm/live', '/pm/alerts', '/pm/continuity',
  ]],
  ['PLATFORM_ADMIN', [
    '/admin/users', '/admin/settings', '/admin/master-data', '/pm/models',
  ]],
  ['SECURITY_AUDITOR', ['/admin/audit']],
]);

type FeatureLink = (typeof featureLinks)[number];
const linksByPath = new Map(featureLinks.map((link) => [link.path, link]));

export function workspaceSections(session: Session | null) {
  if (!session || session.user.must_change_password) return [];
  const roles = new Set(session.user.assignments.map((assignment) => assignment.role_code));
  const permissions = new Set(session.permissions);
  const paths = new Set([...roleMenus].filter(([role]) => roles.has(role)).flatMap(([, menu]) => menu));
  const groups = new Map<string, FeatureLink[]>();
  for (const path of paths) {
    const link = linksByPath.get(path);
    if (!link || !permissions.has(link.permission)) continue;
    const section = path === '/pm/models' && roles.has('PLATFORM_ADMIN') ? 'Administration' : link.section;
    const group = groups.get(section);
    if (group) group.push(link);
    else groups.set(section, [link]);
  }
  return [...groups].map(([label, links]) => ({ label, links }));
}
