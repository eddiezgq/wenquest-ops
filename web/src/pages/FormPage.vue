<script setup>
// One form (ADR-0040 40a): the applicant fills it in and submits; each approver approves, rejects or sends it back,
// hands the task to someone else or adds an approver. The route, every decision and the signatures stay on the page.
import { ref, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import FormFields from '../components/FormFields.vue'
import { api } from '../api'
import { t } from '../i18n'

const route = useRoute()
const v = ref(null)
const values = ref({})
const error = ref('')
const note = ref('')
const password = ref('')
const backTo = ref('')
const other = ref('')
const before = ref(false)
const ST = { draft: 'gray', in_progress: 'blue', returned: 'orange', approved: 'green', rejected: 'red', withdrawn: 'gray' }
const TASK_LABEL = { open: 'Waiting for a decision', approved: 'Approved', rejected: 'Form rejected', returned: 'Sent back', skipped: 'Not needed', transferred: 'Handed over', read: 'Copy read' }
const ACT = { started: 'Form started', submitted: 'Submitted', approved: 'Approved', rejected: 'Form rejected', returned: 'Sent back', withdrawn: 'Withdrawn', 'handed over': 'Handed over', 'approver added': 'Approver added' }
const DOC = { draft: 'Draft', in_progress: 'Under approval', returned: 'Sent back', approved: 'Approved', rejected: 'Form rejected', withdrawn: 'Withdrawn' }
const TASK = { open: 'blue', approved: 'green', rejected: 'red', returned: 'orange', skipped: 'gray', transferred: 'gray', read: 'gray' }

function take(d) { v.value = d; values.value = JSON.parse(JSON.stringify(d.values || {})); note.value = ''; password.value = ''; backTo.value = ''; other.value = '' }
async function load() { error.value = ''; try { take(await api(`/api/forms/docs/${route.params.id}`)) } catch (e) { error.value = e.message } }
watch(() => route.params.id, load, { immediate: true })
const editable = computed(() => v.value && v.value.applicant === v.value.me && ['draft', 'returned'].includes(v.value.status))
const task = computed(() => v.value?.my_tasks.find((x) => x.kind === 'approve'))
const copy = computed(() => v.value?.my_tasks.find((x) => x.kind === 'cc'))
const signs = computed(() => task.value && v.value.waiting.find((s) => s.id === task.value.step_id)?.sign)
const through = computed(() => {
  if (!v.value || !task.value) return []
  const open = new Set(v.value.waiting.map((s) => s.id))
  const done = new Set(v.value.tasks.filter((x) => x.state === 'approved').map((x) => x.step_id))
  return v.value.steps.filter((s) => done.has(s.id) && !open.has(s.id))
})

async function call(path, body) {
  error.value = ''
  try { const r = await api(path, { method: 'POST', body }); if (r?.id) take(r); else await load() } catch (e) { error.value = e.message }
}
async function save() { error.value = ''; try { take(await api(`/api/forms/docs/${v.value.id}`, { method: 'PATCH', body: { values: values.value } })) } catch (e) { error.value = e.message } }
async function submit() { await save(); if (!error.value) await call(`/api/forms/docs/${v.value.id}/submit`) }
const decide = (action) => call(`/api/forms/tasks/${task.value.id}/decide`, { action, note: note.value, password: password.value, back_to: action === 'return' ? backTo.value || null : null })
const transfer = () => call(`/api/forms/tasks/${task.value.id}/transfer`, { to: other.value, note: note.value })
const addApprover = () => call(`/api/forms/tasks/${task.value.id}/add`, { people: [other.value], before: before.value })
const withdraw = () => call(`/api/forms/docs/${v.value.id}/withdraw`, { note: note.value })
const sum = ref(null)
async function summarize() { error.value = ''; try { sum.value = await api(`/api/forms/docs/${v.value.id}/summary`, { method: 'POST' }) } catch (e) { error.value = e.message } }
const AFTER = { material_request: 'Draft an ERPNext material request', tasks: 'Start a task for each action' }
const follow = (kind) => call(`/api/forms/docs/${v.value.id}/after/${kind}`)
const read = () => call(`/api/forms/tasks/${copy.value.id}/read`)
</script>

<template>
  <PageTop :crumbs="[{ label: t('Forms and approvals'), to: '/forms' }]">
    <template #title>{{ v ? `${v.name} · ${v.type.label}` : '' }}</template>
    <Badge v-if="v" :theme="ST[v.status]" :label="t(DOC[v.status])" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <section class="wq-panel mb-5 p-5">
      <p class="wq-muted mb-3 text-sm">{{ t('Applicant') }}: {{ v.applicant }} · {{ t('Form type') }} {{ v.type.code }} v{{ v.type.version }}</p>
      <FormFields :fields="v.type.fields" :values="editable ? values : v.values" :readonly="!editable" :people="v.people" />
      <div v-if="editable" class="mt-4 flex gap-2">
        <Button :label="t('Save')" @click="save" />
        <Button variant="solid" :label="t('Submit')" @click="submit" />
      </div>
    </section>

    <section v-if="task" data-help="forms-decide" class="wq-panel mb-5 p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Your decision') }}: {{ v.steps.find((s) => s.id === task.step_id)?.label }}</h2>
      <p v-if="task.on_behalf_of" class="wq-muted mb-2 text-sm">{{ t('You stand in for') }} {{ task.on_behalf_of }}</p>
      <div data-help="forms-summary" class="mb-3 rounded border border-outline-gray-1 p-3 text-sm">
        <Button v-if="!sum" size="sm" icon-left="lucide-list-checks" :label="t('What to know before deciding')" @click="summarize" />
        <template v-else>
          <p v-if="sum.text" class="mb-2">{{ sum.text }} <span class="wq-muted">({{ t('worded by AI from the facts below') }})</span></p>
          <p v-else-if="sum.checked === false" class="wq-muted mb-2">{{ t('The AI summary used a number not in the facts, so it is not shown.') }}</p>
          <ul class="list-disc ps-5"><li v-for="f in sum.facts" :key="f">{{ f }}</li></ul>
          <p v-if="!sum.facts.length" class="wq-muted">{{ t('No facts to add from the records.') }}</p>
        </template>
      </div>
      <label class="wq-field mb-3">{{ t('Note (needed to reject or send back)') }}<textarea v-model="note" class="wq-input" rows="2" /></label>
      <label v-if="signs" class="wq-field mb-3 max-w-xs">{{ t('Your password (this step is signed)') }}<input v-model="password" type="password" class="wq-input" autocomplete="current-password"></label>
      <div class="flex flex-wrap items-end gap-2">
        <Button variant="solid" theme="green" :label="t('Approve')" @click="decide('approve')" />
        <Button theme="red" :label="t('Reject the form')" :disabled="!note.trim()" @click="decide('reject')" />
        <select v-model="backTo" class="wq-select w-56"><option value="">{{ t('Send back to the applicant') }}</option><option v-for="s in through" :key="s.id" :value="s.id">{{ t('Send back to') }} {{ s.label }}</option></select>
        <Button :label="t('Send back')" :disabled="!note.trim()" @click="decide('return')" />
      </div>
      <div class="mt-4 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-4">
        <label class="wq-field">{{ t('Another person') }}<select v-model="other" class="wq-select w-56"><option value="" /><option v-for="p in v.people.filter((x) => x !== v.me && x !== v.applicant)" :key="p">{{ p }}</option></select></label>
        <Button :label="t('Hand over')" :disabled="!other" @click="transfer" />
        <label class="flex items-center gap-1 text-sm"><input v-model="before" type="checkbox">{{ t('they approve before me') }}</label>
        <Button :label="t('Add approver')" :disabled="!other" @click="addApprover" />
      </div>
    </section>
    <section v-else-if="copy && copy.state === 'open'" class="wq-panel mb-5 p-5"><Button :label="t('Mark as read')" @click="read" /></section>

    <section v-if="v.applicant === v.me && ['in_progress', 'returned', 'draft'].includes(v.status)" class="wq-panel mb-5 flex flex-wrap items-end gap-2 p-5">
      <label class="wq-field grow">{{ t('Why withdraw') }}<input v-model="note" class="wq-input"></label>
      <Button theme="red" :label="t('Withdraw')" :disabled="!note.trim()" @click="withdraw" />
    </section>

    <section v-if="v.after?.length" data-help="forms-after" class="wq-panel mb-5 flex flex-wrap items-center gap-3 p-5">
      <template v-for="a in v.after" :key="a.kind">
        <span v-if="a.done" class="text-sm">{{ t(AFTER[a.kind]) }}: {{ t('done') }} · {{ a.done }}</span>
        <Button v-else :label="t(AFTER[a.kind])" @click="follow(a.kind)" />
      </template>
      <RouterLink v-if="v.after.some((a) => a.kind === 'material_request' && a.done)" to="/drafts" class="wq-link text-sm">{{ t('Drafts') }}</RouterLink>
    </section>
    <section v-if="v.steps.length" class="wq-panel mb-5 p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Route') }}</h2>
      <table class="wq-table text-sm"><thead><tr><th>{{ t('Step') }}</th><th>{{ t('Approver') }}</th><th>{{ t('Decision') }}</th><th>{{ t('When') }}</th><th>{{ t('Note') }}</th></tr></thead>
        <tbody><tr v-for="x in v.tasks" :key="x.id">
          <td>{{ x.kind === 'cc' ? t('cc') : v.steps.find((s) => s.id === x.step_id)?.label || x.step_id }}<span v-if="v.waiting.some((s) => s.id === x.step_id) && x.state === 'open'" class="wq-muted"> · {{ t('waiting') }}</span></td>
          <td>{{ x.assignee }}<span v-if="x.on_behalf_of" class="wq-muted"> ({{ t('for') }} {{ x.on_behalf_of }})</span></td>
          <td><Badge :theme="TASK[x.state]" :label="t(TASK_LABEL[x.state])" /><span v-if="x.signed" class="ms-1 text-xs">{{ t('signed') }}</span></td>
          <td>{{ x.decided_at?.slice(0, 16).replace('T', ' ') }}</td><td>{{ x.note }}</td>
        </tr></tbody></table>
    </section>
    <section class="wq-panel p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('History') }}</h2>
      <ul class="text-sm"><li v-for="(h, i) in v.history" :key="i">{{ h.at.slice(0, 16).replace('T', ' ') }} · {{ h.email }} · {{ t(ACT[h.action] || h.action) }}<span v-if="h.note"> · {{ h.note }}</span></li></ul>
      <ul v-if="v.signatures.length" class="mt-2 text-sm"><li v-for="(s, i) in v.signatures" :key="i">✍ {{ s.at.slice(0, 16).replace("T", " ") }} · {{ s.name || s.email }} · {{ s.meaning }}</li></ul>
    </section>
  </template>
</template>
