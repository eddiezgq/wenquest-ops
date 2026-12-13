<script setup>
// Lot genealogy (ADR-0042 §2): record a move by scanning the lot labels (a scanner types into the focused field),
// trace a lot forward or backward, and see the smallest recall set. One screen, scan first; works at phone width.
import { nextTick, ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const home = ref(null)
const error = ref('')
const done = ref('')
const busy = ref(false)
const KIND_LABEL = { issue: 'Issue to production', split: 'Split', merge: 'Merge', rework: 'Rework', substitute: 'Substitute', scrap: 'Scrap' }
const blank = () => ({ kind: 'issue', from_item: '', from_lot: '', to_item: '', to_lot: '', qty: '', route: '', substitute_id: '', scanned: true })
const m = ref(blank())
const firstField = ref(null)
const q = ref({ item: '', lot: '' })
const result = ref(null)
const mode = ref('')

async function act(fn) {
  error.value = ''; done.value = ''; busy.value = true
  try { await fn() } catch (e) { error.value = e.message } finally { busy.value = false }
}
const load = () => act(async () => { home.value = await api('/api/lots') })
load()
// a scanner ends with Enter: go to the next field instead of submitting early
function next(e) {
  const fields = [...e.target.form.querySelectorAll('input:not([type=checkbox]), select')]
  const i = fields.indexOf(e.target)
  if (i >= 0 && i < fields.length - 1) { e.preventDefault(); fields[i + 1].focus() }
}
const save = () => act(async () => {
  const body = { ...m.value, substitute_id: m.value.substitute_id || null }
  await api('/api/lots/moves', { method: 'POST', body })
  done.value = t('Recorded.')
  const keep = { kind: m.value.kind, to_item: m.value.to_item, to_lot: m.value.to_lot }
  m.value = { ...blank(), ...keep }
  await load()
  await nextTick(); firstField.value?.focus()
})
const look = (how) => act(async () => {
  mode.value = how
  const p = `item=${encodeURIComponent(q.value.item)}&lot=${encodeURIComponent(q.value.lot)}`
  result.value = how === 'recall' ? await api(`/api/lots/recall?${p}`) : await api(`/api/lots/trace?${p}&direction=${how}`)
})
</script>

<template>
  <PageTop><template #title>{{ t('Lot genealogy') }}</template></PageTop>
  <p class="mb-4 max-w-3xl text-base text-ink-gray-7">{{ t('Scan each move of material: issue, split, merge, rework, substitute, scrap. Tracing and recall are worked out from these moves; a move typed in instead of scanned makes everything after it unknown.') }}</p>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>

  <form v-if="home?.can_edit" data-help="lot-move" class="wq-panel mb-5 grid max-w-xl gap-3 p-5" @submit.prevent="save">
    <label class="wq-field">{{ t('Move') }}
      <select v-model="m.kind" class="wq-input"><option v-for="k in home.kinds" :key="k" :value="k">{{ t(KIND_LABEL[k]) }}</option></select></label>
    <div class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('From item') }}<input ref="firstField" v-model="m.from_item" class="wq-input font-mono" autofocus @keydown.enter="next"></label>
      <label class="wq-field">{{ t('From lot') }}<input v-model="m.from_lot" class="wq-input font-mono" @keydown.enter="next"></label>
    </div>
    <div v-if="m.kind !== 'scrap'" class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('To item') }}<input v-model="m.to_item" class="wq-input font-mono" @keydown.enter="next"></label>
      <label class="wq-field">{{ t('To lot') }}<input v-model="m.to_lot" class="wq-input font-mono" @keydown.enter="next"></label>
    </div>
    <label class="wq-field">{{ t('Quantity') }}<input v-model="m.qty" inputmode="decimal" class="wq-input w-32" @keydown.enter="next"></label>
    <label v-if="m.kind === 'rework'" class="wq-field">{{ t('Rework route') }}<input v-model="m.route" class="wq-input"></label>
    <label v-if="m.kind === 'substitute'" class="wq-field">{{ t('Approved substitution') }}
      <select v-model="m.substitute_id" class="wq-input"><option value="" />
        <option v-for="s in home.substitutes.filter((x) => !x.withdrawn_at)" :key="s.id" :value="s.id">{{ s.substitute }} → {{ s.item_code }}{{ s.for_item ? ' (' + s.for_item + ')' : '' }}</option></select></label>
    <label class="flex items-center gap-2 text-base"><input v-model="m.scanned" type="checkbox"> {{ t('Scanned (untick when typed in)') }}</label>
    <Button type="submit" variant="solid" :label="t('Record the move')" :disabled="busy" />
  </form>

  <section data-help="lot-trace" class="wq-panel mb-5 p-5">
    <h2 class="mb-3 text-lg font-semibold">{{ t('Trace a lot') }}</h2>
    <div class="flex flex-wrap items-end gap-3">
      <label class="wq-field">{{ t('Item') }}<input v-model="q.item" class="wq-input w-36 font-mono"></label>
      <label class="wq-field">{{ t('Lot') }}<input v-model="q.lot" class="wq-input w-36 font-mono"></label>
      <Button :label="t('Forward')" :disabled="!q.item || !q.lot" @click="look('forward')" />
      <Button :label="t('Backward')" :disabled="!q.item || !q.lot" @click="look('backward')" />
      <Button variant="solid" :label="t('Recall set')" :disabled="!q.item || !q.lot" @click="look('recall')" />
    </div>
    <template v-if="result">
      <p v-if="mode === 'recall'" class="mt-4 text-base">{{ t('{c} lots certainly affected, {u} unknown.', { c: result.certain.length, u: result.unknown.length }) }}</p>
      <ul class="mt-3 divide-y divide-outline-gray-1">
        <li v-for="x in [...result.certain.map((y) => ({ ...y, s: 'affected' })), ...result.unknown.map((y) => ({ ...y, s: 'unknown' }))]" :key="x.s + x.item + x.lot" class="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2 text-sm">
          <Badge :theme="x.s === 'affected' ? 'red' : 'orange'" :label="t(x.s)" />
          <span class="font-mono font-medium">{{ x.item }} {{ x.lot }}</span>
          <span v-if="mode === 'recall'" class="font-mono text-ink-gray-6">{{ t('in {i}, out {o}, rest {r}', { i: x.in, o: x.out, r: x.rest ?? '–' }) }}</span>
          <span v-if="x.why" class="w-full text-ink-gray-6">{{ x.why }}</span>
        </li>
      </ul>
    </template>
  </section>

  <section v-if="home" class="wq-panel p-5">
    <h2 class="mb-3 text-lg font-semibold">{{ t('Recent moves') }}</h2>
    <p v-if="!home.moves.length" class="wq-muted">{{ t('None yet.') }}</p>
    <div v-else class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Move') }}</th><th>{{ t('From') }}</th><th>{{ t('To') }}</th><th>{{ t('Quantity') }}</th><th /></tr></thead>
      <tbody><tr v-for="x in home.moves" :key="x.id"><td>{{ t(KIND_LABEL[x.kind]) }}</td><td class="font-mono">{{ x.from_item }} {{ x.from_lot }}</td>
        <td class="font-mono">{{ x.to_item ? x.to_item + ' ' + x.to_lot : '–' }}</td><td>{{ x.qty }}</td>
        <td><Badge v-if="!x.scanned" theme="orange" :label="t('typed')" /></td></tr></tbody></table></div>
  </section>
</template>
