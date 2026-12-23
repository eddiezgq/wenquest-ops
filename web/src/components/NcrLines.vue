<script setup>
// The nonconformities of one report (ADR-0059): what is wrong, on how many of which item, what happens with it, and
// how risky using it is. The inspection's counts are shown, not typed.
import { computed, ref, watch } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { t } from '../i18n'

const props = defineProps({ ncr: { type: Object, required: true }, canEdit: Boolean, step: { type: Function, required: true } })
const SEV = { critical: 'red', major: 'amber', minor: 'gray' }
const editing = computed(() => props.canEdit && ['open', 'contained'].includes(props.ncr.status))
const types = computed(() => Object.entries(props.ncr.dispositions).filter(([k, d]) => d.active && k !== 'several'))
const scale = computed(() => props.ncr.nc.scale)
const scores = computed(() => Array.from({ length: scale.value?.max || 5 }, (_, i) => i + 1))
const openId = ref(null)
const f = ref({})
const why = ref('')
const adding = ref(false)
const fresh = () => ({ description: '', requirement: '', severity: '', product: '', item_code: '', failed: '', n: '' })
const a = ref(fresh())
const reason = ref('')
const FIELDS = ['requirement', 'disposition', 'scope', 'instructions', 'pieces', 'lot_reason', 'risk', 'rationale', 'sev', 'occ', 'det']
function toggle(x) {
  if (openId.value === x.id) { openId.value = null; return }
  openId.value = x.id; why.value = ''
  f.value = Object.fromEntries(FIELDS.map((k) => [k, x[k] ?? '']))
}
watch(() => props.ncr.id, () => { openId.value = null; adding.value = false })
const kind = computed(() => props.ncr.dispositions[f.value.disposition] || {})
const rpn = computed(() => (f.value.sev && f.value.occ && f.value.det ? f.value.sev * f.value.occ * f.value.det : null))
const band = computed(() => (rpn.value && scale.value ? scale.value.bands.find((b) => rpn.value <= b.to) : null))
async function save(x) {
  const body = { id: x.id, ...f.value }
  for (const k of ['sev', 'occ', 'det']) body[k] = f.value[k] === '' ? null : Number(f.value[k])
  if (await props.step('lines', body)) openId.value = null
}
async function add() {
  const { item_code, failed, n, ...rest } = a.value
  const rates = item_code ? [{ item_code, failed: Number(failed), n: Number(n) }] : []
  if (await props.step('lines', { ...rest, rates })) { a.value = fresh(); adding.value = false }
}
const withdraw = async (x) => { if (await props.step('withdraw-line', { id: x.id, reason: why.value })) openId.value = null }
const total = (x) => x.rates.reduce((s, r) => ({ failed: s.failed + r.failed, n: s.n + r.n }), { failed: 0, n: 0 })
const pct = (r) => (r.n ? Math.round((1000 * r.failed) / r.n) / 10 : 0)
const live = computed(() => props.ncr.lines.filter((x) => !x.withdrawn))
</script>

