<script setup>
// The training matrix (ADR-0052): every document in effect against every person, and bringing in earlier readings.
import { computed, onMounted, ref } from 'vue'
import { Button } from 'frappe-ui'
import { api, apiForm } from '../api'
import { t } from '../i18n'

defineProps({ canConfigure: { type: Boolean, default: false } })
const m = ref(null), error = ref(''), done = ref(''), only = ref(''), busy = ref(false)
const file = ref(null), look = ref(null), input = ref(null)
const S = { current: ['text-ink-green-7', 'read'], soon: ['text-ink-amber-7', 'due soon'], open: ['text-ink-amber-7', 'to read'],
  never: ['text-ink-red-7', 'never read'], overdue: ['font-medium text-ink-red-7', 'overdue'] }
const people = computed(() => (m.value?.people || []).filter((p) => !only.value || p.email === only.value))
const docs = computed(() => (m.value?.docs || []).filter((d) => !only.value || d.cells[only.value].need !== 'no'))
const load = async () => { try { m.value = await api('/api/training-matrix') } catch (e) { error.value = e.message } }
onMounted(load)
async function send(apply) {
  error.value = ''; done.value = ''; busy.value = true
  try {
    const f = new FormData(); f.append('file', file.value); if (apply) f.append('apply', '1')
    const r = await apiForm('/api/training-matrix/import', f)
    if (!apply) { look.value = r; return }
    look.value = null; file.value = null
    done.value = t('Taken: {recorded} earlier readings; {opened} readings opened.', { recorded: r.recorded, opened: r.opened })
    await load()
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
function pick(e) { file.value = e.target.files[0] || null; e.target.value = ''; look.value = null; if (file.value) send(false) }
</script>

<template>
  <section data-help="training-matrix" class="wq-panel p-5">
    <div class="mb-3 flex flex-wrap items-center gap-3">
      <p class="wq-muted max-w-3xl grow">{{ t('Who must read which document, when they last did, and when it is due again. A refresher opens 30 days before it is due.') }}</p>
      <select v-model="only" class="wq-select w-52" :aria-label="t('Person')"><option value="">{{ t('Everyone') }}</option><option v-for="p in m?.people" :key="p.email" :value="p.email">{{ p.name }}</option></select>
      <a href="/api/training-matrix.xlsx" class="wq-link">{{ t('Download (Excel)') }}</a>
      <template v-if="canConfigure"><Button icon-left="lucide-upload" :loading="busy" :label="t('Bring in a matrix')" @click="input.click()" />
        <input ref="input" type="file" accept=".xlsx" class="sr-only" tabindex="-1" aria-hidden="true" @change="pick"></template>
    </div>
    <p v-if="error" class="wq-error mb-3" role="alert">{{ error }}</p>
    <p v-if="done" class="mb-3 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7" role="status">{{ done }}</p>

    <div v-if="look" class="mb-5 rounded-3 border border-outline-gray-2 p-4 text-base">
      <p class="font-medium text-ink-gray-9">{{ t('{file}: {documents} documents, {people} people, {required} required readings, {readings} earlier readings.', { file: file.name, documents: look.documents, people: look.people, required: look.required, readings: look.readings }) }}</p>
      <details v-if="look.problems.length" open class="mt-2"><summary class="cursor-pointer text-ink-amber-7">{{ t('{n} rows are not taken', { n: look.rows_left }) }}</summary>
        <ul class="ms-5 mt-1 max-h-60 list-disc overflow-auto text-sm"><li v-for="x in look.problems" :key="x.why">{{ x.why }} <span class="text-ink-gray-5">({{ x.sheet }}, {{ x.rows > 1 ? t('{n} rows from row {row}', { n: x.rows, row: x.row }) : t('row {row}', { row: x.row }) }})</span></li></ul></details>
      <details v-if="look.other_revision.length" class="mt-2"><summary class="cursor-pointer text-ink-amber-7">{{ t('{n} readings are of another revision than the one in effect', { n: look.other_revision.length }) }}</summary>
        <ul class="ms-5 mt-1 max-h-60 list-disc overflow-auto text-sm"><li v-for="x in look.other_revision" :key="x.row">{{ x.number }}, {{ x.person }}: {{ t('read {read}, in effect {current}', { read: x.read, current: x.current || '–' }) }}</li></ul></details>
      <p class="wq-muted mt-2 max-w-3xl">{{ t('They are kept as recorded from this file, in your name, not as signed by the person.') }}</p>
      <div class="mt-3 flex gap-2"><Button variant="solid" :loading="busy" :label="t('Take them over')" @click="send(true)" /><Button variant="ghost" :label="t('Cancel')" @click="look = null" /></div>
    </div>

    <p v-if="m && !docs.length" class="wq-muted">{{ t('No document in effect yet.') }}</p>
    <div v-else-if="m" class="max-h-[70vh] overflow-auto"><table class="wq-table text-sm">
      <thead class="sticky top-0 z-10 bg-surface-white"><tr><th>{{ t('Document') }}</th><th>{{ t('Risk category') }}</th><th>{{ t('Every (months)') }}</th>
        <th v-for="p in people" :key="p.email" class="whitespace-nowrap">{{ p.name }}<div class="font-normal text-ink-gray-5">{{ t('{n} to read', { n: p.required }) }}<span v-if="p.overdue" class="text-ink-red-7"> · {{ t('{n} overdue', { n: p.overdue }) }}</span></div></th></tr></thead>
      <tbody><tr v-for="d in docs" :key="d.id">
        <td class="min-w-60"><RouterLink :to="`/documents/${d.id}`" class="wq-link font-medium">{{ d.number || d.title }}</RouterLink> <span class="text-ink-gray-6">{{ d.number ? d.title : '' }} {{ d.revision }}</span></td>
        <td>{{ d.risk_category || '–' }}</td><td>{{ d.refresh_months || '–' }}</td>
        <td v-for="p in people" :key="p.email" class="whitespace-nowrap"><template v-if="d.cells[p.email].need === 'yes'"><span :class="S[d.cells[p.email].state][0]">{{ t(S[d.cells[p.email].state][1]) }}</span><div class="text-ink-gray-5">{{ d.cells[p.email].next || d.cells[p.email].last || '' }}</div></template>
          <span v-else class="text-ink-gray-4">{{ d.cells[p.email].need === 'as_needed' ? t('as needed') : '–' }}</span></td></tr></tbody></table></div>
  </section>
</template>
