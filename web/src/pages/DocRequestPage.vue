<script setup>
// One document change request (ADR-0048): the documents it changes and why, its approval, and what is done.
import { computed, inject, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const ws = inject('workspace')
const route = useRoute(), router = useRouter()
const r = ref(null), meta = ref(null), docs = ref([])
const f = ref({ title: '', change_id: '', items: [] })
const error = ref(''), done = ref(''), busy = ref(false), pick = ref('')
const x = ref({ password: '', note: '' })
const KIND = { revision: 'New revision', title: 'New title', obsolete: 'Make obsolete' }
const THEME = { draft: 'gray', submitted: 'amber', approved: 'blue', closed: 'green', cancelled: 'gray' }
const isNew = computed(() => route.params.id === 'new')
const me = computed(() => ws.value?.user.email)
const editing = computed(() => isNew.value || (r.value?.status === 'draft' && r.value.requester === me.value))
const free = computed(() => docs.value.filter((d) => !f.value.items.some((i) => i.document_id === d.id)))
const nameOf = (d) => [d.number, d.title, d.revision && t('rev {rev}', { rev: d.revision })].filter(Boolean).join(' ')
function show(v) {
  r.value = v
  f.value = { title: v.title, change_id: v.change_id || '', items: v.items.map((i) => ({ document_id: i.document_id, name: nameOf(i), kind: i.kind, reason: i.reason, summary: i.summary, training: i.training || '', process_impact: i.process_impact || '' })) }
}
function add(d) { if (d) f.value.items.push({ document_id: d.id, name: nameOf(d), kind: 'revision', reason: '', summary: '', training: '', process_impact: '' }); pick.value = '' }
async function load() {
  error.value = ''
  try {
    meta.value = await api('/api/doc-requests')
    if (!isNew.value) show(await api(`/api/doc-requests/${route.params.id}`))
    if (editing.value) {
      const kinds = (await api('/api/docs/meta')).controlled
      docs.value = (await api('/api/docs?status=effective')).filter((d) => kinds.includes(d.doc_type))
      if (isNew.value) add(docs.value.find((d) => d.id === Number(route.query.document)))
    }
  } catch (e) { error.value = e.message }
}
watch(() => route.params.id, load, { immediate: true })
async function save() {
  error.value = ''; done.value = ''; busy.value = true
  try {
    const body = { ...f.value, change_id: f.value.change_id || null }
    const v = await api(isNew.value ? '/api/doc-requests' : `/api/doc-requests/${r.value.id}`, { method: isNew.value ? 'POST' : 'PUT', body })
    show(v); done.value = t('Saved.')
    if (isNew.value) router.replace(`/documents/requests/${v.id}`)
    return true
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
async function step(how, body = {}, message = '') {
  error.value = ''; done.value = ''; busy.value = true
  try { show(await api(`/api/doc-requests/${r.value.id}/${how}`, { method: 'POST', body })); done.value = message; x.value.note = '' }
  catch (e) { error.value = e.message } finally { busy.value = false; x.value.password = '' }
}
async function send() { if (await save()) await step('submit', {}, t('Sent for approval.')) }
const mayApprove = computed(() => r.value?.status === 'submitted' && r.value.approvers.includes(me.value))
</script>

<template>
  <PageTop :crumbs="[{ label: t('Documents'), to: '/documents' }, { label: t('Document change requests'), to: '/documents/requests' }]">
    <template #title>{{ isNew ? t('New request') : r ? `${r.name} ${r.title}` : '' }}</template>
    <Badge v-if="r" :theme="THEME[r.status]" size="lg" :label="t(r.status)" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4" role="alert">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7" role="status">{{ done }}</p>
  <p v-if="r?.note" class="mb-4 text-base text-ink-gray-8">{{ r.status === 'cancelled' ? t('Cancelled: {note}', { note: r.note }) : t('Sent back: {note}', { note: r.note }) }}</p>

  <template v-if="editing && meta">
    <div class="mb-4 grid max-w-4xl gap-3 md:grid-cols-2">
      <label class="wq-field">{{ t('Title') }}<input v-model="f.title" class="wq-input"></label>
      <label class="wq-field">{{ t('Change of the process or system behind it') }}<select v-model="f.change_id" class="wq-select"><option value="">{{ t('None') }}</option><option v-for="c in meta.changes" :key="c.id" :value="c.id">{{ c.name }} {{ c.title }}</option></select></label>
    </div>
    <section v-for="(i, n) in f.items" :key="i.document_id" data-help="request-item" class="wq-panel mb-3 max-w-4xl p-4">
      <div class="mb-3 flex flex-wrap items-center gap-2"><h2 class="text-base font-semibold text-ink-gray-9">{{ i.name }}</h2><Button class="ms-auto" size="sm" variant="ghost" :label="t('Remove')" @click="f.items.splice(n, 1)" /></div>
      <div class="grid gap-3 md:grid-cols-3">
        <label class="wq-field">{{ t('What happens') }}<select v-model="i.kind" class="wq-select"><option v-for="(l, k) in KIND" :key="k" :value="k">{{ t(l) }}</option></select></label>
        <label v-if="i.kind !== 'obsolete'" class="wq-field">{{ t('Must people read it again?') }}<select v-model="i.training" class="wq-select"><option value="">{{ t('Choose…') }}</option><option value="yes">{{ t('yes') }}</option><option value="no">{{ t('no') }}</option></select></label>
        <label class="wq-field">{{ t('Does a process or system change too?') }}<select v-model="i.process_impact" class="wq-select"><option value="">{{ t('Choose…') }}</option><option value="yes">{{ t('yes') }}</option><option value="no">{{ t('no') }}</option></select></label>
      </div>
      <div class="mt-3 grid gap-3 md:grid-cols-2">
        <label class="wq-field">{{ t('Why it changes') }}<textarea v-model="i.reason" rows="3" class="wq-textarea" /></label>
        <label class="wq-field">{{ t('What changes') }}<textarea v-model="i.summary" rows="3" class="wq-textarea" /></label>
      </div>
    </section>
    <label class="wq-field max-w-md">{{ t('Add a document') }}<select v-model="pick" class="wq-select" @change="add(free.find((d) => d.id === pick))"><option value="">{{ t('Choose…') }}</option><option v-for="d in free" :key="d.id" :value="d.id">{{ nameOf(d) }}</option></select></label>
    <div class="mt-4 flex flex-wrap items-center gap-2">
      <Button :loading="busy" :disabled="!f.title.trim() || !f.items.length" icon-left="lucide-save" :label="t('Save')" @click="save" />
      <Button variant="solid" :loading="busy" :disabled="isNew || !f.items.length" icon-left="lucide-send" :label="t('Send for approval')" @click="send" />
      <span v-if="isNew" class="wq-muted">{{ t('Save it first.') }}</span>
    </div>
  </template>

  <template v-else-if="r">
    <p class="mb-4 text-base text-ink-gray-7">{{ t('Requested by {who}', { who: r.requester }) }}<template v-if="r.change"> · {{ t('change behind it:') }} <RouterLink :to="`/quality/changes/${r.change.id}`" class="wq-link">{{ r.change.name }} {{ r.change.title }}</RouterLink> ({{ t(r.change.status) }})</template><template v-if="r.approved_by"> · {{ t('approved by {who}', { who: r.approved_by }) }}</template></p>
    <div data-help="request-items" class="wq-panel mb-5 overflow-x-auto"><table class="wq-table text-sm">
      <thead><tr><th>{{ t('Document') }}</th><th>{{ t('What happens') }}</th><th>{{ t('Why it changes') }}</th><th>{{ t('What changes') }}</th><th>{{ t('Read again') }}</th><th>{{ t('Done') }}</th></tr></thead>
      <tbody><tr v-for="i in r.items" :key="i.id"><td><RouterLink :to="`/documents/${i.document_id}`" class="wq-link">{{ nameOf(i) }}</RouterLink></td><td class="whitespace-nowrap">{{ t(KIND[i.kind]) }}</td>
        <td class="whitespace-pre-line">{{ i.reason }}</td><td class="whitespace-pre-line">{{ i.summary }}</td><td>{{ i.training ? t(i.training) : '—' }}</td>
        <td><Badge v-if="i.done" theme="green" :label="t('done')" /><RouterLink v-else-if="i.revision_id" :to="`/documents/${i.revision_id}`" class="wq-link">{{ t('rev {rev}', { rev: i.new_revision }) }}, {{ t('in progress') }}</RouterLink><template v-else>—</template></td></tr></tbody></table></div>
    <form v-if="mayApprove" data-help="request-approve" class="mb-3 flex flex-wrap items-end gap-2" @submit.prevent="step('approve', { password: x.password }, t('Approved. The documents can be changed now.'))">
      <label class="wq-field">{{ t('Your password to sign') }}<input v-model="x.password" type="password" class="wq-input w-56" autocomplete="current-password"></label>
      <Button type="submit" variant="solid" icon-left="lucide-pen-line" :loading="busy" :disabled="!x.password" :label="t('Approve (sign)')" /></form>
    <p v-else-if="r.status === 'submitted'" class="wq-muted mb-3">{{ t('Waits for: {names}', { names: r.approvers.join(', ') || t('nobody is qualified') }) }}</p>
    <div class="flex flex-wrap items-center gap-2">
      <template v-if="['submitted', 'approved'].includes(r.status) && (r.requester === me || mayApprove || meta?.can_configure)">
        <input v-model="x.note" class="wq-input w-80 max-w-full" :placeholder="t('Reason')" :aria-label="t('Reason')">
        <Button v-if="r.status === 'submitted' && (mayApprove || r.requester === me)" :disabled="!x.note.trim()" :label="t('Send back')" @click="step('send-back', { note: x.note })" />
        <Button :disabled="!x.note.trim()" :label="t('Cancel the request')" @click="step('cancel', { note: x.note })" /></template>
      <Button v-if="r.status === 'approved' && meta?.can_configure" variant="solid" :disabled="!r.items.every((i) => i.done)" :label="t('Close')" @click="step('close', {}, t('Closed.'))" />
    </div>
  </template>
</template>
