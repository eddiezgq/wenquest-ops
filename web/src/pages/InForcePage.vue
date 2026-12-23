<script setup>
// Documents already in force when a company starts (ADR-0046): compare the list with the company's own master list and
// sign once. What was approved before is not approved again; its file, date and original approvals stay as they are.
import { computed, ref, watch } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { label } from '../ui/themes'
import { api } from '../api'
import { ago } from '../format'
import { t } from '../i18n'

const v = ref(null), meta = ref(null)
const error = ref(''), done = ref(''), busy = ref(false)
const chosen = ref(new Set())
const f = ref({ basis: '', accepted: '', password: '', reason: '', alone: '' }), myself = ref(false)
const free = (r) => !r.stops.length && (!r.mine || myself.value)
const ready = computed(() => (v.value?.rows || []).filter(free))
const picked = computed(() => ready.value.filter((r) => chosen.value.has(r.id)))
const remarks = computed(() => picked.value.filter((r) => r.remarks.length).length)
const own = computed(() => picked.value.filter((r) => r.mine).length)
watch(myself, () => { chosen.value = myself.value ? new Set(ready.value.map((r) => r.id)) : new Set() })
const count = computed(() => ({ stops: v.value.rows.filter((r) => r.stops.length).length, mine: v.value.rows.filter((r) => r.mine).length }))
function show(x) { v.value = x; chosen.value = new Set() }
async function load() {
  try { meta.value = await api('/api/docs/meta'); show(await api('/api/docs-in-force')) } catch (e) { error.value = e.message }
}
load()
function toggle(id) { const s = new Set(chosen.value); s.has(id) ? s.delete(id) : s.add(id); chosen.value = s }
async function call(path, body, message) {
  error.value = ''; done.value = ''; busy.value = true
  try { show(await api(path, { method: 'POST', body })); done.value = message } catch (e) { error.value = e.message } finally { busy.value = false; f.value.password = '' }
}
const sign = () => call('/api/docs-in-force', { ids: picked.value.map((r) => r.id), basis: f.value.basis, accepted: f.value.accepted, alone: own.value ? f.value.alone : '', password: f.value.password }, t('Signed. {n} documents are in the library as in force.', { n: picked.value.length }))
async function archive(r) {
  error.value = ''; done.value = ''; busy.value = true
  try {
    await api(`/api/docs/${r.id}/archive`, { method: 'POST', body: { reason: r.obsolete } })
    v.value = await api('/api/docs-in-force'); done.value = t('Kept as obsolete.')
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
const door = (open) => call('/api/docs-in-force/door', { open, reason: f.value.reason }, open ? t('Open again.') : t('Closed. New documents go for approval.')).then(() => { f.value.reason = '' })
</script>

<template>
  <PageTop :crumbs="[{ label: t('Documents'), to: '/documents' }]"><template #title>{{ t('Documents already in force') }}</template></PageTop>
  <p v-if="error" class="wq-error mb-4" role="alert">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7" role="status">{{ done }}</p>

  <template v-if="v && meta">
    <p class="wq-muted mb-4 max-w-3xl">{{ t('For documents approved before you started here, on paper or in another system. They are not approved again: compare this list with your master list, then sign once. Each file is kept as it is, with its own effective date. Someone other than the person who uploaded or confirmed them signs, or that person says why one is enough.') }}</p>
    <p v-if="!v.open" class="mb-4 rounded-3 border border-outline-gray-2 bg-surface-gray-1 px-3 py-2 text-base text-ink-gray-7">{{ t('Closed on {date} by {who}: {reason}. New documents go for approval.', { date: v.door[0].at.slice(0, 10), who: v.door[0].email, reason: v.door[0].reason }) }}</p>

    <p v-if="!v.rows.length" class="wq-muted mb-6">{{ t('No confirmed documents wait here. Import the files and confirm their details first.') }}</p>
    <template v-else>
      <div class="mb-3 flex flex-wrap items-center gap-3">
        <Button v-if="v.can_sign && v.open" :disabled="!ready.length" :label="t('Select the {n} that can be signed', { n: ready.length })" @click="chosen = new Set(ready.map((r) => r.id))" />
        <span v-if="count.stops" class="text-base text-ink-red-7">{{ t('{n} cannot come in yet', { n: count.stops }) }}</span>
        <span v-if="count.mine" class="wq-muted">{{ t('{n} were uploaded or confirmed by you: someone else signs them', { n: count.mine }) }}</span>
        <label v-if="count.mine && v.can_sign && v.open" class="flex items-center gap-2 text-base"><input v-model="myself" type="checkbox" class="form-checkbox">{{ t('I sign them myself: they were approved before') }}</label>
      </div>
      <div data-help="in-force-list" class="in-force wq-panel mb-5 overflow-x-auto">
        <table class="wq-table text-sm">
          <thead><tr><th v-if="v.can_sign && v.open"></th><th>{{ t('Number') }}</th><th>{{ t('Version') }}</th><th>{{ t('Title') }}</th><th>{{ t('Type') }}</th><th>{{ t('Effective date') }}</th><th>{{ t('To note') }}</th></tr></thead>
          <tbody><tr v-for="r in v.rows" :key="r.id">
            <td v-if="v.can_sign && v.open"><input type="checkbox" class="form-checkbox" :aria-label="r.number || r.file" :disabled="!free(r)" :checked="chosen.has(r.id)" @change="toggle(r.id)"></td>
            <td class="whitespace-nowrap font-medium">{{ r.number || '—' }}</td><td>{{ r.revision || '—' }}</td>
            <td><RouterLink :to="`/documents/${r.id}`" class="wq-link">{{ r.title || r.file }}</RouterLink></td>
            <td class="whitespace-nowrap">{{ meta.types[r.doc_type] || label(r.doc_type) }}</td>
            <td class="whitespace-nowrap">{{ r.effective_date || '—' }} <Badge v-if="r.later" theme="blue" :label="t('later')" /></td>
            <td><p v-for="s in r.stops" :key="s" class="text-ink-red-7">{{ s }}</p>
              <Button v-if="r.obsolete && meta.can_edit" size="sm" class="my-1" :label="t('Keep as obsolete')" :disabled="busy" @click="archive(r)" /><p v-for="s in r.remarks" :key="s" class="text-ink-amber-7">{{ s }}</p></td>
          </tr></tbody>
        </table>
      </div>
      <section v-if="v.can_sign && v.open" data-help="in-force-sign" class="wq-panel mb-6 max-w-3xl p-5">
        <h2 class="wq-h2">{{ t('Sign for {n} documents', { n: picked.length }) }}</h2>
        <label class="wq-field">{{ t('Where the original approvals are, and the list you compared with') }}
          <textarea v-model="f.basis" rows="2" class="wq-textarea" :placeholder="t('For example: signed PDF copies in the quality share; master list version 12')" /></label>
        <label v-if="remarks" class="wq-field mt-3">{{ t('{n} have a remark: why they are taken as they are', { n: remarks }) }}
          <textarea v-model="f.accepted" rows="2" class="wq-textarea" /></label>
        <label v-if="own" class="wq-field mt-3">{{ t('{n} you confirmed yourself: why one person is enough (kept with the signature)', { n: own }) }}
          <input v-model="f.alone" class="wq-input" :placeholder="t('For example: approved and in use already; trial of the system')"></label>
        <form class="mt-3 flex flex-wrap items-end gap-2" @submit.prevent="sign">
          <label class="wq-field">{{ t('Your password to sign') }}<input v-model="f.password" type="password" class="wq-input w-56" autocomplete="current-password"></label>
          <Button type="submit" variant="solid" icon-left="lucide-pen-line" :loading="busy" :label="t('Sign')" :disabled="!picked.length || !f.basis.trim() || !f.password || (remarks > 0 && !f.accepted.trim()) || (own > 0 && !f.alone.trim())" />
        </form>
      </section>
    </template>

    <template v-if="v.past.length">
      <h2 class="wq-h2">{{ t('Signed') }}</h2>
      <ul class="wq-panel mb-6 divide-y divide-outline-gray-1 px-4 text-base"><li v-for="p in v.past" :key="p.id" class="py-2">
        {{ t('{n} documents, {who}', { n: p.documents, who: p.signed_by }) }} <span class="text-ink-gray-5">{{ ago(p.signed_at) }} · {{ p.basis }}</span>
        <p v-if="p.accepted" class="text-sm text-ink-gray-6">{{ p.accepted }}</p><p v-if="p.alone" class="text-sm text-ink-gray-6">{{ t('Confirmed and signed by the same person: {reason}', { reason: p.alone }) }}</p></li></ul>
    </template>

    <section v-if="v.can_sign" data-help="in-force-door" class="max-w-3xl">
      <h2 class="wq-h2">{{ v.open ? t('When the library is complete') : t('Open again') }}</h2>
      <p class="wq-muted mb-2">{{ t('Close this page once every document in force is in. From then on a document comes in by approval only. Opening and closing are recorded.') }}</p>
      <div class="flex flex-wrap gap-2">
        <input v-model="f.reason" class="wq-input w-80 max-w-full" :placeholder="t('Reason')" :aria-label="t('Reason')">
        <Button :label="v.open ? t('Close') : t('Open')" :disabled="!f.reason.trim()" @click="door(!v.open)" />
      </div>
    </section>
  </template>
</template>
