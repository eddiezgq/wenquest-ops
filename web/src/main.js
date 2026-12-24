import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import Dashboard from './pages/Dashboard.vue'
import Objects from './pages/Objects.vue'
import ObjectPage from './pages/ObjectPage.vue'
import Anomalies from './pages/Anomalies.vue'
import AnomalyPage from './pages/AnomalyPage.vue'
import Drafts from './pages/Drafts.vue'
import Assistant from './pages/Assistant.vue'
import Quality from './pages/Quality.vue'
import NcrPage from './pages/NcrPage.vue'
import CapaPage from './pages/CapaPage.vue'
import ScarPage from './pages/ScarPage.vue'
import FirstLots from './pages/FirstLots.vue'
import FirstLotPage from './pages/FirstLotPage.vue'
import Samples from './pages/Samples.vue'
import SamplePage from './pages/SamplePage.vue'
import HelpHome from './pages/HelpHome.vue'
import HelpTopic from './pages/HelpTopic.vue'
import HelpChecklist from './pages/HelpChecklist.vue'
import Account from './pages/Account.vue'
import People from './pages/People.vue'
import Documents from './pages/Documents.vue'
import DocumentPage from './pages/DocumentPage.vue'
import LedgerPage from './pages/LedgerPage.vue'
import WorkflowEditor from './pages/WorkflowEditor.vue'
import WorkflowProposal from './pages/WorkflowProposal.vue'
import QualitySystem from './pages/QualitySystem.vue'
import RegisterPage from './pages/RegisterPage.vue'
import QualityGaps from './pages/QualityGaps.vue'
import AuditChecklist from './pages/AuditChecklist.vue'
import QualitySetup from './pages/QualitySetup.vue'
import IqcHome from './pages/IqcHome.vue'
import AslPage from './pages/AslPage.vue'
import Changes from './pages/Changes.vue'
import Risk from './pages/Risk.vue'
import RiskFilePage from './pages/RiskFilePage.vue'
import Production from './pages/Production.vue'
import ProductionTemplate from './pages/ProductionTemplate.vue'
import ProductionRecord from './pages/ProductionRecord.vue'
import Trace from './pages/Trace.vue'
import Recalls from './pages/Recalls.vue'
import RecallPage from './pages/RecallPage.vue'
import Reviews from './pages/Reviews.vue'
import Scan from './pages/Scan.vue'
import Integrations from './pages/Integrations.vue'
import MachineInbox from './pages/MachineInbox.vue'
import DeviceIds from './pages/DeviceIds.vue'
import MasterData from './pages/MasterData.vue'
import ReviewPage from './pages/ReviewPage.vue'
import ChangePage from './pages/ChangePage.vue'
import Parts from './pages/Parts.vue'
import PartPage from './pages/PartPage.vue'
import BomPage from './pages/BomPage.vue'
import ExplodePage from './pages/ExplodePage.vue'
import ManualPage from './pages/ManualPage.vue'
import UserManualPage from './pages/UserManualPage.vue'
import Intake from './pages/Intake.vue'
import IntakePage from './pages/IntakePage.vue'
import Gauges from './pages/Gauges.vue'
import GaugePage from './pages/GaugePage.vue'
import Complaints from './pages/Complaints.vue'
import QualityTools from './pages/QualityTools.vue'
import CauseAnalysis from './pages/CauseAnalysis.vue'
import Fmea from './pages/Fmea.vue'
import CharacteristicsPage from './pages/CharacteristicsPage.vue'
import FirstArticlePage from './pages/FirstArticlePage.vue'
import LotsPage from './pages/LotsPage.vue'
import QuickReportPage from './pages/QuickReportPage.vue'
import WorkPage from './pages/WorkPage.vue'
import ProgramsPage from './pages/ProgramsPage.vue'
import ControlPlans from './pages/ControlPlans.vue'
import ControlPlanPage from './pages/ControlPlanPage.vue'
import ProcessPage from './pages/ProcessPage.vue'
import Forms from './pages/Forms.vue'
import FormPage from './pages/FormPage.vue'
import FormTypePage from './pages/FormTypePage.vue'
import Todo from './pages/Todo.vue'
import Quotes from './pages/Quotes.vue'
import QuotePage from './pages/QuotePage.vue'
import Schedule from './pages/Schedule.vue'
import FmeaPage from './pages/FmeaPage.vue'
import Flow from './pages/Flow.vue'
import FlowPage from './pages/FlowPage.vue'
import ComplaintPage from './pages/ComplaintPage.vue'
import DocRequests from './pages/DocRequests.vue'
import ProductDocs from './pages/ProductDocs.vue'
import DocRequestPage from './pages/DocRequestPage.vue'
import Environment from './pages/Environment.vue'
import MenuPage from './pages/MenuPage.vue'
import EnvironmentDay from './pages/EnvironmentDay.vue'
import InForcePage from './pages/InForcePage.vue'
import DocControlPage from './pages/DocControlPage.vue'
import IqcPlan from './pages/IqcPlan.vue'
import IqcInspection from './pages/IqcInspection.vue'
import '@fontsource/barlow-condensed/500.css'
import '@fontsource/barlow-condensed/600.css'
import './style.css'
import Wall from './pages/Wall.vue'
import { lang, locale, t } from './i18n'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Dashboard, meta: { title: 'Dashboard' } },
    { path: '/wall', component: Wall, meta: { title: 'Big screen', bare: true } },
    { path: '/objects', component: Objects, meta: { title: 'Objects' } },
    { path: '/masterdata', component: MasterData, meta: { title: 'Master data' } },
    { path: '/o/:type/:key(.*)', component: ObjectPage, meta: { title: 'Object' } },
    { path: '/anomalies', component: Anomalies, meta: { title: 'Anomalies' } },
    { path: '/anomalies/:id', component: AnomalyPage, meta: { title: 'Anomaly' } },
    { path: '/drafts', component: Drafts, meta: { title: 'Drafts' } },
    { path: '/assistant', component: Assistant, meta: { title: 'Assistant' } },
    { path: '/quality', component: Quality, meta: { title: 'Quality' } },
    { path: '/quality/tools', component: QualityTools, meta: { title: 'Quality tools' } },
    { path: '/quality/causes/:id', component: CauseAnalysis, meta: { title: 'Cause analysis' } },
    { path: '/quality/fmea', component: Fmea, meta: { title: 'Process FMEA' } },
    { path: '/quality/characteristics', component: CharacteristicsPage, meta: { title: 'Characteristic lists' } },
    { path: '/quality/characteristics/:kind(list|spec)/:id(\\d+)', component: CharacteristicsPage, meta: { title: 'Characteristic lists' } },
    { path: '/quality/fai/:id(\\d+)', component: FirstArticlePage, meta: { title: 'First article report' } },
    { path: '/quality/lots', component: LotsPage, meta: { title: 'Lot genealogy' } },
    { path: '/quality/report', component: QuickReportPage, meta: { title: 'Report on the floor' } },
    { path: '/quality/work', component: WorkPage, meta: { title: 'Work reports' } },
    { path: '/quality/programs', component: ProgramsPage, meta: { title: 'CAM programs' } },
    { path: '/quality/control-plans', component: ControlPlans, meta: { title: 'Control plans' } },
    { path: '/quality/control-plans/:id', component: ControlPlanPage, meta: { title: 'Control plan' } },
    { path: '/quality/process', component: ProcessPage, meta: { title: 'Process data' } },
    { path: '/todo', component: Todo, meta: { title: 'To do' } },
    { path: '/quotes', component: Quotes, meta: { title: 'Estimates and quotes' } },
    { path: '/quotes/:id', component: QuotePage, meta: { title: 'Estimate' } },
    { path: '/schedule', component: Schedule, meta: { title: 'Scheduling board' } },
    { path: '/forms', component: Forms, meta: { title: 'Forms and approvals' } },
    { path: '/forms/types/:id', component: FormTypePage, meta: { title: 'Form type' } },
    { path: '/forms/:id', component: FormPage, meta: { title: 'Form' } },
    { path: '/quality/fmea/:id', component: FmeaPage, meta: { title: 'PFMEA' } },
    { path: '/quality/flow', component: Flow, meta: { title: 'Process flow' } },
    { path: '/quality/flow/:id', component: FlowPage, meta: { title: 'Flow chart' } },
    { path: '/quality/complaints', component: Complaints, meta: { title: 'Complaints' } },
    { path: '/quality/complaints/:id', component: ComplaintPage, meta: { title: 'Complaint' } },
    { path: '/menu', component: MenuPage, meta: { title: 'Choose the menu' } },
    { path: '/quality/environment', component: Environment, meta: { title: 'Temperature and humidity' } },
    { path: '/quality/environment/:day', component: EnvironmentDay, meta: { title: 'Temperature and humidity' } },
    { path: '/quality/gauges', component: Gauges, meta: { title: 'Measuring equipment' } },
    { path: '/quality/gauges/:id', component: GaugePage, meta: { title: 'Equipment' } },
    { path: '/quality/changes', component: Changes, meta: { title: 'Changes' } },
    { path: '/quality/changes/:id', component: ChangePage, meta: { title: 'Change' } },
    { path: '/plm/parts', component: Parts, meta: { title: 'Parts' } },
    { path: '/plm/parts/:id', component: PartPage, meta: { title: 'Part' } },
    { path: '/plm/boms/:id', component: BomPage, meta: { title: 'BOM' } },
    { path: '/plm/boms/:id/explode', component: ExplodePage, meta: { title: 'Exploded view' } },
    { path: '/plm/manuals/:id', component: ManualPage, meta: { title: 'Parts manual' } },
    { path: '/plm/parts/:id/user-manual', component: UserManualPage, meta: { title: 'Instruction manual' } },
    { path: '/plm/intake', component: Intake, meta: { title: 'Design data' } },
    { path: '/plm/intake/:id', component: IntakePage, meta: { title: 'Design data' } },
    { path: '/quality/risk', component: Risk, meta: { title: 'Risk management' } },
    { path: '/quality/risk/:id', component: RiskFilePage, meta: { title: 'Risk file' } },
    { path: '/quality/production', component: Production, meta: { title: 'Production records' } },
    { path: '/quality/production/templates/:id', component: ProductionTemplate, meta: { title: 'Production template' } },
    { path: '/quality/production/:id', component: ProductionRecord, meta: { title: 'Production record' } },
    { path: '/quality/trace', component: Trace, meta: { title: 'Trace' } },
    { path: '/quality/recalls', component: Recalls, meta: { title: 'Recalls' } },
    { path: '/quality/recalls/:id', component: RecallPage, meta: { title: 'Recall' } },
    { path: '/scan', component: Scan, meta: { title: 'Scan' } },
    { path: '/integrations', component: Integrations, meta: { title: 'Integration centre' } },
    { path: '/quality/inbox', component: MachineInbox, meta: { title: 'From machines' } },
    { path: '/quality/udi', component: DeviceIds, meta: { title: 'Device identifiers' } },
    { path: '/quality/reviews', component: Reviews, meta: { title: 'Management reviews' } },
    { path: '/quality/reviews/:id', component: ReviewPage, meta: { title: 'Management review' } },
    { path: '/quality/suppliers', component: AslPage, meta: { title: 'Approved suppliers' } },
    { path: '/quality/iqc', component: IqcHome, meta: { title: 'Incoming inspection' } },
    { path: '/quality/iqc/plans/:id', component: IqcPlan, meta: { title: 'Inspection plan' } },
    { path: '/quality/iqc/:id', component: IqcInspection, meta: { title: 'Incoming inspection' } },
    { path: '/quality/ncr/:id', component: NcrPage, meta: { title: 'Nonconformance' } },
    { path: '/quality/supplier-request/:id', component: ScarPage, meta: { title: 'Supplier request' } },
    { path: '/quality/samples', component: Samples, meta: { title: 'Retained samples' } },
    { path: '/quality/samples/:id', component: SamplePage, meta: { title: 'Retained sample' } },
    { path: '/quality/first-lots', component: FirstLots, meta: { title: 'First articles of deliveries' } },
    { path: '/quality/first-lots/:id', component: FirstLotPage, meta: { title: 'First article' } },
    { path: '/quality/capa/:id', component: CapaPage, meta: { title: 'Corrective action' } },
    { path: '/quality/workflows/proposals/:id', component: WorkflowProposal, meta: { title: 'Suggested changes' } },
    { path: '/quality/workflows/:id', component: WorkflowEditor, meta: { title: 'Workflow' } },
    { path: '/system', component: QualitySystem, meta: { title: 'Quality system' } },
    { path: '/system/registers/:name', component: RegisterPage, meta: { title: 'Register' } },
    { path: '/system/gaps', component: QualityGaps, meta: { title: 'Gap report' } },
    { path: '/system/audit', component: AuditChecklist, meta: { title: 'Audit checklist' } },
    { path: '/system/setup', component: QualitySetup, meta: { title: 'Set up' } },
    { path: '/help', component: HelpHome, meta: { title: 'Help' } },
    { path: '/help/checklist', component: HelpChecklist, meta: { title: 'Test checklist' } },
    { path: '/help/quality', redirect: '/help/nonconformances' },   // pages of the help before ADR-0019
    { path: '/help/faq', redirect: '/help/questions' },
    { path: '/help/:topic', component: HelpTopic, meta: { title: 'Help' } },
    { path: '/account', component: Account, meta: { title: 'My account' } },
    { path: '/people', component: People, meta: { title: 'People' } },
    { path: '/documents', component: Documents, meta: { title: 'Documents' } },
    { path: '/documents/control', component: DocControlPage, meta: { title: 'Reading and review' } },
    { path: '/documents/products', component: ProductDocs, meta: { title: 'By product' } },
    { path: '/documents/requests', component: DocRequests, meta: { title: 'Document change requests' } },
    { path: '/documents/requests/:id', component: DocRequestPage, meta: { title: 'Document change request' } },
    { path: '/documents/in-force', component: InForcePage, meta: { title: 'Documents already in force' } },
    { path: '/documents/ledger/:id', component: LedgerPage, meta: { title: 'Import a ledger' } },
    { path: '/documents/:id', component: DocumentPage, meta: { title: 'Document' } },
  ],
  scrollBehavior: (to) => (to.hash ? false : { top: 0 }),   // a help topic scrolls to its own anchors
})
router.afterEach((to) => { document.title = `${t(to.meta.title)} · WenQuest Ops` })
document.documentElement.lang = locale()

const app = createApp(App)
app.config.globalProperties.t = t      // every template can write {{ t('…') }} (ADR-0023)
app.config.globalProperties.lang = lang
app.use(router).mount('#app')
