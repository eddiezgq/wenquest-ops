<script setup>
// One control plan (ADR-0042 §4): its rows by operation, what still stands between the draft and approval, the
// signature, versions, and - once approved - what it asks of a lot, worked out from the work reports.
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { fmt } from '../format'
import { t } from '../i18n'

const route = useRoute()
const router = useRouter()
const r = ref(null)
const error = ref('')
const done = ref('')
const busy = ref(false)
const x = ref({ password: '', reason: '' })
const ST = { draft: 'gray', approved: 'green', superseded: 'gray', withdrawn: 'gray' }
const FREQ = { pieces: 'Every N pieces', hours: 'Every N hours', shift: 'Once a shift', lot: 'Once a lot', setup: 'First piece after each setup', all: 'Every piece (100 %)' }
const blank = () => ({ op_code: '', op_name: '', machine: '', char_no: '', char_kind: 'product', characteristic: '', special: '', spec: '', method: '', gauge: '', sample_size: '', freq_kind: 'lot', freq_n: '', record: '', reaction: '' })
const row = ref(blank())
const editing = ref(null)          // seq of the row in the form, or null for a new row
const lot = ref('')
const ls = ref(null)
const chk = ref({ row_seq: null, samples: '', result: 'ok', readings: '', open_ncr: false })
const draft = computed(() => r.value?.status === 'draft' && r.value?.can_edit)
const ops = computed(() => {
  const g = []
  for (const x of r.value?.rows || []) {
    const last = g[g.length - 1]
    if (last && last.op === x.op_code) last.rows.push(x)
    else g.push({ op: x.op_code, name: x.op_name, rows: [x] })
  }
  return g
})

async function load() { error.value = ''; try { r.value = await api(`/api/control-plans/${route.params.id}`) } catch (e) { error.value = e.message } }
watch(() => route.params.id, () => { ls.value = null; editing.value = null; row.value = blank(); load() }, { immediate: true })
async function call(path, method, body, message) {
  error.value = ''; done.value = ''; busy.value = true
  try { const v = await api(path, { method, body }); if (v.rows && v.versions) r.value = v; done.value = message || ''; return v } catch (e) { error.value = e.message } finally { busy.value = false }
}
function edit(x) { editing.value = x.seq; row.value = Object.fromEntries(Object.keys(blank()).map((k) => [k, x[k] ?? ''])) }
async function saveRow() {
  const body = { ...row.value, sample_size: row.value.sample_size || null, freq_n: row.value.freq_n || null }
  const ok = editing.value == null
    ? await call(`/api/control-plans/${r.value.id}/rows`, 'POST', body)
    : await call(`/api/control-plans/${r.value.id}/rows/${editing.value}`, 'PATCH', body)
  if (ok) { editing.value = null; row.value = blank() }
}
async function revise() { const v = await call(`/api/control-plans/${r.value.id}/revise`, 'POST'); if (v) router.push(`/quality/control-plans/${v.id}`) }
async function showLot() { error.value = ''; try { ls.value = await api(`/api/control-plans/${r.value.id}/lots/${encodeURIComponent(lot.value.trim())}`) } catch (e) { error.value = e.message } }
async function check() {
  const v = await call(`/api/control-plans/${r.value.id}/checks`, 'POST', { ...chk.value, lot_no: ls.value.lot_no, samples: chk.value.samples || null })
  if (v) { ls.value = v; done.value = v.ncr_id ? t('Recorded; a nonconformance was opened.') : t('Recorded.'); chk.value = { ...chk.value, readings: '', samples: '', open_ncr: false } }
}
const n = (x) => x === null || x === undefined ? '—' : fmt(x)
</script>

