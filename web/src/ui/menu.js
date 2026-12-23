// The sidebar's items (ADR-0063): one list for the sidebar and for the page where the company hides what it does not
// use. ``can``: one of these permissions; ``q``: only where the quality module is installed.
export const GROUPS = { day: '', engineering: 'Engineering', records: 'Records', workspace: 'Workspace' }
export const MENU = [
  { group: 'day', route: '/', label: 'Dashboard', icon: 'lucide-layout-dashboard' },
  { group: 'day', route: '/assistant', label: 'Assistant', icon: 'lucide-sparkles' },
  { group: 'day', route: '/anomalies', label: 'Anomalies', icon: 'lucide-triangle-alert' },
  { group: 'day', route: '/drafts', label: 'Drafts', icon: 'lucide-file-pen-line' },
  { group: 'day', route: '/todo', label: 'To do', icon: 'lucide-list-todo' },
  { group: 'day', route: '/forms', label: 'Forms and approvals', icon: 'lucide-stamp' },
  { group: 'day', route: '/quotes', label: 'Estimates and quotes', icon: 'lucide-calculator', can: ['sales:quote'] },
  { group: 'day', route: '/schedule', label: 'Scheduling board', icon: 'lucide-calendar-range', can: ['inventory:view'] },
  { group: 'day', route: '/scan', label: 'Scan', icon: 'lucide-scan-line' },
  { group: 'engineering', route: '/plm/parts', label: 'Parts', icon: 'lucide-cog' },
  { group: 'engineering', route: '/plm/intake', label: 'Design data', icon: 'lucide-inbox' },
  { group: 'records', route: '/quality', label: 'Quality', icon: 'lucide-shield-check', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/report', label: 'Report on the floor', icon: 'lucide-camera', can: ['quality:report', 'quality:edit'], q: true },
  { group: 'records', route: '/quality/complaints', label: 'Complaints', icon: 'lucide-message-square-warning', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/tools', label: 'Quality tools', icon: 'lucide-chart-column', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/flow', label: 'Process flow', icon: 'lucide-workflow', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/control-plans', label: 'Control plans', icon: 'lucide-clipboard-list', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/process', label: 'Process data', icon: 'lucide-activity', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/fmea', label: 'Process FMEA', icon: 'lucide-list-tree', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/characteristics', label: 'Characteristic lists', icon: 'lucide-list-checks', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/lots', label: 'Lot genealogy', icon: 'lucide-git-fork', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/work', label: 'Work reports', icon: 'lucide-timer', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/programs', label: 'CAM programs', icon: 'lucide-file-code', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/iqc', label: 'Incoming inspection', icon: 'lucide-scan-search', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/suppliers', label: 'Approved suppliers', icon: 'lucide-badge-check', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/inbox', label: 'From machines', icon: 'lucide-inbox', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/gauges', label: 'Measuring equipment', icon: 'lucide-ruler', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/environment', label: 'Temperature and humidity', icon: 'lucide-thermometer', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/changes', label: 'Changes', icon: 'lucide-git-pull-request-arrow', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/risk', label: 'Risk', icon: 'lucide-triangle-alert', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/production', label: 'Production', icon: 'lucide-factory', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/recalls', label: 'Trace and recalls', icon: 'lucide-route', can: ['quality:view'], q: true },
  { group: 'records', route: '/quality/reviews', label: 'Management reviews', icon: 'lucide-presentation', can: ['quality:view'], q: true },
  { group: 'records', route: '/system', label: 'Quality system', icon: 'lucide-list-checks', can: ['quality:view'], q: true },
  { group: 'records', route: '/documents', label: 'Documents', icon: 'lucide-folder-open', can: ['documents:view'] },
  { group: 'records', route: '/documents/control', label: 'My reading', icon: 'lucide-book-open-check' },
  { group: 'records', route: '/objects', label: 'Objects', icon: 'lucide-boxes' },
  { group: 'records', route: '/masterdata', label: 'Master data', icon: 'lucide-database', can: ['inventory:view'] },
  { group: 'workspace', route: '/people', label: 'People', icon: 'lucide-users', can: ['users:view'] },
  { group: 'workspace', route: '/integrations', label: 'Integration centre', icon: 'lucide-cable', can: ['integrations:manage'] },
  { group: 'workspace', route: '/help', label: 'Help', icon: 'lucide-circle-help' },
]
// what a company that buys and sells, and makes nothing, has no use for
export const NOT_FOR_TRADE = ['/quotes', '/schedule', '/scan', '/drafts', '/anomalies', '/plm/parts', '/plm/intake', '/quality/report', '/quality/flow',
  '/quality/control-plans', '/quality/process', '/quality/fmea', '/quality/characteristics', '/quality/lots', '/quality/work', '/quality/programs',
  '/quality/inbox', '/quality/production', '/objects', '/masterdata', '/integrations']
export const FIXED = ['/', '/people', '/help']                      // the way back is on these

export const mayShow = (x, { can, hasQ, modules }) => (!x.q || hasQ) && (!x.can || x.can.some(can)) && (x.group !== 'engineering' || (modules?.includes('plm') && can('plm:view')))
