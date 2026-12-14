<script setup>
// Forms and approvals (ADR-0040 40a): my tasks, the forms I started, copies to me, and the forms I may start.
// Each form goes along the route its type sets; no one approves their own form.
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const router = useRouter()
const v = ref(null)
const error = ref('')
const tab = ref('todo')
const ST = { draft: 'gray', in_progress: 'blue', returned: 'orange', approved: 'green', rejected: 'red', withdrawn: 'gray',
  enabled: 'green', retired: 'gray', open: 'blue', read: 'gray' }
const DOC = { draft: 'Draft', in_progress: 'Under approval', returned: 'Sent back', approved: 'Approved', rejected: 'Form rejected', withdrawn: 'Withdrawn' }
const STARTER = { code: 'new_form', label: 'New form', numbering: 'NF', fields: [{ key: 'what', label: 'What', type: 'text', required: true }],
  steps: [{ id: 'head', label: 'Department head', approvers: [{ dept_head: true }] }] }

async function load() { try { v.value = await api('/api/forms') } catch (e) { error.value = e.message } }
onMounted(load)
async function start(code) {
  error.value = ''
  try { const r = await api('/api/forms/docs', { method: 'POST', body: { code } }); router.push(`/forms/${r.id}`) } catch (e) { error.value = e.message }
}
async function newType() {
  error.value = ''
  try { const r = await api('/api/forms/types', { method: 'POST', body: { config: STARTER } }); router.push(`/forms/types/${r.id}`) } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop>
    <template #title>{{ t('Forms and approvals') }}</template>
    <Button v-if="v?.can_configure" icon-left="lucide-plus" :label="t('New form type')" @click="newType" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <section data-help="forms-start" class="wq-panel mb-5 p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Start a form') }}</h2>
      <p v-if="!v.types.some((x) => x.status === 'enabled')" class="wq-muted">{{ t('No form is enabled yet.') }}</p>
      <div class="flex flex-wrap gap-2"><Button v-for="x in v.types.filter((y) => y.status === 'enabled')" :key="x.id" :label="x.label" @click="start(x.code)" /></div>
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
    <section v-if="v.can_configure" data-help="forms-types" class="wq-panel p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Form types') }}</h2>
      <p class="mb-3 max-w-3xl text-base text-ink-gray-6">{{ t('A form type sets the fields and who approves, in what order, on what condition. Someone who did not edit it enables it with their password; after that it is fixed, and a change is a new version.') }}</p>
      <table class="wq-table text-sm"><thead><tr><th>{{ t('Name') }}</th><th>{{ t('Code') }}</th><th>{{ t('Version') }}</th><th>{{ t('Status') }}</th></tr></thead>
        <tbody><tr v-for="x in v.types" :key="x.id"><td><RouterLink :to="`/forms/types/${x.id}`" class="wq-link">{{ x.label }}</RouterLink></td><td class="font-mono">{{ x.code }}</td><td>{{ x.version }}</td><td><Badge :theme="ST[x.status] || 'gray'" :label="t(x.status)" /></td></tr></tbody></table>
    </section>
  </template>
</template>
