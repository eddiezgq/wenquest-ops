<script setup>
// An inspection in layers (ADR-0058): each layer's sample, only what is wrong entered as defects, and the inspector
// saying that the whole layer was checked. Measured characteristics are read piece by piece in the slot.
import { computed, reactive, ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { ago } from '../format'
import { t } from '../i18n'

const props = defineProps({ v: { type: Object, required: true }, open: Boolean, busy: { type: String, default: '' }, step: { type: Function, required: true } })
const SEV = { critical: 'red', major: 'amber', minor: 'gray' }
const f = reactive({})             // per layer: what is being entered
const showStruck = ref(false)
const form = (no) => (f[no] ??= { units: '', characteristic: '', defect: '', other: '', severity: '', note: '', n: null, reason: '' })
const checks = (y) => props.v.plan.characteristics.filter((c) => c.layer === y.name && c.kind === 'attribute' && !(props.v.skipped || []).includes(c.name))
const measured = (y) => props.v.plan.characteristics.filter((c) => c.layer === y.name && c.kind === 'measured' && !(props.v.skipped || []).includes(c.name))
const picked = (y) => checks(y).find((c) => c.name === form(y.no).characteristic) || (checks(y).length === 1 ? checks(y)[0] : null)
const known = (y) => picked(y)?.defects || []
const rates = (y) => props.v.rates.filter((r) => r.layer_no === y.no)
const struck = computed(() => props.v.defects.filter((d) => d.struck_by))
const short = (u) => { // [1,2,3,7] -> "1-3, 7"
  const out = []
  for (const x of u) { const l = out[out.length - 1]; if (l && x === l[1] + 1) l[1] = x; else out.push([x, x]) }
  return out.map(([a, b]) => (a === b ? `${a}` : `${a}-${b}`)).join(', ')
}
const wantN = (y) => Number(form(y.no).n ?? y.n)
async function setN(y) {
  if (await props.step('n', { layer: y.no, n: wantN(y), reason: form(y.no).reason })) { form(y.no).n = null; form(y.no).reason = '' }
}
async function add(y) {
  const x = form(y.no); const c = picked(y)
  const other = known(y).length ? x.defect === '*' : true
  const ok = await props.step('defects', { layer: y.no, units: x.units, characteristic: c?.name || '', defect: other ? x.other : x.defect,
    severity: other && x.severity ? x.severity : null, note: x.note })
  if (ok) Object.assign(x, { units: '', note: '', other: '' })
}
const strike = (r) => props.step('strike', { ids: props.v.defects.filter((d) => !d.struck_by && d.layer_no === r.layer_no && d.characteristic === r.characteristic && d.defect === r.defect && d.severity === r.severity).map((d) => d.id) })
const isMeasured = (r) => props.v.plan.characteristics.some((c) => c.name === r.characteristic && c.kind === 'measured')
const result = (y, s) => y.result?.by?.[s]
</script>

<template>
  <section v-for="y in v.layers" :key="y.no" class="layer wq-panel mb-5 p-5" data-help="iqc-layer">
    <div class="mb-2 flex flex-wrap items-center gap-2">
      <h2 class="wq-h2 m-0">{{ y.name }}</h2>
      <span class="text-sm text-ink-gray-6">{{ y.n ? t('{n} sampled', { n: y.n }) : t('how many were sampled is not set yet') }}</span>
      <Badge v-if="y.result" :theme="y.result.ok ? 'green' : 'red'" :label="y.result.ok ? t('accept') : t('reject')" />
      <Badge v-else-if="y.checked_by" theme="green" :label="t('all checked')" />
      <span v-if="y.checked_by" class="text-sm text-ink-gray-5">{{ y.checked_by }} {{ ago(y.checked_at) }}</span>
    </div>
    <p v-if="y.reason" class="mb-2 text-sm text-ink-gray-6">{{ y.planned_n ? t('The plan asks for {n}. Reason for another number: {why}', { n: y.planned_n, why: y.reason }) : t('Number chosen at the inspection: {why}', { why: y.reason }) }}</p>
    <p v-if="y.result" class="mb-2 text-sm">
      <span v-for="s in ['critical', 'major', 'minor']" :key="s" class="me-4">{{ t('{severity}: {failed} failed, {allowed} allowed', { severity: t(`defect::${s}`), failed: result(y, s).failed, allowed: result(y, s).allowed }) }}</span></p>

    <div v-if="open" class="mb-3 flex flex-wrap items-end gap-2">
      <label class="wq-field">{{ t('Sampled') }}<input :value="form(y.no).n ?? y.n ?? ''" type="number" min="1" class="wq-input w-24" @input="form(y.no).n = $event.target.value"></label>
      <label v-if="y.planned_n && wantN(y) !== y.planned_n && form(y.no).n !== null" class="wq-field">{{ t('Why not {n}', { n: y.planned_n }) }}<input v-model="form(y.no).reason" class="wq-input w-72"></label>
      <Button v-if="form(y.no).n !== null && wantN(y) !== y.n" :label="t('Set')" :disabled="!(wantN(y) > 0) || Boolean(y.planned_n && wantN(y) !== y.planned_n && !form(y.no).reason.trim())" :loading="busy === 'n'" @click="setN(y)" />
    </div>

    <p v-if="checks(y).length" class="mb-2 text-sm text-ink-gray-7">{{ t('Check on every unit:') }} <template v-for="(c, i) in checks(y)" :key="c.name">{{ i ? '; ' : '' }}{{ c.name }}<span v-if="c.method" class="text-ink-gray-5"> ({{ c.method }})</span></template></p>

    <table v-if="rates(y).length" class="rates wq-table mb-3 text-sm">
      <thead><tr><th>{{ t('Defect') }}</th><th>{{ t('Severity') }}</th><th>{{ t('Units') }}</th><th>{{ t('Share') }}</th><th v-if="open" /></tr></thead>
      <tbody><tr v-for="r in rates(y)" :key="r.characteristic + r.defect + r.severity">
        <td>{{ r.defect || r.characteristic }}<span v-if="r.defect" class="text-ink-gray-5"> · {{ r.characteristic }}</span></td>
        <td><Badge :theme="SEV[r.severity]" :label="t(`defect::${r.severity}`)" /></td><td>{{ short(r.units) }}</td>
        <td class="whitespace-nowrap">{{ t('{d} of {n}', { d: r.failed, n: r.n }) }} ({{ r.percent }}%)</td>
        <td v-if="open"><Button v-if="!isMeasured(r)" size="sm" variant="ghost" :label="t('Strike out')" :title="t('Entered by mistake: it stays in the record, struck out')" @click="strike(r)" /></td></tr></tbody></table>
    <p v-else-if="checks(y).length" class="wq-muted mb-3">{{ t('No defects entered.') }}</p>

    <form v-if="open && y.n && checks(y).length" class="add mb-3 flex flex-wrap items-end gap-2" @submit.prevent="add(y)">
      <label v-if="checks(y).length > 1" class="wq-field">{{ t('What failed') }}<select v-model="form(y.no).characteristic" class="wq-select w-56" @change="form(y.no).defect = ''"><option value="" />
        <option v-for="c in checks(y)" :key="c.name" :value="c.name">{{ c.name }}</option></select></label>
      <label v-if="known(y).length" class="wq-field">{{ t('Defect') }}<select v-model="form(y.no).defect" class="wq-select w-56"><option value="" />
        <option v-for="d in known(y)" :key="d.name" :value="d.name">{{ d.name }} ({{ t(`defect::${d.severity}`) }})</option><option value="*">{{ t('Another one') }}</option></select></label>
      <template v-if="picked(y) && (!known(y).length || form(y.no).defect === '*')">
        <label class="wq-field">{{ t('In your words') }}<input v-model="form(y.no).other" class="wq-input w-56"></label>
        <label class="wq-field">{{ t('Severity') }}<select v-model="form(y.no).severity" class="wq-select"><option value="">{{ t('as in the plan ({severity})', { severity: t(`defect::${picked(y).severity}`) }) }}</option>
          <option v-for="s in ['critical', 'major', 'minor']" :key="s" :value="s">{{ t(`defect::${s}`) }}</option></select></label></template>
      <label class="wq-field">{{ t('On units') }}<input v-model="form(y.no).units" class="wq-input w-40" :placeholder="t('1-15, 20')"></label>
      <label class="wq-field">{{ t('Note') }}<input v-model="form(y.no).note" class="wq-input w-56"></label>
      <Button type="submit" :label="t('Add the defect')" :disabled="!form(y.no).units.trim() || !picked(y) || (known(y).length > 0 && !form(y.no).defect)" :loading="busy === 'defects'" />
    </form>

    <slot v-if="measured(y).length && y.n" name="measured" :layer="y" :chars="measured(y)" />

    <label v-if="open && y.n" class="checked flex items-center gap-2 text-base"><input type="checkbox" class="form-checkbox" :checked="Boolean(y.checked_by)" :disabled="Boolean(busy)" @change="step('checked', { layer: y.no, checked: $event.target.checked })">
      {{ t('All {n} were checked; what is not listed as a defect is good', { n: y.n }) }}</label>
  </section>
  <p v-if="struck.length" class="mb-5 text-sm text-ink-gray-5"><a href="#" class="wq-link" @click.prevent="showStruck = !showStruck">{{ t('{n} entries struck out', { n: struck.length }) }}</a>
    <template v-if="showStruck"><span v-for="d in struck" :key="d.id" class="block">{{ t('unit {n}', { n: d.sample }) }}: {{ d.defect || d.characteristic }} ({{ d.struck_by }} {{ ago(d.struck_at) }})</span></template></p>
</template>
