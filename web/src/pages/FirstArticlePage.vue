<script setup>
// A first article inspection report (ADR-0038 38b): form 1 the part, form 2 materials / special processes / tests,
// form 3 one result per characteristic, judged by code. Signed with your password, then frozen; void with a reason.
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import Trail from '../ui/Trail.vue'
import { api } from '../api'
import { t } from '../i18n'

const route = useRoute()
const v = ref(null)
const error = ref('')
const busy = ref(false)
const pw = ref('')
const voidWhy = ref('')
const f1 = ref({})
const f2 = ref({ materials: [], processes: [], tests: [] })
const res = ref({})
const REASONS = ['new_part', 'design_change', 'new_supplier', 'process_change', 'new_location', 'lapse', 'other']
const reasonLabel = { new_part: 'New part', design_change: 'Design change', new_supplier: 'New supplier', process_change: 'Process change', new_location: 'New location', lapse: 'Two years without production', other: 'Other' }
const F2 = { materials: ['name', 'spec', 'cert', 'supplier', 'lot'], processes: ['name', 'spec', 'cert', 'supplier'], tests: ['name', 'procedure', 'result', 'report'] }
const F2_TITLE = { materials: 'Raw materials', processes: 'Special processes', tests: 'Functional tests' }
const F2_LABEL = { name: 'Name', spec: 'Specification', cert: 'Certificate', supplier: 'Supplier', lot: 'Lot', procedure: 'Procedure', result: 'Result', report: 'Report' }
const judgedTheme = { pass: 'green', fail: 'red', unknown: 'gray' }
const draft = computed(() => v.value?.status === 'draft' && v.value?.can_edit)

async function act(fn) {
  error.value = ''; busy.value = true
  try { await fn() } catch (e) { error.value = e.message } finally { busy.value = false }
}
function take(x) {
  v.value = x
  f1.value = { serial: x.serial, supplier: x.supplier, reason: x.reason, reason_note: x.reason_note }
  f2.value = JSON.parse(JSON.stringify(x.form2))
  res.value = Object.fromEntries(x.form3.map((l) => [l.no, { value: l.value, gauge: l.gauge }]))
}
const load = () => act(async () => take(await api(`/api/fai/${route.params.id}`)))
watch(() => route.params.id, load, { immediate: true })

function limitText(c) {
  const l = c.limits || {}
  if (l.basis === 'unknown') return t('unknown')
  if (l.basis === 'attribute') return t('pass / fail')
  const f = (x) => (x === null || x === undefined ? '–' : String(+x.toFixed(6)))
  return `${f(l.lsl)} … ${f(l.usl)}`
}
const qifNote = ref('')
const fromQif = (e) => act(async () => {
  const file = e.target.files[0]
  e.target.value = ''
  const r = await fetch(`/api/fai/${v.value.id}/import.qif`, { method: 'POST', body: file, headers: { 'Content-Type': 'application/xml' }, credentials: 'same-origin' })
  const out = await r.json()
  if (!r.ok) throw new Error(out.detail || r.statusText)
  qifNote.value = t('{n} results read from QIF and judged here.', { n: out.entered.length })
    + (out.not_in_report.length ? ' ' + t('Not in this report: {nos}.', { nos: out.not_in_report.join(', ') }) : '')
    + (out.without_value.length ? ' ' + t('No value in the file: {nos}.', { nos: out.without_value.join(', ') }) : '')
  take(out.report)
})
const saveForms = () => act(async () => {
  await api(`/api/fai/${v.value.id}`, { method: 'PUT', body: { ...f1.value, form2: f2.value } })
  await load()
})
const saveResults = () => act(async () => {
  const results = Object.entries(res.value).filter(([, r]) => r.value !== '' || r.gauge).map(([no, r]) => ({ no, ...r }))
  take({ ...(await api(`/api/fai/${v.value.id}/results`, { method: 'POST', body: { results } })), can_edit: v.value.can_edit })
})
const openNcr = () => act(async () => { await api(`/api/fai/${v.value.id}/ncr`, { method: 'POST' }); await load() })
const sign = () => act(async () => { await api(`/api/fai/${v.value.id}/sign`, { method: 'POST', body: { password: pw.value } }); pw.value = ''; await load() })
const voidIt = () => act(async () => { await api(`/api/fai/${v.value.id}/void`, { method: 'POST', body: { reason: voidWhy.value } }); voidWhy.value = ''; await load() })
const addRow = (part) => f2.value[part].push(Object.fromEntries(F2[part].map((k) => [k, ''])))
</script>

