<script setup>
// Work reports (ADR-0042 §2): after a batch of work, scan the lot and say how many good, how many scrap and how long.
// Look a lot up to see its totals per operation. Phone first; a scanner's Enter moves to the next field.
import { nextTick, ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { fmt } from '../format'
import { t } from '../i18n'

const home = ref(null)
const error = ref('')
const done = ref('')
const busy = ref(false)
const blank = () => ({ item_code: '', lot_no: '', operation: '', qty_good: '', qty_scrap: '', minutes: '', machine: '', shift: '', program: '', scanned: true })
const w = ref(blank())
const first = ref(null)
const q = ref({ item: '', lot: '' })
const lot = ref(null)
const why = ref({})

async function act(fn) {
  error.value = ''; done.value = ''; busy.value = true
  try { await fn() } catch (e) { error.value = e.message } finally { busy.value = false }
}
const load = () => act(async () => { home.value = await api('/api/work') })
load()
function next(e) {
  const fields = [...e.target.form.querySelectorAll('input:not([type=checkbox])')]
  const i = fields.indexOf(e.target)
  if (i >= 0 && i < fields.length - 1) { e.preventDefault(); fields[i + 1].focus() }
}
const save = () => act(async () => {
  await api('/api/work', { method: 'POST', body: w.value })
  done.value = t('Reported.')
  const keep = { operation: w.value.operation, machine: w.value.machine, shift: w.value.shift, program: w.value.program }
  w.value = { ...blank(), ...keep }
  home.value = await api('/api/work')
  await nextTick(); first.value?.focus()
})
const look = () => act(async () => {
  lot.value = await api(`/api/work?item=${encodeURIComponent(q.value.item)}&lot=${encodeURIComponent(q.value.lot)}`)
})
const voidIt = (r) => act(async () => {
  await api(`/api/work/${r.id}/void`, { method: 'POST', body: { reason: why.value[r.id] || '' } })
  home.value = await api('/api/work')
  if (lot.value) await look()
})
const pct = (x) => x === null ? '—' : `${(x * 100).toFixed(1)}%`
</script>

<template>
  <PageTop><template #title>{{ t('Work reports') }}</template></PageTop>
  <p class="mb-4 max-w-xl text-base text-ink-gray-7">{{ t('After each batch of work: scan the lot, say how many good, how many scrap and how many minutes.') }}</p>
  <p v-if="error" class="wq-error mb-4 max-w-xl">{{ error }}</p>
  <p v-if="done" class="mb-4 max-w-xl rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>

  <form v-if="home?.can_report" data-help="work-report" class="wq-panel mb-5 grid max-w-xl gap-3 p-5" @submit.prevent="save">
    <div class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('Item') }}<input ref="first" v-model="w.item_code" class="wq-input font-mono" autofocus required @keydown.enter="next"></label>
      <label class="wq-field">{{ t('Lot') }}<input v-model="w.lot_no" class="wq-input font-mono" required @keydown.enter="next"></label>
    </div>
    <label class="wq-field">{{ t('Shop operation') }}<input v-model="w.operation" class="wq-input" required @keydown.enter="next"></label>
    <div class="grid grid-cols-3 gap-3">
      <label class="wq-field">{{ t('Good') }}<input v-model="w.qty_good" inputmode="decimal" class="wq-input" required @keydown.enter="next"></label>
      <label class="wq-field">{{ t('Scrap') }}<input v-model="w.qty_scrap" inputmode="decimal" class="wq-input" @keydown.enter="next"></label>
      <label class="wq-field">{{ t('Minutes') }}<input v-model="w.minutes" inputmode="decimal" class="wq-input" @keydown.enter="next"></label>
    </div>
    <div class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('Machine') }}<input v-model="w.machine" class="wq-input" @keydown.enter="next"></label>
      <label class="wq-field">{{ t('Shift') }}<input v-model="w.shift" class="wq-input" @keydown.enter="next"></label>
    </div>
    <label class="wq-field">{{ t('Program (number or hash, if CNC)') }}<input v-model="w.program" class="wq-input font-mono" placeholder="O1001"></label>
    <label class="flex items-center gap-2 text-base"><input v-model="w.scanned" type="checkbox"> {{ t('Scanned (untick when typed in)') }}</label>
    <Button type="submit" variant="solid" size="lg" :label="t('Submit work report')" :disabled="busy" />
  </form>

  <section data-help="work-lot" class="wq-panel mb-5 max-w-3xl p-5">
    <h2 class="mb-3 text-lg font-semibold">{{ t('A lot, per operation') }}</h2>
    <form class="flex flex-wrap items-end gap-3" @submit.prevent="look">
      <label class="wq-field">{{ t('Item') }}<input v-model="q.item" class="wq-input w-36 font-mono"></label>
      <label class="wq-field">{{ t('Lot') }}<input v-model="q.lot" class="wq-input w-36 font-mono"></label>
      <Button type="submit" :label="t('Show')" />
    </form>
    <table v-if="lot?.summary" class="mt-4 w-full text-sm">
      <thead class="text-ink-gray-5"><tr><th class="py-1 text-start font-normal">{{ t('Shop operation') }}</th><th class="text-end font-normal">{{ t('Good') }}</th>
        <th class="text-end font-normal">{{ t('Scrap') }}</th><th class="text-end font-normal">{{ t('Scrap share') }}</th><th class="text-end font-normal">{{ t('Min / good piece') }}</th></tr></thead>
      <tbody class="tabular-nums">
        <tr v-for="o in lot.summary.operations" :key="o.operation" class="border-t border-outline-gray-1">
          <td class="py-1.5">{{ o.operation }} <Badge v-if="o.typed" theme="amber" :label="t('{n} typed', { n: o.typed })" /></td>
          <td class="text-end">{{ fmt(o.good) }}</td><td class="text-end">{{ fmt(o.scrap) }}</td><td class="text-end">{{ pct(o.scrap_share) }}</td>
          <td class="text-end">{{ o.minutes_per_good === null ? (o.no_time ? t('unknown ({n} no time)', { n: o.no_time }) : '—') : fmt(o.minutes_per_good) }}</td></tr>
        <tr v-if="!lot.summary.operations.length"><td colspan="5" class="wq-muted py-2">{{ t('No work reported for this lot.') }}</td></tr>
      </tbody>
    </table>
    <ul v-if="lot?.programs?.length" class="mt-3 grid gap-1 text-sm">
      <li v-for="p in lot.programs" :key="p.operation + (p.program_sha256 || '')">
        {{ p.operation }}: <span v-if="p.program_sha256" class="font-mono">{{ p.program_no }} {{ p.program_sha256.slice(0, 16) }}</span>
        <span v-else class="text-ink-amber-7">{{ t('program unknown') }}</span>
        <span class="text-ink-gray-5">· {{ t('{n} reports', { n: p.reports }) }}</span></li>
    </ul>
  </section>

  <h2 class="wq-h2">{{ t('Latest reports') }}</h2>
  <ul class="wq-panel max-w-3xl divide-y divide-outline-gray-1 text-sm">
    <li v-for="r in (lot?.reports || home?.reports || []).filter((x) => !x.voids)" :key="r.id" class="flex flex-wrap items-center gap-2 px-4 py-2" :class="r.voided ? 'text-ink-gray-4 line-through' : ''">
      <span class="font-mono">{{ r.item_code }} {{ r.lot_no }}</span><span>{{ r.operation }}</span>
      <span class="tabular-nums">{{ t('{good} good, {scrap} scrap', { good: fmt(r.qty_good), scrap: fmt(r.qty_scrap) }) }}</span>
      <span v-if="r.minutes !== null" class="tabular-nums text-ink-gray-6">{{ t('{n} min', { n: fmt(r.minutes) }) }}</span>
      <span v-if="r.machine" class="text-ink-gray-6">{{ r.machine }}</span>
      <span class="ms-auto text-ink-gray-5 no-underline">{{ r.email }}</span>
      <template v-if="home?.can_report && !r.voided">
        <input v-model="why[r.id]" class="wq-input h-7 w-36 text-sm" :placeholder="t('Reason to void')"><Button size="sm" :label="t('Void')" @click="voidIt(r)" /></template>
    </li>
  </ul>
</template>
