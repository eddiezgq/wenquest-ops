<script setup>
// Retained samples (ADR-0069): what is on the shelf, what waits, what is past its time or has to be looked at.
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { label } from '../ui/themes'
import { api } from '../api'
import { t } from '../i18n'

const route = useRoute()
const router = useRouter()
const v = ref(null)
const error = ref('')
const done = ref('')
const show = ref('live')
const q = ref('')
const fresh = () => ({ item_code: '', description: '', lot_no: '', po_no: '', supplier: '', qty: '', place: '', conditions: '', conditions_ok: null, received_on: '', retained_on: '', expires_on: '', no_expiry: false, few_reason: '', note: '' })
const form = ref(null)
const rules = ref(null)
const SHOW = { live: 'On the shelf', waits: 'Waiting for a decision', over: 'Kept long enough', check: 'To be looked at', gone: 'Used up or disposed of', all: 'All' }
const ST = { retained: 'green', 'in use': 'amber', depleted: 'gray', disposed: 'gray' }
let asked = 0
async function load() {
  const mine = ++asked
  try {
    const x = await api(`/api/samples?show=${show.value}&q=${encodeURIComponent(q.value)}`)
    if (mine === asked) { v.value = x; rules.value = JSON.parse(JSON.stringify(x.settings)) }
  } catch (e) { if (mine === asked) error.value = e.message }
}
watch([show, q], load, { immediate: true })
if (route.query.inspection) form.value = { ...fresh(), inspection_id: Number(route.query.inspection), item_code: route.query.item || '', lot_no: route.query.lot || '' }
async function create() {
  error.value = ''
  try {
    const s = await api('/api/samples', { method: 'POST', body: { ...form.value, qty: form.value.qty === '' ? null : Number(form.value.qty) } })
    router.push(`/quality/samples/${s.id}`)
  } catch (e) { error.value = e.message }
}
const num = (x) => (x === '' || x === null ? null : Number(x))
async function saveRules() {
  error.value = ''; done.value = ''
  try {
    await api('/api/sample-settings', { method: 'PUT', body: { min_years: num(rules.value.min_years), after_expiry: num(rules.value.after_expiry), check_months: num(rules.value.check_months), quantities: rules.value.quantities.map((x) => ({ ...x, qty: num(x.qty) })) } })
    await load(); done.value = t('Saved.')
  } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :title="t('Retained samples')" :crumbs="[{ label: t('Incoming inspection'), to: '/quality/iqc' }]">
    <a href="/api/quality-logs/retained-samples.xlsx" class="wq-link text-sm">{{ t('Log (Excel)') }}</a>
    <Button v-if="v?.can_edit" data-help="samples-new" variant="solid" icon-left="lucide-plus" :label="t('Put a sample away')" @click="form = form ? null : fresh()" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 text-base text-ink-green-7">{{ done }}</p>
  <form v-if="form && v" data-help="samples-form" class="wq-panel mb-5 grid gap-3 p-5 md:grid-cols-4" @submit.prevent="create">
    <label v-for="[k, name] in [['item_code', 'Item'], ['lot_no', 'Lot number'], ['po_no', 'Purchase order'], ['supplier', 'Supplier']]" :key="k" class="wq-field">{{ t(name) }}<input v-model="form[k]" class="wq-input" :placeholder="form.inspection_id && !['item_code', 'lot_no'].includes(k) ? t('from the inspection') : ''"></label>
    <label class="wq-field md:col-span-2">{{ t('Description') }}<input v-model="form.description" class="wq-input"></label>
    <label class="wq-field">{{ t('Quantity') }}<input v-model="form.qty" type="number" min="1" class="wq-input"></label>
    <label class="wq-field">{{ t('Where they are') }}<input v-model="form.place" class="wq-input"></label>
    <label class="wq-field">{{ t('Stored') }}<select v-model="form.conditions" class="wq-select"><option value="" /><option v-for="(name, k) in v.condition_names" :key="k" :value="k">{{ name }}</option></select></label>
    <label class="wq-field">{{ t('Storage as required?') }}<select v-model="form.conditions_ok" class="wq-select"><option :value="null">{{ t('not checked') }}</option><option :value="true">{{ t('yes') }}</option><option :value="false">{{ t('no') }}</option></select></label>
    <label class="wq-field">{{ t('Received on') }}<input v-model="form.received_on" type="date" class="wq-input"></label>
    <label class="wq-field">{{ t('Put away on') }}<input v-model="form.retained_on" type="date" class="wq-input"></label>
    <label class="wq-field">{{ t('Expires on') }}<input v-model="form.expires_on" type="date" class="wq-input" :disabled="form.no_expiry" :placeholder="form.inspection_id ? t('from the inspection') : ''"></label>
    <label class="flex items-center gap-2 self-end pb-2 text-sm"><input v-model="form.no_expiry" type="checkbox" class="form-checkbox">{{ t('It has no expiry date') }}</label>
    <label class="wq-field md:col-span-2">{{ t('Why fewer than the company keeps (if so)') }}<input v-model="form.few_reason" class="wq-input"></label>
    <label class="wq-field md:col-span-4">{{ t('Note') }}<input v-model="form.note" class="wq-input"></label>
    <div><Button type="submit" variant="solid" :label="t('Put away')" /></div>
  </form>
  <section v-if="v" data-help="samples-list" class="wq-panel p-5">
    <div class="mb-3 flex flex-wrap items-center gap-2"><Button v-for="(name, k) in SHOW" :key="k" size="sm" :variant="show === k ? 'solid' : 'subtle'" :theme="k !== show && v.counts[k] && ['over', 'check', 'waits'].includes(k) ? 'red' : 'gray'" :label="`${t(name)} ${v.counts[k]}`" @click="show = k" />
      <input v-model="q" class="wq-input w-56" :placeholder="t('Item, lot, place…')"></div>
    <p v-if="!v.samples.length" class="wq-muted">{{ t('None.') }}</p>
    <div v-else class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Number') }}</th><th>{{ t('Item') }}</th><th>{{ t('Lot number') }}</th><th>{{ t('Left') }}</th><th>{{ t('Where they are') }}</th><th>{{ t('Keep until') }}</th><th>{{ t('Status') }}</th></tr></thead>
      <tbody><tr v-for="s in v.samples" :key="s.id"><td class="whitespace-nowrap"><RouterLink :to="`/quality/samples/${s.id}`" class="font-medium text-ink-gray-9 hover:underline">{{ s.name }}</RouterLink></td><td>{{ s.item_code }}</td><td>{{ s.lot_no }}</td>
        <td>{{ s.left }} / {{ s.qty }}</td><td>{{ s.place }}</td><td class="whitespace-nowrap">{{ s.keep_until || t('not known') }}</td>
        <td><Badge :theme="ST[s.state]" :label="t(label(s.state))" /> <Badge v-if="s.waits" theme="amber" :label="t('waiting for a decision')" /> <Badge v-if="s.over" theme="blue" :label="t('kept long enough')" /> <Badge v-if="s.check_late" theme="red" :label="t('to be looked at')" /></td></tr></tbody></table></div>
    <p v-if="v.found > v.samples.length" class="wq-muted mt-2">{{ t('The first {n} of {all}. Search to narrow it down.', { n: v.samples.length, all: v.found }) }}</p>
    <p class="mt-3 text-sm"><RouterLink to="/system/registers/retained_samples" class="wq-link">{{ t('The old register') }}</RouterLink></p>
  </section>
  <details v-if="v?.can_decide && rules" data-help="samples-rules" class="wq-panel mt-6 p-5"><summary class="cursor-pointer text-base font-medium">{{ t('How long and how many') }}</summary>
    <p class="wq-muted mb-3 mt-1 max-w-3xl">{{ t('From your own procedure. A sample is kept until the later of the two periods. Without an expiry date, and without a note that it has none, that day is not known.') }}</p>
    <div class="grid gap-3 md:grid-cols-3"><label class="wq-field">{{ t('Years kept at least') }}<input v-model="rules.min_years" type="number" min="0" max="50" class="wq-input"></label>
      <label class="wq-field">{{ t('Years after the expiry date') }}<input v-model="rules.after_expiry" type="number" min="0" max="50" class="wq-input"></label>
      <label class="wq-field">{{ t('Looked at every (months; empty: not asked)') }}<input v-model="rules.check_months" type="number" min="1" max="60" class="wq-input"></label></div>
    <h3 class="mb-1 mt-4 text-base font-medium">{{ t('Pieces kept of each lot') }}</h3>
    <p class="wq-muted mb-2">{{ t('Items separated by commas; * stands for anything, as in 50*. The first row that fits counts.') }}</p>
    <div v-for="(x, i) in rules.quantities" :key="i" class="mb-2 flex flex-wrap gap-2"><input v-model="x.name" class="wq-input w-52" :placeholder="t('Product')"><input v-model="x.items" class="wq-input min-w-60 grow" :placeholder="t('Items')"><input v-model="x.qty" type="number" min="1" class="wq-input w-24" :placeholder="t('Pieces')"><Button size="sm" variant="ghost" :label="t('Remove')" @click="rules.quantities.splice(i, 1)" /></div>
    <Button size="sm" icon-left="lucide-plus" :label="t('Add a product')" @click="rules.quantities.push({ name: '', items: '', qty: '' })" />
    <div class="mt-4"><Button variant="solid" :label="t('Save')" @click="saveRules" /></div></details>
</template>