<template>
  <section class="lines wq-panel mt-6 p-5" data-help="ncr-lines">
    <h2 class="wq-h2 mt-0">{{ t('Nonconformities') }}</h2>
    <p v-if="!ncr.lines.length" class="wq-muted">{{ t('One problem, described above. If the report covers several, list each with its own disposition.') }}</p>
    <article v-for="x in ncr.lines" :key="x.id" class="border-t border-outline-gray-1 py-3 first:border-t-0" :class="x.withdrawn ? 'text-ink-gray-4' : ''">
      <div class="flex flex-wrap items-center gap-2">
        <span class="font-medium">{{ x.external_no || x.no }}</span>
        <Badge :theme="SEV[x.severity]" :label="t(`defect::${x.severity}`)" />
        <span class="text-base" :class="x.withdrawn ? 'line-through' : 'text-ink-gray-9'">{{ x.description }}</span>
        <Badge v-if="x.disposition" theme="blue" :label="ncr.dispositions[x.disposition]?.name" />
        <span v-if="x.rpn" class="text-sm">RPN {{ x.rpn }}<span v-if="x.band" class="text-ink-gray-5"> · {{ x.band.text }}</span></span>
        <Button v-if="editing && !x.withdrawn" size="sm" class="ms-auto" :label="openId === x.id ? t('panel::Close') : t('Decide')" @click="toggle(x)" />
      </div>
      <p v-if="x.withdrawn" class="mt-1 text-sm">{{ t('Withdrawn: {reason}', { reason: x.withdrawn }) }}</p>
      <template v-else>
        <details v-if="x.rates.length" class="mt-1 text-sm">
          <summary class="cursor-pointer text-ink-gray-7">{{ t('{failed} of {n} units failed ({percent}%), {items} items', { failed: total(x).failed, n: total(x).n, percent: pct(total(x)), items: x.rates.length }) }}</summary>
          <ul class="mt-1 grid gap-x-6 sm:grid-cols-3 lg:grid-cols-4"><li v-for="(r, i) in x.rates" :key="i" :class="r.failed ? '' : 'text-ink-gray-5'">{{ r.item_code }}: {{ r.failed }}/{{ r.n }} ({{ pct(r) }}%)
            <RouterLink v-if="r.inspection_id" :to="`/quality/iqc/${r.inspection_id}`" class="wq-link">{{ t('inspection') }}</RouterLink></li></ul></details>
        <dl v-if="openId !== x.id" class="mt-1 text-sm text-ink-gray-7">
          <template v-for="[k, l] in [['requirement', 'Requirement'], ['scope', 'Valid for'], ['instructions', 'Work instructions'], ['pieces', 'The nonconforming pieces'], ['lot_reason', 'Why the rest may be released'], ['risk', 'Risk'], ['rationale', 'Why scored so']]" :key="k">
            <div v-if="x[k]"><dt class="inline text-ink-gray-5">{{ t(l) }}: </dt><dd class="inline whitespace-pre-line">{{ x[k] }}</dd></div></template></dl>
        <p v-if="ncr.status === 'contained' && x.missing.length" class="missing mt-1 text-sm text-ink-amber-7">{{ t('Still needed: {list}', { list: x.missing.join('; ') }) }}</p>
      </template>

      <form v-if="openId === x.id" class="mt-3 grid max-w-3xl gap-3" @submit.prevent="save(x)">
        <label class="wq-field">{{ t('Requirement') }}<input v-model="f.requirement" class="wq-input"></label>
        <label class="wq-field">{{ t('Disposition') }}<select v-model="f.disposition" class="wq-select"><option value="">{{ t('not decided') }}</option>
          <option v-for="[k, d] in types" :key="k" :value="k">{{ d.requires_approval ? t('{name} (needs approval)', { name: d.name }) : d.name }}</option></select></label>
        <label v-if="kind.deviation" class="wq-field">{{ t('Valid for (a purchase order, or how long)') }}<input v-model="f.scope" class="wq-input"></label>
        <label v-if="kind.instructions" class="wq-field">{{ t('Work instructions') }}<textarea v-model="f.instructions" rows="3" class="wq-textarea" /></label>
        <template v-if="kind.as_is && x.severity === 'critical'">
          <p class="text-sm text-ink-amber-7">{{ t('A critical nonconformity used as it is: say what happens with every nonconforming piece and why the rest may go. Two people sign besides the one who submits.') }}</p>
          <label class="wq-field">{{ t('The nonconforming pieces') }}<textarea v-model="f.pieces" rows="2" class="wq-textarea" /></label>
          <label class="wq-field">{{ t('Why the rest may be released') }}<textarea v-model="f.lot_reason" rows="2" class="wq-textarea" /></label></template>
        <template v-if="scale && kind.deviation">
          <label class="wq-field">{{ t('Risk: what could happen') }}<textarea v-model="f.risk" rows="2" class="wq-textarea" /></label>
          <div class="flex flex-wrap items-end gap-3">
            <label v-for="[k, l] in [['sev', 'How bad (S)'], ['occ', 'How often (O)'], ['det', 'How hard to find (D)']]" :key="k" class="wq-field">{{ t(l) }}
              <select v-model="f[k]" class="wq-select w-24"><option value="" /><option v-for="s in scores" :key="s" :value="s">{{ s }}</option></select></label>
            <p v-if="rpn" class="pb-1 text-base" :class="band?.block ? 'text-ink-red-7' : ''">RPN {{ rpn }}<template v-if="band"> · {{ band.text }}</template></p></div>
          <label class="wq-field">{{ t('Why scored so') }}<textarea v-model="f.rationale" rows="3" class="wq-textarea" /></label></template>
        <div class="flex flex-wrap items-center gap-2"><Button type="submit" variant="solid" :label="t('Save')" />
          <span class="mx-2 h-8 border-s border-outline-gray-2" /><input v-model="why" class="wq-input w-64" :placeholder="t('Reason to withdraw it')"><Button :label="t('Withdraw')" :disabled="!why.trim()" @click="withdraw(x)" /></div>
      </form>
    </article>

    <div v-if="editing" class="mt-3 border-t border-outline-gray-1 pt-4">
      <Button v-if="!adding" size="sm" icon-left="lucide-plus" :label="t('Add a nonconformity')" @click="adding = true" />
      <form v-else class="grid max-w-3xl gap-3" @submit.prevent="add">
        <label class="wq-field">{{ t('What is wrong') }}<textarea v-model="a.description" rows="2" class="wq-textarea" required /></label>
        <label class="wq-field">{{ t('Requirement') }}<input v-model="a.requirement" class="wq-input"></label>
        <div class="flex flex-wrap items-end gap-3">
          <label class="wq-field">{{ t('Severity') }}<select v-model="a.severity" class="wq-select" required><option value="" /><option v-for="s in ['critical', 'major', 'minor']" :key="s" :value="s">{{ t(`defect::${s}`) }}</option></select></label>
          <label class="wq-field">{{ t('Item') }}<input v-model="a.item_code" class="wq-input w-32"></label>
          <label class="wq-field">{{ t('Failed') }}<input v-model="a.failed" type="number" min="0" class="wq-input w-20" :required="Boolean(a.item_code)"></label>
          <label class="wq-field">{{ t('out of') }}<input v-model="a.n" type="number" min="1" class="wq-input w-20" :required="Boolean(a.item_code)"></label></div>
        <div class="flex gap-2"><Button type="submit" variant="solid" :label="t('Add')" /><Button :label="t('Cancel')" @click="adding = false" /></div>
      </form>
    </div>
    <form v-if="canEdit && ncr.status === 'contained' && live.length" class="mt-4 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-4" @submit.prevent="step('disposition-lines', { reason })">
      <label class="wq-field">{{ t('Comment (optional)') }}<input v-model="reason" class="wq-input w-96 max-w-full"></label>
      <Button type="submit" variant="solid" :label="t('Submit all dispositions')" :disabled="live.some((x) => x.missing.length)" />
      <span v-if="live.some((x) => x.missing.length)" class="pb-1 text-sm text-ink-gray-5">{{ t('possible once nothing is missing') }}</span></form>
  </section>
</template>
