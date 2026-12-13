<script setup>
// Structured containment of one nonconformance (ADR-0042 §3): where suspect parts are held and how many, what
// happened to them, and the quantity books. A report whose holds do not balance cannot be closed.
import { computed, ref, watch } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { api, apiForm } from '../api'
import { fmt } from '../format'
import { t } from '../i18n'

const props = defineProps({ ncr: { type: Object, required: true } })
const v = ref(null)
const error = ref('')
const hold = ref({ location: '', qty: '', lot_no: '' })
const entry = ref({})          // per hold: { kind, qty, route, note }
const voidWhy = ref({})
const open = computed(() => !['closed', 'cancelled'].includes(props.ncr.status))
const KIND = {
  good: 'Sorted good', rework: 'Sent to rework', scrap: 'Scrapped', return: 'Returned to supplier',
  rework_good: 'Good after rework', rework_scrap: 'Scrapped after rework', count_held: 'Counted: still held',
  count_rework: 'Counted: still in rework', void: 'Voided',
}
const THEME = { balanced: 'green', unbalanced: 'red', unknown: 'amber' }
const STATE = { balanced: 'Balanced', unbalanced: 'Does not balance', unknown: 'Not counted yet' }

async function act(fn) {
  error.value = ''
  try { v.value = await fn() } catch (e) { error.value = e.message }
}
const load = () => act(() => api(`/api/quality/ncrs/${props.ncr.id}/containment`))
watch(() => [props.ncr.id, props.ncr.status], load, { immediate: true })
const e = (id) => (entry.value[id] ||= { kind: 'good', qty: '', route: '', note: '' })
const addHold = () => act(async () => {
  const out = await api(`/api/quality/ncrs/${props.ncr.id}/holds`, { method: 'POST', body: hold.value })
  hold.value = { location: '', qty: '', lot_no: '' }
  return out
})
const addEntry = (h) => act(async () => {
  const out = await api(`/api/quality/holds/${h.id}/entries`, { method: 'POST', body: e(h.id) })
  entry.value[h.id] = { kind: e(h.id).kind, qty: '', route: e(h.id).route, note: '' }
  return out
})
const empty = (h) => act(() => api(`/api/quality/holds/${h.id}/entries`, { method: 'POST', body: { kind: 'count_held', qty: 0 } }))
const voidIt = (x) => act(() => api(`/api/quality/hold-entries/${x.id}/void`, { method: 'POST', body: { reason: voidWhy.value[x.id] || '' } }))
async function addPhoto(ev) {
  const form = new FormData()
  for (const p of ev.target.files) form.append('photos', p)
  ev.target.value = ''
  await act(() => apiForm(`/api/quality/ncrs/${props.ncr.id}/photos`, form))
}
const sumLine = (b) => [
  [t('Held'), b.held], [t('Good'), b.good], [t('To rework'), b.rework], [t('Scrapped'), b.scrap],
  [t('Returned'), b.return], [t('Still held'), b.still_held],
]
const reworkLine = (b) => [
  [t('Good after rework'), b.rework_good], [t('Scrapped after rework'), b.rework_scrap], [t('Still in rework'), b.in_rework],
]
</script>