<template>
  <template v-if="v">
    <PageTop :crumbs="[{ label: t('Characteristic lists'), to: '/quality/characteristics' }, { label: t('Inspection specification') + ' v' + v.form1.spec_version, to: `/quality/characteristics/spec/${v.spec_id}` }]">
      <template #title>{{ t('First article report') }} {{ v.name }}</template>
    </PageTop>
    <p v-if="error" class="wq-error mb-4">{{ error }}</p>
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <Badge :theme="v.status === 'voided' ? 'gray' : v.status === 'signed' ? 'green' : 'orange'" :label="t(v.status)" />
      <Badge v-if="v.outcome" :theme="judgedTheme[v.outcome]" :label="t(v.outcome)" />
      <span class="text-sm text-ink-gray-6">{{ t('{p} pass, {f} fail, {u} unknown', { p: v.counts.pass, f: v.counts.fail, u: v.counts.unknown }) }}</span>
      <a class="wq-link text-sm" :href="`/api/fai/${v.id}/export.pdf`" target="_blank">PDF</a>
      <a class="wq-link text-sm" :href="`/api/fai/${v.id}/export.xlsx`">Excel</a>
      <a class="wq-link text-sm" :href="`/api/fai/${v.id}/export.qif`">QIF</a>
      <label v-if="draft" data-help="fai-qif" class="wq-link cursor-pointer text-sm">{{ t('Read CMM results (QIF)') }}
        <input type="file" accept=".qif,.xml,application/xml" class="sr-only" @change="fromQif"></label>
    </div>
    <p v-if="qifNote" class="mb-4 rounded-3 border border-outline-gray-2 bg-surface-gray-1 px-3 py-2 text-sm">{{ qifNote }}</p>
    <p v-if="v.status === 'voided'" class="wq-muted mb-4">{{ t('Voided: {why}', { why: v.void_reason }) }}</p>
    <p v-if="v.delta" class="mb-4 text-base text-ink-gray-7">{{ t('A delta first article: only what changed since the earlier drawing revision ({nos}).', { nos: v.delta.nos.join(', ') }) }}</p>
    <p v-if="v.ncr" class="mb-4 text-base">{{ t('Nonconformance report') }}: <RouterLink :to="`/quality/ncr/${v.ncr.id}`" class="wq-link">{{ v.ncr.name }}</RouterLink> ({{ t(v.ncr.status) }})</p>
    <section v-if="v.ncr_proposal && v.can_edit" data-help="fai-ncr" class="wq-panel mb-5 p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('The first article failed: open a nonconformance report') }}</h2>
      <p class="mb-1 font-medium">{{ v.ncr_proposal.title }}</p>
      <pre class="mb-3 whitespace-pre-wrap text-sm text-ink-gray-7">{{ v.ncr_proposal.description }}</pre>
      <Button variant="solid" :label="t('Open the nonconformance report')" :disabled="busy" @click="openNcr" />
    </section>

    <!-- form 1 -->
    <section class="wq-panel mb-5 p-5">
      <h2 class="mb-3 text-lg font-semibold">{{ t('Form 1: the part') }}</h2>
      <dl class="grid grid-cols-[12rem_1fr] gap-x-4 gap-y-2 text-base">
        <dt class="text-ink-gray-6">{{ t('Part code') }}</dt><dd class="font-mono">{{ v.form1.code }} {{ v.form1.name }}</dd>
        <dt class="text-ink-gray-6">{{ t('Drawing no.') }}</dt><dd>{{ v.form1.drawing_no }} {{ v.form1.drawing_rev }}</dd>
        <dt class="text-ink-gray-6">{{ t('Serial or lot') }}</dt><dd><input v-if="draft" v-model="f1.serial" class="wq-input w-48"><span v-else>{{ v.serial }}</span></dd>
        <dt class="text-ink-gray-6">{{ t('Made by') }}</dt><dd><input v-if="draft" v-model="f1.supplier" class="wq-input w-72"><span v-else>{{ v.supplier }}</span></dd>
        <dt class="text-ink-gray-6">{{ t('Why a first article') }}</dt>
        <dd><template v-if="draft"><select v-model="f1.reason" class="wq-input"><option v-for="r in REASONS" :key="r" :value="r">{{ t(reasonLabel[r]) }}</option></select>
          <input v-model="f1.reason_note" class="wq-input ms-2 w-72" :placeholder="t('Note')"></template>
          <span v-else>{{ t(reasonLabel[v.reason]) }} {{ v.reason_note }}</span></dd>
      </dl>
    </section>

    <!-- form 2 -->
    <section class="wq-panel mb-5 p-5">
      <h2 class="mb-3 text-lg font-semibold">{{ t('Form 2: materials, special processes and tests') }}</h2>
      <div v-for="(fields, part) in F2" :key="part" class="mb-4">
        <h3 class="mb-2 text-base font-medium">{{ t(F2_TITLE[part]) }}</h3>
        <p v-if="!f2[part].length && !draft" class="wq-muted">{{ t('None yet.') }}</p>
        <table v-if="f2[part].length" class="wq-table text-sm"><thead><tr><th v-for="k in fields" :key="k">{{ t(F2_LABEL[k]) }}</th></tr></thead>
          <tbody><tr v-for="(row, i) in f2[part]" :key="i"><td v-for="k in fields" :key="k"><input v-if="draft" v-model="row[k]" class="wq-input w-40"><span v-else>{{ row[k] }}</span></td></tr></tbody></table>
        <Button v-if="draft" class="mt-2" size="sm" :label="t('Add a row')" @click="addRow(part)" />
      </div>
      <Button v-if="draft" variant="solid" :label="t('Save forms 1 and 2')" :disabled="busy" @click="saveForms" />
    </section>

    <!-- form 3 -->
    <section v-if="v.cam_evidence?.length" data-help="fai-cam" class="wq-panel mb-5 overflow-x-auto p-5">
      <h2 class="mb-1 text-lg font-semibold">{{ t('CAM programs (process verification)') }}</h2>
      <p class="mb-3 text-sm text-ink-gray-6">{{ v.status === 'draft' ? t('The approved programs now; kept as they are when the report is signed.') : t('As they were when the report was signed.') }}</p>
      <table class="wq-table text-sm"><thead><tr><th>{{ t('Program number') }}</th><th>{{ t('Shop operation') }}</th><th>SHA-256</th><th>{{ t('Simulation fingerprint') }}</th><th>{{ t('Approver') }}</th><th>{{ t('Check at the machine') }}</th></tr></thead>
        <tbody><tr v-for="e in v.cam_evidence" :key="e.program_no">
          <td class="font-mono">{{ e.program_no }}</td><td>{{ e.operation }}</td><td class="font-mono">{{ e.program_sha256.slice(0, 16) }}</td>
          <td class="font-mono">{{ e.fingerprint ? e.fingerprint.slice(0, 16) : '—' }}</td><td>{{ e.approved_by }}</td>
          <td>{{ !e.check ? t('not checked yet') : { pass: t('Run'), fail: t('Do not run'), unknown: t('Unknown') }[e.check.result] + ' · ' + e.check.machine }}</td></tr></tbody></table>
    </section>
    <section data-help="fai-form3" class="wq-panel mb-5 overflow-x-auto p-5">
      <h2 class="mb-3 text-lg font-semibold">{{ t('Form 3: characteristics') }}</h2>
      <table class="wq-table text-sm"><thead><tr><th>{{ t('No.') }}</th><th>{{ t('Requirement') }}</th><th>{{ t('CC / SC') }}</th><th>{{ t('Method') }}</th><th>{{ t('Result') }}</th><th>{{ t('Equipment') }}</th><th>{{ t('Judged') }}</th></tr></thead>
        <tbody><tr v-for="l in v.form3" :key="l.no">
          <td class="font-mono">{{ l.no }}</td>
          <td class="whitespace-nowrap">{{ l.characteristic.description }} <span class="font-mono text-ink-gray-6">{{ limitText(l.characteristic) }} {{ l.characteristic.unit }}</span></td>
          <td>{{ l.special }}</td><td class="text-ink-gray-6">{{ l.method }}</td>
          <td><input v-if="draft" v-model="res[l.no].value" class="wq-input w-28 font-mono"><span v-else class="font-mono">{{ l.value }}</span></td>
          <td><input v-if="draft" v-model="res[l.no].gauge" class="wq-input w-36" :placeholder="l.planned_gauge"><span v-else>{{ l.gauge }}</span></td>
          <td><Badge :theme="judgedTheme[l.judged]" :label="t(l.judged)" /> <span v-if="l.why" class="text-xs text-ink-gray-6">{{ l.why }}</span></td>
        </tr></tbody></table>
      <Button v-if="draft" class="mt-3" variant="solid" :label="t('Save results')" :disabled="busy" @click="saveResults" />
    </section>

    <form v-if="draft" class="wq-panel mb-5 flex flex-wrap items-end gap-3 p-5" @submit.prevent="sign">
      <p class="w-full text-sm text-ink-gray-7">{{ t('Sign once every characteristic is judged. The report is then frozen; a mistake is corrected by voiding it and making a new one.') }}</p>
      <label class="wq-field">{{ t('Your password') }}<input v-model="pw" type="password" class="wq-input" autocomplete="current-password"></label>
      <Button type="submit" variant="solid" :label="t('Sign the report')" :disabled="!pw || busy || v.counts.unknown > 0" />
    </form>
    <form v-if="v.status !== 'voided' && v.can_edit" class="wq-panel mb-5 flex flex-wrap items-end gap-3 p-5" @submit.prevent="voidIt">
      <label class="wq-field">{{ t('Void, because') }}<input v-model="voidWhy" class="wq-input w-96"></label>
      <Button type="submit" :label="t('Void')" :disabled="!voidWhy.trim() || busy" />
    </form>
    <Trail class="mt-5" :items="v.signatures" kind="signatures" />
    <Trail class="mt-3" :items="v.history" />
  </template>
  <p v-else-if="error" class="wq-error">{{ error }}</p>
</template>
