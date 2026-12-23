<script setup>
// My reading and document control (ADR-0017, 17d): what I must read and confirm, reviews due, everyone's reading,
// and how often each document type is reviewed.
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import DocSigning from '../components/DocSigning.vue'
import DocAccess from '../components/DocAccess.vue'
import TrainingMatrix from '../components/TrainingMatrix.vue'
import { api } from '../api'
import { ago } from '../format'
import { t } from '../i18n'

const route = useRoute()
const router = useRouter()
const v = ref(null)
const mine = ref([])
const error = ref('')
const done = ref('')
const pw = ref({})
const types = ref({})
const tab = computed({ get: () => route.query.tab || 'mine', set: (x) => router.replace({ query: { tab: x } }) })
const TR = { pending: 'amber', acknowledged: 'green', waived: 'gray', superseded: 'gray', recorded: 'green' }
const name = (x) => [x.number, x.title, x.revision ? t('rev {rev}', { rev: x.revision }) : ''].filter(Boolean).join(' ')

async function load() {
  error.value = ''
  try {
    mine.value = await api('/api/my-reading')
    try { v.value = await api('/api/doc-control') } catch { v.value = null }     // needs documents:view
    if (v.value) types.value = Object.fromEntries(Object.keys(v.value.doc_types).map((k) => [k, { review_months: v.value.types[k]?.review_months ?? '', training_days: v.value.types[k]?.training_days ?? 30, read_first: !!v.value.types[k]?.read_first, controlled: v.value.controlled.includes(k) }]))
  } catch (e) { error.value = e.message }
}
load()
async function ack(x) {
  error.value = ''; done.value = ''
  const p = pw.value[x.id] || ''; pw.value[x.id] = ''
  try { mine.value = await api(`/api/my-reading/${x.id}/acknowledge`, { method: 'POST', body: { password: p } }); done.value = t('Confirmed: you have read {name}.', { name: name(x) }) } catch (e) { error.value = e.message }
}
async function saveType(k) {
  error.value = ''; done.value = ''
  const ty = types.value[k]
  try {
    await api(`/api/doc-types/${k}`, { method: 'POST', body: { review_months: ty.review_months === '' ? null : Number(ty.review_months), training_days: Number(ty.training_days), read_first: ty.read_first, ...(v.value.may_control.includes(k) ? { controlled: ty.controlled } : {}) } })
    done.value = t('Saved.'); await load()
  } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :crumbs="[{ label: t('Documents'), to: '/documents' }]">
    <template #title>{{ t('Reading and review') }}</template>
  </PageTop>
  <nav data-help="reading-tabs" class="tabs -mt-2 mb-5 flex gap-5 overflow-x-auto border-b border-outline-gray-2">
    <a v-for="(l, k) in { mine: t('My reading'), reviews: t('Reviews due'), all: t('Everyone\'s reading'), matrix: t('Training matrix'), types: t('Settings') }" :key="k" href="#"
       v-show="k === 'mine' || v" class="-mb-px whitespace-nowrap border-b-2 pb-2 text-base"
       :class="tab === k ? 'border-outline-gray-9 font-medium text-ink-gray-9' : 'border-transparent text-ink-gray-5 hover:text-ink-gray-8'" @click.prevent="tab = k">{{ l }}</a>
  </nav>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>

  <section v-if="tab === 'mine'" data-help="reading-mine" class="mine wq-panel p-5">
    <p class="wq-muted mb-3">{{ t('Documents you are asked to read. Open each one, read it, then confirm with your password that you have read and understood it.') }}</p>
    <p v-if="!mine.length" class="wq-muted">{{ t('Nothing to read.') }}</p>
    <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Document') }}</th><th>{{ t('Due') }}</th><th>{{ t('Status') }}</th><th /></tr></thead>
      <tbody><tr v-for="x in mine" :key="x.id">
        <td><RouterLink :to="`/documents/${x.document_id}`" class="wq-link">{{ name(x) }}</RouterLink> <Badge v-if="x.round > 1" :label="t('refresher')" /></td>
        <td :class="x.overdue ? 'text-ink-red-7' : ''">{{ x.due }}</td>
        <td><Badge :theme="x.overdue ? 'red' : TR[x.status]" :label="x.overdue ? t('overdue') : t(x.status)" /> <span class="text-ink-gray-5">{{ x.done_at ? ago(x.done_at) : '' }}</span></td>
        <td><div v-if="x.status === 'pending'" class="flex items-center gap-1">
          <input v-model="pw[x.id]" type="password" class="wq-input w-40" :placeholder="t('Your password')" autocomplete="current-password">
          <Button size="sm" variant="solid" :label="t('I have read and understood it')" :disabled="!pw[x.id]" @click="ack(x)" /></div></td></tr></tbody></table>
  </section>

  <section v-if="v && tab === 'reviews'" data-help="reading-reviews" class="wq-panel p-5">
    <p class="wq-muted mb-3">{{ t("Documents in effect whose type is reviewed periodically, by when the next review is due. Record a review on the document's page; someone else approves it.") }}</p>
    <p class="mb-3 flex flex-wrap gap-4"><a href="/api/doc-lists/review-log.xlsx" class="wq-link">{{ t('Review log (Excel)') }}</a><a href="/api/doc-lists/master-list.xlsx" class="wq-link">{{ t('Master list (Excel)') }}</a></p>
    <p v-if="!v.reviews.length" class="wq-muted">{{ t('None.') }}</p>
    <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Document') }}</th><th>{{ t('In effect since') }}</th><th>{{ t('Review due') }}</th><th>{{ t('Waiting') }}</th></tr></thead>
      <tbody><tr v-for="r in v.reviews" :key="r.id">
        <td><RouterLink :to="`/documents/${r.id}`" class="wq-link">{{ name(r) }}</RouterLink></td><td>{{ r.effective_date }}</td>
        <td :class="r.overdue ? 'font-medium text-ink-red-7' : ''">{{ r.overdue ? t('{date} (overdue)', { date: r.due }) : r.due }}</td>
        <td>{{ r.waiting ? t('review by {who}, to approve', { who: r.waiting.reviewed_by }) : '' }}</td></tr></tbody></table>
  </section>

  <section v-if="v && tab === 'all'" data-help="reading-everyone" class="wq-panel p-5">
    <p v-if="!v.training.length" class="wq-muted">{{ t('Nobody has been asked to read anything yet.') }}</p>
    <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Person') }}</th><th>{{ t('Document') }}</th><th>{{ t('Due') }}</th><th>{{ t('Status') }}</th></tr></thead>
      <tbody><tr v-for="x in v.training" :key="x.id"><td>{{ x.email }}</td>
        <td><RouterLink :to="`/documents/${x.document_id}`" class="wq-link">{{ name(x) }}</RouterLink></td>
        <td :class="x.overdue ? 'text-ink-red-7' : ''">{{ x.due }}</td>
        <td><Badge :theme="x.overdue ? 'red' : TR[x.status]" :label="x.overdue ? t('overdue') : t(x.status)" /> <span class="text-ink-gray-5">{{ x.note }}</span></td></tr></tbody></table>
  </section>

  <section v-if="v && tab === 'types'" data-help="reading-settings" class="wq-panel p-5">
    <p class="wq-muted mb-3">{{ t('How often each type of document is reviewed (empty: not periodically) and how many days people have to read a new revision. The starting values are defaults: set them to what your procedure says.') }}</p>
    <table class="wq-table text-sm"><thead><tr><th>{{ t('Type') }}</th><th>{{ t('Review every (months)') }}</th><th>{{ t('Days to read') }}</th><th>{{ t('Read before it takes effect') }}</th><th>{{ t('Needs approval') }}</th><th /></tr></thead>
      <tbody><tr v-for="(l, k) in v.doc_types" :key="k"><td>{{ l }}</td>
        <td><input v-model="types[k].review_months" type="number" min="1" max="120" class="wq-input w-24" :disabled="!v.can_configure"></td>
        <td><input v-model="types[k].training_days" type="number" min="1" max="365" class="wq-input w-24" :disabled="!v.can_configure"></td>
        <td><input v-model="types[k].read_first" type="checkbox" class="form-checkbox" :aria-label="`${l}: ${t('Read before it takes effect')}`" :disabled="!v.can_configure"></td>
        <td><input v-model="types[k].controlled" type="checkbox" class="form-checkbox" :aria-label="`${l}: ${t('Needs approval')}`" :disabled="!v.can_configure || !v.may_control.includes(k)"></td>
        <td><Button v-if="v.can_configure" size="sm" :label="t('Save')" @click="saveType(k)" /></td></tr></tbody></table>
  </section>
  <TrainingMatrix v-if="v && tab === 'matrix'" :can-configure="v.can_configure" />
  <DocSigning v-if="v && tab === 'types'" />
  <DocAccess v-if="v && tab === 'types'" />
</template>