<template>
  <h2 data-help="ncr-containment" class="wq-h2 mt-8 flex flex-wrap items-center gap-2">{{ t('Containment and quantities') }}
    <Badge v-if="v && v.status !== 'none'" :theme="THEME[v.status]" :label="t(STATE[v.status])" /></h2>
  <p v-if="error" class="wq-error mb-3">{{ error }}</p>
  <div v-if="v" class="grid gap-4">
    <p v-if="!v.holds.length" class="wq-muted">{{ t('No holds recorded. Add where the suspect parts are held and how many; the report then closes only when the quantities balance.') }}</p>
    <section v-for="h in v.holds" :key="h.id" class="wq-panel p-4">
      <div class="flex flex-wrap items-baseline gap-2">
        <h3 class="text-base font-semibold text-ink-gray-9">{{ h.location }}</h3>
        <span v-if="h.lot_no" class="font-mono text-sm text-ink-gray-6">{{ h.lot_no }}</span>
        <Badge :theme="THEME[h.books.status]" :label="t(STATE[h.books.status])" class="ms-auto" />
      </div>
      <dl class="mt-3 grid grid-cols-3 gap-x-4 gap-y-1 text-sm sm:grid-cols-6">
        <div v-for="[k, n] in sumLine(h.books)" :key="k"><dt class="text-ink-gray-5">{{ k }}</dt><dd class="text-base tabular-nums text-ink-gray-9">{{ n === null ? '—' : fmt(n) }}</dd></div>
      </dl>
      <dl v-if="h.books.rework || h.books.rework_good || h.books.rework_scrap" class="mt-2 grid grid-cols-3 gap-x-4 text-sm sm:grid-cols-6">
        <div v-for="[k, n] in reworkLine(h.books)" :key="k"><dt class="text-ink-gray-5">{{ k }}</dt><dd class="text-base tabular-nums text-ink-gray-9">{{ n === null ? '—' : fmt(n) }}</dd></div>
      </dl>
      <ul v-if="h.books.why.length" class="mt-2 text-sm text-ink-red-7"><li v-for="w in h.books.why" :key="w">{{ w }}</li></ul>
      <details class="mt-3"><summary class="cursor-pointer text-sm text-ink-gray-6">{{ t('{n} entries', { n: h.entries.length }) }}</summary>
        <ul class="mt-2 divide-y divide-outline-gray-1 text-sm">
          <li v-for="x in h.entries" :key="x.id" class="flex flex-wrap items-center gap-2 py-1.5" :class="x.voided ? 'text-ink-gray-4 line-through' : ''">
            <span>{{ t(KIND[x.kind]) }}</span><span v-if="x.qty !== null" class="tabular-nums">{{ fmt(x.qty) }}</span>
            <span v-if="x.route" class="text-ink-gray-6">({{ x.route }})</span><span v-if="x.note" class="text-ink-gray-6">— {{ x.note }}</span>
            <span class="ms-auto text-ink-gray-5 no-underline">{{ x.email }}</span>
            <template v-if="v.can_edit && open && x.kind !== 'void' && !x.voided">
              <input v-model="voidWhy[x.id]" class="wq-input h-7 w-40 text-sm" :placeholder="t('Reason to void')">
              <Button size="sm" :label="t('Void')" @click="voidIt(x)" /></template>
          </li>
        </ul></details>
      <form v-if="v.can_edit && open" class="mt-3 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-3" @submit.prevent="addEntry(h)">
        <select v-model="e(h.id).kind" class="wq-select"><option v-for="k in v.kinds" :key="k" :value="k">{{ t(KIND[k]) }}</option></select>
        <input v-model="e(h.id).qty" inputmode="decimal" class="wq-input w-24" :placeholder="t('Quantity')" required>
        <input v-if="e(h.id).kind === 'rework'" v-model="e(h.id).route" class="wq-input w-44" :placeholder="t('Rework route')" required>
        <input v-model="e(h.id).note" class="wq-input w-44" :placeholder="t('Note')">
        <Button type="submit" variant="solid" :label="t('Record')" />
        <Button v-if="h.books.still_held === null" :label="t('Hold area is empty')" @click="empty(h)" />
      </form>
    </section>
    <form v-if="v.can_edit && open" class="flex flex-wrap items-end gap-2" @submit.prevent="addHold">
      <input v-model="hold.location" class="wq-input w-48" :placeholder="t('Held where')" required>
      <input v-model="hold.qty" inputmode="decimal" class="wq-input w-24" :placeholder="t('How many')" required>
      <input v-model="hold.lot_no" class="wq-input w-32 font-mono" :placeholder="t('Lot (if known)')">
      <Button type="submit" icon-left="lucide-plus" :label="t('Add a hold')" />
    </form>
    <div v-if="v.photos.length || (v.can_report && open)" class="flex flex-wrap items-center gap-3">
      <a v-for="p in v.photos" :key="p.id" :href="`/api/quality/ncrs/${ncr.id}/photos/${p.id}`" target="_blank" rel="noopener">
        <img :src="`/api/quality/ncrs/${ncr.id}/photos/${p.id}`" :alt="t('Photo')" class="size-20 rounded-3 border border-outline-gray-2 object-cover"></a>
      <label v-if="v.can_report && open" class="cursor-pointer rounded-3 border border-dashed border-outline-gray-3 px-3 py-2 text-sm text-ink-gray-6">{{ t('Add a photo') }}
        <input type="file" accept="image/*" multiple class="sr-only" @change="addPhoto"></label>
    </div>
  </div>
</template>
