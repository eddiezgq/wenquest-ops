<script setup>
// First articles of deliveries (ADR-0070). They are opened from an incoming inspection.
import { ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const v = ref(null)
const months = ref('')
const error = ref('')
const done = ref('')
const V = { approved: 'green', conditional: 'amber', rejected: 'red' }
async function load() { try { v.value = await api('/api/first-lots'); months.value = v.value.restart_months ?? '' } catch (e) { error.value = e.message } }
load()
async function save() {
  error.value = ''; done.value = ''
  try { await api('/api/first-lot-settings', { method: 'PUT', body: { restart_months: months.value === '' ? null : Number(months.value) } }); done.value = t('Saved.') } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :title="t('First articles of deliveries')" :crumbs="[{ label: t('Incoming inspection'), to: '/quality/iqc' }]" />
  <p v-if="error" class="wq-error mb-4">{{ error }}</p><p v-if="done" class="mb-4 text-base text-ink-green-7">{{ done }}</p>
  <section v-if="v" data-help="first-lots" class="wq-panel p-5">
    <p class="wq-muted mb-3 max-w-3xl">{{ t('The first delivery of a new product, a new supplier or after a change. Open one on the page of an incoming inspection.') }}</p>
    <p v-if="!v.records.length" class="wq-muted">{{ t('None.') }}</p>
    <div v-else class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Number') }}</th><th>{{ t('Supplier') }}</th><th>{{ t('Purchase order') }}</th><th>{{ t('Inspections') }}</th><th>{{ t('Verdict') }}</th></tr></thead>
      <tbody><tr v-for="r in v.records" :key="r.id"><td><RouterLink :to="`/quality/first-lots/${r.id}`" class="font-medium text-ink-gray-9 hover:underline">{{ r.name }}</RouterLink></td><td>{{ r.supplier }}</td><td>{{ r.po_no }}</td><td>{{ r.inspections }}</td>
        <td><Badge v-if="r.verdict" :theme="V[r.verdict]" :label="v.verdicts[r.verdict]" /><Badge v-else :theme="r.status === 'open' ? 'amber' : 'gray'" :label="t(r.status)" /></td></tr></tbody></table></div>
  </section>
  <form v-if="v?.can_decide" class="wq-panel mt-6 flex flex-wrap items-end gap-2 p-5" @submit.prevent="save"><label class="wq-field">{{ t('Say so when the last lot is more than this many months ago (empty: never)') }}<input v-model="months" type="number" min="1" max="120" class="wq-input w-24"></label><Button type="submit" :label="t('Save')" /></form>
</template>
