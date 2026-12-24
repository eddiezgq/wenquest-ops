<script setup>
// The company's rules for complaints (ADR-0067): its risk table, whether it asks if a product is legally a medical
// device, and who reports go to. Nothing is filled in for the company.
import { ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const props = defineProps({ value: { type: Object, required: true } })
const emit = defineEmits(['saved'])
const risk = ref(null)
const ask = ref(false)
const to = ref([])
const error = ref('')
const done = ref('')
watch(() => props.value, (v) => {
  risk.value = v.risk ? JSON.parse(JSON.stringify(v.risk)) : null
  ask.value = v.ask_device; to.value = [...v.recipients]
}, { immediate: true })
const named = (n) => Array.from({ length: n }, () => ({ name: '', text: '' }))
const start = () => { risk.value = { severity: named(3), likelihood: named(3), levels: ['none', 'reason', 'capa'].map((rule) => ({ name: '', rule })), cells: named(3).map(() => ['', '', '']) } }
function add(side) {
  const r = risk.value
  if (side === 'levels') r.levels.push({ name: '', rule: 'none' })
  else r[side].push({ name: '', text: '' })
  if (side === 'severity') r.cells.push(r.likelihood.map(() => ''))
  if (side === 'likelihood') r.cells.forEach((row) => row.push(''))
}
function drop(side) {
  const r = risk.value
  r[side].pop()
  if (side === 'severity') r.cells.pop()
  if (side === 'likelihood') r.cells.forEach((row) => row.pop())
  if (side === 'levels') r.cells = r.cells.map((row) => row.map((x) => (x > r.levels.length ? '' : x)))
}
async function save() {
  error.value = ''; done.value = ''
  try {
    await api('/api/complaint-settings', { method: 'PUT', body: { risk: risk.value, ask_device: ask.value, recipients: to.value.filter((x) => x.trim()) } })
    done.value = t('Saved.'); emit('saved')
  } catch (e) { error.value = e.message }
}
const SIDES = [['severity', 'How bad it is'], ['likelihood', 'How likely it is']]
</script>

<template>
  <section class="wq-panel mt-6 p-5" data-help="complaint-settings">
    <h2 class="wq-h2 mt-0">{{ t('The company\'s rules for complaints') }}</h2>
    <p v-if="error" class="wq-error mb-3">{{ error }}</p><p v-if="done" class="mb-3 text-base text-ink-green-7">{{ done }}</p>
    <details><summary class="cursor-pointer text-base font-medium">{{ t('Risk table') }}</summary>
      <p class="wq-muted mb-3 mt-1 max-w-3xl">{{ t('Copy the table of your own procedure. It decides whether a complaint needs a corrective action. Without a table, no risk is asked.') }}</p>
      <Button v-if="!risk" size="sm" icon-left="lucide-plus" :label="t('Enter a risk table')" @click="start" />
      <template v-else>
        <div v-for="[side, name] in SIDES" :key="side" class="mb-4">
          <p class="mb-1 text-sm font-medium">{{ t(name) }}</p>
          <div v-for="(x, i) in risk[side]" :key="i" class="mb-2 flex flex-wrap gap-2"><input v-model="x.name" class="wq-input w-44" :placeholder="t('Name')"><input v-model="x.text" class="wq-input min-w-60 grow" :placeholder="t('What it means')"></div>
          <Button v-if="risk[side].length < 6" size="sm" variant="ghost" :label="t('Add')" @click="add(side)" /><Button v-if="risk[side].length > 2" size="sm" variant="ghost" :label="t('Remove the last')" @click="drop(side)" />
        </div>
        <p class="mb-1 text-sm font-medium">{{ t('Levels, and what each needs') }}</p>
        <div v-for="(x, i) in risk.levels" :key="i" class="mb-2 flex flex-wrap gap-2"><input v-model="x.name" class="wq-input w-44" :placeholder="t('Name')">
          <select v-model="x.rule" class="wq-select w-80 max-w-full"><option value="none">{{ t('no corrective action is required') }}</option><option value="reason">{{ t('a corrective action, or the reason for none') }}</option><option value="capa">{{ t('a corrective action is required') }}</option></select></div>
        <Button v-if="risk.levels.length < 5" size="sm" variant="ghost" :label="t('Add')" @click="add('levels')" /><Button v-if="risk.levels.length > 2" size="sm" variant="ghost" :label="t('Remove the last')" @click="drop('levels')" />
        <div class="mt-4 overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th /><th v-for="(x, j) in risk.likelihood" :key="j">{{ x.name || j + 1 }}</th></tr></thead>
          <tbody><tr v-for="(row, i) in risk.cells" :key="i"><th>{{ risk.severity[i].name || i + 1 }}</th>
            <td v-for="(_, j) in row" :key="j"><select v-model="row[j]" class="wq-select" :aria-label="`${risk.severity[i].name} × ${risk.likelihood[j].name}`"><option value="" /><option v-for="(lv, k) in risk.levels" :key="k" :value="k + 1">{{ lv.name || k + 1 }}</option></select></td></tr></tbody></table></div>
        <Button class="mt-2" size="sm" variant="ghost" :label="t('Use no risk table')" @click="risk = null" />
      </template>
    </details>
    <label class="mt-4 flex items-center gap-2 text-base"><input v-model="ask" type="checkbox" class="form-checkbox">{{ t('Ask first whether the product is legally a medical device') }}</label>
    <p class="mb-1 mt-4 text-sm font-medium">{{ t('Reports go to') }}</p>
    <div v-for="(_, i) in to" :key="i" class="mb-2 flex gap-2"><input v-model="to[i]" class="wq-input w-72" :placeholder="t('For example the regulator, or the manufacturer')"><Button size="sm" variant="ghost" :label="t('Remove')" @click="to.splice(i, 1)" /></div>
    <Button v-if="to.length < 6" size="sm" icon-left="lucide-plus" :label="t('Add a recipient')" @click="to.push('')" />
    <div class="mt-4"><Button variant="solid" :label="t('Save the rules')" @click="save" /></div>
  </section>
</template>