<template>
  <div v-if="r">
    <PageTop :crumbs="[{ label: t('Quality'), to: '/quality' }, { label: t('Control plans'), to: '/quality/control-plans' }]">
      <template #title>{{ r.name }} v{{ r.version }} · {{ r.title }}</template>
      <Badge :theme="ST[r.status]" :label="t(r.status)" />
    </PageTop>
    <p v-if="error" class="wq-error mb-4">{{ error }}</p>
    <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>
    <p v-if="r.intact === false" class="wq-error mb-4">{{ t('This control plan no longer matches what was approved.') }}</p>
    <p class="mb-4 text-base text-ink-gray-7"><span class="font-mono">{{ r.item_code }}</span>
      <span v-if="r.flow_chart"> · {{ t('flow chart') }} {{ r.flow_chart }}</span><span v-if="r.fmea"> · PFMEA {{ r.fmea }}</span>
      <span v-if="r.owner"> · {{ t('owner') }} {{ r.owner }}</span></p>

    <div v-if="r.frequency_changes.length" data-help="cp-frequency-changes" class="mb-5 max-w-3xl rounded-3 border border-outline-amber-2 bg-surface-amber-1 p-4 text-sm">
      <p class="mb-1 font-medium text-ink-amber-8">{{ t('How often these are checked differs from version {v}:', { v: r.version - 1 }) }}</p>
      <ul class="list-disc ps-5"><li v-for="c in r.frequency_changes" :key="c.op_code + c.characteristic">{{ c.op_code }} {{ c.characteristic }}: {{ c.was || t('new row') }} → {{ c.now }}</li></ul>
    </div>

    <section data-help="cp-rows" class="wq-panel mb-5 p-5">
      <p v-if="!r.rows.length" class="wq-muted">{{ t('No rows yet.') }}</p>
      <div v-else class="overflow-x-auto"><table class="wq-table text-sm">
        <thead><tr><th>{{ t('Shop operation') }}</th><th>{{ t('Characteristic no.') }}</th><th>{{ t('Characteristic') }}</th><th>{{ t('Special') }}</th><th>{{ t('Specification') }}</th><th>{{ t('Method / gauge') }}</th><th>{{ t('Sample') }}</th><th>{{ t('How often') }}</th><th>{{ t('Record') }}</th><th>{{ t('Reaction plan') }}</th><th v-if="draft" /></tr></thead>
        <tbody v-for="g in ops" :key="g.op + g.name">
          <tr v-for="(x, i) in g.rows" :key="x.seq" :class="editing === x.seq ? 'bg-surface-amber-1' : ''">
            <td v-if="i === 0" :rowspan="g.rows.length" class="align-top font-medium">{{ g.op || '—' }} <span class="font-normal text-ink-gray-6">{{ g.name }}</span></td>
            <td class="font-mono">{{ x.char_no }}</td>
            <td>{{ x.characteristic }} <span class="text-ink-gray-5">{{ x.char_kind === 'process' ? t('(process)') : '' }}</span></td>
            <td><Badge v-if="x.special" theme="red" :label="x.special" /></td>
            <td>{{ x.spec }}</td><td>{{ x.method }}<span v-if="x.gauge" class="text-ink-gray-6"> · {{ x.gauge }}</span></td>
            <td class="tabular-nums">{{ x.freq_kind === 'all' ? t('all') : (x.sample_size || '—') }}</td><td>{{ x.freq_text || '—' }}</td>
            <td>{{ x.record }}</td><td>{{ x.reaction }}</td>
            <td v-if="draft" class="whitespace-nowrap"><Button size="sm" :label="t('Edit')" @click="edit(x)" />
              <Button size="sm" variant="ghost" :label="t('Remove')" @click="call(`/api/control-plans/${r.id}/rows/${x.seq}`, 'DELETE')" /></td>
          </tr></tbody></table></div>

      <form v-if="draft" data-help="cp-row" class="mt-4 grid gap-3 border-t border-outline-gray-1 pt-4 md:grid-cols-6" @submit.prevent="saveRow">
        <h3 class="text-base font-semibold md:col-span-6">{{ editing == null ? t('Add a row') : t('Change row {seq}', { seq: editing }) }}</h3>
        <label class="wq-field">{{ t('Operation no.') }}<input v-model="row.op_code" class="wq-input"></label>
        <label class="wq-field md:col-span-2">{{ t('Shop operation') }}<input v-model="row.op_name" class="wq-input"></label>
        <label class="wq-field">{{ t('Machine') }}<input v-model="row.machine" class="wq-input"></label>
        <label class="wq-field">{{ t('Characteristic no.') }}<input v-model="row.char_no" class="wq-input font-mono"></label>
        <label class="wq-field">{{ t('Kind') }}<select v-model="row.char_kind" class="wq-select"><option value="product">{{ t('Product') }}</option><option value="process">{{ t('Process') }}</option></select></label>
        <label class="wq-field md:col-span-2">{{ t('Characteristic') }}<input v-model="row.characteristic" class="wq-input"></label>
        <label class="wq-field">{{ t('Special') }}<select v-model="row.special" class="wq-select"><option value="" /><option>CC</option><option>SC</option></select></label>
        <label class="wq-field md:col-span-3">{{ t('Specification') }}<input v-model="row.spec" class="wq-input"></label>
        <label class="wq-field md:col-span-2">{{ t('Method') }}<input v-model="row.method" class="wq-input"></label>
        <label class="wq-field">{{ t('Gauge') }}<input v-model="row.gauge" class="wq-input"></label>
        <label class="wq-field">{{ t('Sample size') }}<input v-model="row.sample_size" inputmode="numeric" class="wq-input" :disabled="row.freq_kind === 'all'"></label>
        <label class="wq-field md:col-span-2">{{ t('How often') }}<select v-model="row.freq_kind" class="wq-select"><option v-for="(l, k) in FREQ" :key="k" :value="k">{{ t(l) }}</option></select></label>
        <label v-if="['pieces', 'hours'].includes(row.freq_kind)" class="wq-field">{{ row.freq_kind === 'pieces' ? t('N pieces') : t('N hours') }}<input v-model="row.freq_n" inputmode="decimal" class="wq-input"></label>
        <label class="wq-field md:col-span-2">{{ t('Record') }}<input v-model="row.record" class="wq-input"></label>
        <label class="wq-field md:col-span-6">{{ t('Reaction plan') }}<input v-model="row.reaction" class="wq-input" :placeholder="t('e.g. stop, hold the lot since the last good check, open an NCR')"></label>
        <div class="flex gap-2 md:col-span-6"><Button type="submit" variant="solid" :label="editing == null ? t('Add') : t('Save')" :disabled="busy" />
          <Button v-if="editing != null" :label="t('Cancel')" @click="editing = null; row = blank()" /></div>
      </form>
    </section>

    <section v-if="r.status === 'approved'" data-help="cp-lot" class="wq-panel mb-5 p-5">
      <h2 class="mb-1 text-lg font-semibold">{{ t('Checks for a lot') }}</h2>
      <p class="mb-3 text-sm text-ink-gray-6">{{ t('What the plan asks for is worked out from the work reports of each operation; a row whose operation has none is unknown.') }}</p>
      <form class="mb-4 flex flex-wrap items-end gap-2" @submit.prevent="showLot">
        <label class="wq-field">{{ t('Lot') }}<input v-model="lot" class="wq-input w-40 font-mono"></label><Button type="submit" :label="t('Show')" :disabled="!lot.trim()" /></form>
      <div v-if="ls" class="overflow-x-auto"><table class="wq-table text-sm">
        <thead><tr><th>{{ t('Shop operation') }}</th><th>{{ t('Characteristic') }}</th><th>{{ t('How often') }}</th><th class="text-end">{{ t('To check') }}</th><th class="text-end">{{ t('Checked') }}</th><th class="text-end">{{ t('Behind') }}</th><th class="text-end">{{ t('Not OK') }}</th></tr></thead>
        <tbody><tr v-for="x in ls.rows" :key="x.seq" :class="x.not_ok ? 'bg-surface-red-1' : ''">
          <td>{{ x.op_code }}</td><td>{{ x.characteristic }} <Badge v-if="x.special" theme="red" :label="x.special" /></td><td>{{ x.freq_text }}</td>
          <td class="text-end tabular-nums" :title="x.why">{{ x.due_samples === null ? t('unknown') : n(x.due_samples) }}</td>
          <td class="text-end tabular-nums">{{ n(x.done_samples) }}</td>
          <td class="text-end tabular-nums" :class="x.behind ? 'font-semibold text-ink-red-7' : ''">{{ x.behind === null ? '—' : n(x.behind) }}</td>
          <td class="text-end tabular-nums">{{ x.not_ok || '' }}</td></tr></tbody></table></div>
      <form v-if="ls && ls.can_check" class="mt-4 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-4" @submit.prevent="check">
        <label class="wq-field">{{ t('Row') }}<select v-model="chk.row_seq" class="wq-select" required><option v-for="x in ls.rows" :key="x.seq" :value="x.seq">{{ x.op_code }} {{ x.characteristic }}</option></select></label>
        <label class="wq-field">{{ t('Pieces checked') }}<input v-model="chk.samples" inputmode="numeric" class="wq-input w-24" :placeholder="t('the sample size')"></label>
        <label class="wq-field">{{ t('Result') }}<select v-model="chk.result" class="wq-select"><option value="ok">{{ t('OK') }}</option><option value="not_ok">{{ t('Not OK') }}</option></select></label>
        <label class="wq-field">{{ t('Readings') }}<input v-model="chk.readings" class="wq-input w-44"></label>
        <label v-if="chk.result === 'not_ok' && r.can_edit" class="flex items-center gap-2 pb-2 text-sm"><input v-model="chk.open_ncr" type="checkbox"> {{ t('Open a nonconformance') }}</label>
        <Button type="submit" variant="solid" :label="t('Record the check')" :disabled="busy || !chk.row_seq" />
      </form>
      <p v-if="ls && chk.result === 'not_ok' && chk.row_seq" class="mt-2 text-sm text-ink-red-7">{{ t('Reaction plan') }}: {{ ls.rows.find((x) => x.seq === chk.row_seq)?.reaction }}</p>
    </section>

    <section v-if="r.status === 'draft' || (r.status === 'approved' && r.can_edit)" data-help="cp-approve" class="wq-panel mb-5 max-w-3xl p-5">
      <template v-if="r.status === 'draft'">
        <h3 class="mb-2 text-base font-semibold text-ink-gray-9">{{ t('Approve') }}</h3>
        <ul v-if="r.to_approve.length" class="mb-3 list-disc ps-5 text-sm text-ink-gray-6"><li v-for="a in r.to_approve" :key="a">{{ a }}</li></ul>
        <div v-if="r.can_configure" class="flex flex-wrap items-center gap-2">
          <input v-model="x.password" type="password" class="wq-input w-44" :placeholder="t('Your password')" autocomplete="current-password">
          <Button variant="solid" :label="t('Approve (sign)')" :disabled="!x.password || !!r.to_approve.length" @click="call(`/api/control-plans/${r.id}/approve`, 'POST', { password: x.password }, t('Approved: the control plan is fixed now.')).then(() => { x.password = '' })" />
        </div>
        <div v-if="r.can_edit" class="mt-4 flex flex-wrap items-center gap-2">
          <input v-model="x.reason" class="wq-input w-64" :placeholder="t('Reason to withdraw')"><Button :label="t('Withdraw the draft')" :disabled="!x.reason.trim()" @click="call(`/api/control-plans/${r.id}/withdraw`, 'POST', { reason: x.reason })" />
        </div>
      </template>
      <template v-else><h3 class="mb-2 text-base font-semibold text-ink-gray-9">{{ t('Change it') }}</h3><p class="mb-3 text-sm text-ink-gray-6">{{ t('An approved control plan is fixed. A new version starts as a copy; approving it supersedes this one.') }}</p><Button :label="t('Start a new version')" @click="revise" /></template>
    </section>

    <h2 class="wq-h2 mt-6">{{ t('Versions') }}</h2>
    <ul class="mb-4 text-sm"><li v-for="ver in r.versions" :key="ver.id"><RouterLink :to="`/quality/control-plans/${ver.id}`" class="hover:underline">v{{ ver.version }}</RouterLink> · {{ t(ver.status) }}<span v-if="ver.approved_by"> · {{ ver.approved_by }} {{ ver.approved_at?.slice(0, 10) }}</span></li></ul>
    <h2 class="wq-h2 mt-6">{{ t('History') }}</h2>
    <ul class="text-sm text-ink-gray-7"><li v-for="(h, i) in r.history" :key="i">{{ h.at.slice(0, 16).replace('T', ' ') }} · {{ h.email }} · {{ h.action }}<span v-if="h.note"> — {{ h.note }}</span></li></ul>
  </div>
  <p v-else-if="error" class="wq-error">{{ error }}</p>
</template>
