<script setup>
// Forms and approvals (ADR-0040 40a): my tasks, the forms I started, copies to me, and the forms I may start.
// Each form goes along the route its type sets; no one approves their own form.
import { computed, inject, ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import FormSetup from '../components/FormSetup.vue'
import { api } from '../api'
import { t, lang } from '../i18n'

const router = useRouter()
const v = ref(null)
const error = ref('')
const tab = ref('todo')
const ST = { draft: 'gray', in_progress: 'blue', returned: 'orange', approved: 'green', rejected: 'red', withdrawn: 'gray',
  enabled: 'green', retired: 'gray', open: 'blue', read: 'gray' }
const DOC = { draft: 'Draft', in_progress: 'Under approval', returned: 'Sent back', approved: 'Approved', rejected: 'Form rejected', withdrawn: 'Withdrawn' }
const STARTER = { code: 'new_form', label: 'New form', numbering: 'NF', fields: [{ key: 'what', label: 'What', type: 'text', required: true }],
  steps: [{ id: 'head', label: 'Department head', approvers: [{ dept_head: true }] }] }

const mon = ref(null)
const ai = ref({ code: '', text: '', busy: false, dropped: [] })
const tpl = ref(null)
const showTpl = ref(false), showSetup = ref(false), ready = ref(false)
const ws = inject('workspace')
const none = computed(() => v.value && !v.value.types.some((x) => x.status === 'enabled'))
async function setUp() { showSetup.value = false; ready.value = true; await load() }
async function load() {
  try { v.value = await api('/api/forms'); if (v.value.can_configure) { mon.value = (await api('/api/forms/monitor')).types; tpl.value = (await api(`/api/forms/templates?lang=${lang.value}`)).templates } } catch (e) { error.value = e.message }
}
onMounted(load)
async function start(code) {
  error.value = ''
  try { const r = await api('/api/forms/docs', { method: 'POST', body: { code } }); router.push(`/forms/${r.id}`) } catch (e) { error.value = e.message }
}
async function addTemplate(code) {
  error.value = ''
  try { const r = await api(`/api/forms/templates/${code}?lang=${lang.value}`, { method: 'POST' }); router.push(`/forms/types/${r.id}`) } catch (e) { error.value = e.message }
}
async function aiDraft() {
  error.value = ''; ai.value.busy = true
  try { const r = await api('/api/forms/ai-draft', { method: 'POST', body: { code: ai.value.code, text: ai.value.text } }); router.push(`/forms/${r.id}`) } catch (e) { error.value = e.message } finally { ai.value.busy = false }
}
async function newType() {
  error.value = ''
  try { const r = await api('/api/forms/types', { method: 'POST', body: { config: STARTER } }); router.push(`/forms/types/${r.id}`) } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop>
    <template #title>{{ t('Forms and approvals') }}</template>
    <Button v-if="v?.can_configure && !none" icon-left="lucide-list-checks" :label="t('Set up')" @click="showSetup = !showSetup" />
    <Button v-if="v?.can_configure" icon-left="lucide-library" :label="t('Templates')" @click="showTpl = !showTpl" />
    <Button v-if="v?.can_configure" icon-left="lucide-plus" :label="t('New form type')" @click="newType" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <p v-if="ready" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7" role="status">{{ t('The office forms are ready. Anyone can start one below.') }}</p>
    <FormSetup v-if="v.can_configure && (none || showSetup)" :me="ws.user.email" @done="setUp" @error="error = $event" />
    <section v-if="showTpl && tpl" data-help="forms-templates" class="wq-panel mb-5 p-5">
      <h2 class="mb-1 text-lg font-semibold">{{ t('Ready-made form types') }}</h2>
      <p class="mb-3 max-w-3xl text-base text-ink-gray-6">{{ t('Adding one makes a draft you can change (fields, who approves, amounts). Someone who did not edit it then enables it. Amounts in the templates are examples.') }}</p>
      <div v-for="(group, cat) in tpl.reduce((g, x) => ((g[x.category_label] ||= []).push(x), g), {})" :key="cat" class="mb-3">
        <h3 class="mb-1 font-medium">{{ cat }}</h3>
        <div class="flex flex-wrap gap-2">
          <span v-for="x in group" :key="x.code" class="inline-flex items-center gap-1 rounded border border-outline-gray-2 px-2 py-1 text-sm" :title="x.relates">
            {{ x.label }}<span v-if="x.added" class="wq-muted">· {{ t('already added') }}</span>
            <Button v-else size="sm" variant="subtle" :label="t('Add')" @click="addTemplate(x.code)" />
          </span>
        </div>
      </div>
    </section>
    <section data-help="forms-start" class="wq-panel mb-5 p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Start a form') }}</h2>
      <p v-if="!v.types.some((x) => x.status === 'enabled')" class="wq-muted">{{ t('No form is enabled yet.') }}</p>
      <div class="flex flex-wrap gap-2"><Button v-for="x in v.types.filter((y) => y.status === 'enabled')" :key="x.id" :label="x.label" @click="start(x.code)" /></div>
      <form v-if="v.can_ai && v.types.some((x) => x.status === 'enabled')" data-help="forms-ai-draft" class="mt-4 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-4" @submit.prevent="aiDraft">
        <label class="wq-field">{{ t('Form') }}<select v-model="ai.code" class="wq-select w-48"><option value="" /><option v-for="x in v.types.filter((y) => y.status === 'enabled')" :key="x.id" :value="x.code">{{ x.label }}</option></select></label>
        <label class="wq-field grow">{{ t('Say what you need; AI fills in a draft for you to check') }}<input v-model="ai.text" class="wq-input" :placeholder="t('e.g. 100 M8 bolts for line 2 from the usual supplier')"></label>
        <Button type="submit" icon-left="lucide-sparkles" :label="t('Draft with AI')" :loading="ai.busy" :disabled="!ai.code || !ai.text.trim()" />
      </form>
    </section>
    <section data-help="forms-mine" class="wq-panel mb-5 p-5">
      <div class="mb-3 flex gap-2">
        <Button v-for="(l, k) in { todo: 'To approve', started: 'I started', cc: 'Copied to me', done: 'I decided' }" :key="k" :variant="tab === k ? 'solid' : 'subtle'" :label="`${t(l)} (${v[k].length})`" @click="tab = k" />
      </div>
      <p v-if="!v[tab].length" class="wq-muted">{{ t('None.') }}</p>
      <div v-else class="overflow-x-auto"><table class="wq-table text-sm">
        <thead><tr><th>{{ t('Number') }}</th><th>{{ t('Form') }}</th><th v-if="tab !== 'started'">{{ t('Applicant') }}</th><th v-if="tab !== 'started'">{{ t('Step') }}</th><th>{{ t('Status') }}</th><th>{{ tab === 'todo' ? t('Due') : t('Updated') }}</th></tr></thead>
        <tbody><tr v-for="r in v[tab]" :key="r.id">
          <td><RouterLink :to="`/forms/${tab === 'started' ? r.id : r.doc_id}`" class="wq-link font-medium">{{ r.name }}</RouterLink></td>
          <td>{{ r.form }}</td>
          <td v-if="tab !== 'started'">{{ r.applicant }}</td>
          <td v-if="tab !== 'started'">{{ r.step_label || r.step_id }}<span v-if="r.on_behalf_of" class="wq-muted"> · {{ t('for') }} {{ r.on_behalf_of }}</span></td>
          <td><Badge :theme="ST[tab === 'started' ? r.status : r.doc_status] || 'gray'" :label="t(DOC[tab === 'started' ? r.status : r.doc_status])" /></td>
          <td>{{ (tab === 'todo' ? r.due_at : r.updated_at || r.decided_at || r.created_at)?.slice(0, 16).replace('T', ' ') }}</td>
        </tr></tbody></table></div>
    </section>
    <section v-if="mon?.length" data-help="forms-monitor" class="wq-panel mb-5 p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Process monitoring') }}</h2>
      <div class="overflow-x-auto"><table class="wq-table text-sm">
        <thead><tr><th>{{ t('Form') }}</th><th>{{ t('Forms') }}</th><th>{{ t('Under approval') }}</th><th>{{ t('Approved') }}</th><th>{{ t('Form rejected') }}</th><th>{{ t('Average hours to finish') }}</th><th>{{ t('Waiting at') }}</th><th>{{ t('Overdue') }}</th></tr></thead>
        <tbody><tr v-for="m in mon" :key="m.code">
          <td>{{ m.label }}</td><td>{{ m.total }}</td><td>{{ m.states.in_progress || 0 }}</td><td>{{ m.states.approved || 0 }}</td><td>{{ m.states.rejected || 0 }}</td>
          <td>{{ m.avg_hours ?? '—' }}</td>
          <td>{{ m.waiting.map(([s, n]) => `${s} ${n}`).join(' · ') }}</td>
          <td><span v-for="o in m.overdue" :key="o.name + o.assignee" class="me-2 inline-block"><RouterLink :to="`/forms/${o.doc_id}`" class="wq-link text-ink-red-6">{{ o.name }}</RouterLink> {{ o.assignee }} +{{ o.hours_late }}h</span></td>
        </tr></tbody></table></div>
    </section>
    <section v-if="v.can_configure" data-help="forms-types" class="wq-panel p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Form types') }}</h2>
      <p class="mb-3 max-w-3xl text-base text-ink-gray-6">{{ t('A form type sets the fields and who approves, in what order, on what condition. Someone who did not edit it enables it with their password; after that it is fixed, and a change is a new version.') }}</p>
      <table class="wq-table text-sm"><thead><tr><th>{{ t('Name') }}</th><th>{{ t('Code') }}</th><th>{{ t('Version') }}</th><th>{{ t('Status') }}</th></tr></thead>
        <tbody><tr v-for="x in v.types" :key="x.id"><td><RouterLink :to="`/forms/types/${x.id}`" class="wq-link">{{ x.label }}</RouterLink></td><td class="font-mono">{{ x.code }}</td><td>{{ x.version }}</td><td><Badge :theme="ST[x.status] || 'gray'" :label="t(x.status)" /></td></tr></tbody></table>
    </section>
  </template>
</template>
