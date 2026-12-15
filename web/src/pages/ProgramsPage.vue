<script setup>
// Controlled CAM programs (ADR-0043 43a). The floor checks the program read from the machine before running:
// same as the approved version → run; different → do not run; no approved version → unknown, ask quality.
// Quality approves programs sent by 问渠 CAM (or pasted here) with their password.
import { ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { ago, fmt } from '../format'
import { t } from '../i18n'

const home = ref(null)
const error = ref('')
const busy = ref(false)
const ck = ref({ item_code: '', program_no: '', text: '', read_sha256: '', machine: '', lot_no: '' })
const res = ref(null)
const up = ref({ item_code: '', program_no: '', operation: '', drawing_no: '', drawing_rev: '', text: '' })
const pw = ref({})
const note = ref({})
const open = ref({})

async function act(fn) {
  error.value = ''; busy.value = true
  try { await fn() } catch (e) { error.value = e.message } finally { busy.value = false }
}
const load = () => act(async () => {
  home.value = await api('/api/quality/programs')
  opsItems.value = (await api('/api/quality/cam-operations')).items
  if (opsItems.value.length && !opsItem.value) { opsItem.value = opsItems.value[0].item_code; await loadOps() }
  await loadLoop()
})
// ADR-0043 43c: first pieces waiting after a change, and offset proposals from 问渠 CAM
const fps = ref(null)
const offs = ref(null)
const fpNote = ref({})
const fpNew = ref({ item_code: '', operation: '', machine: '', kind: 'tool_change', detail: '' })
async function loadLoop() {
  fps.value = await api('/api/quality/first-piece')
  offs.value = await api('/api/quality/offsets')
  probes.value = await api('/api/quality/probe')
}
// ADR-0043 43d: on-machine probe results wait for a person
const probes = ref(null)
const prNote = ref({})
const prDecide = (r, confirm) => act(async () => {
  await api(`/api/quality/probe/${r.id}/decide`, { method: 'POST', body: { confirm, note: prNote.value[r.id] || '' } })
  await loadLoop()
})
const verdictWord = (v) => ({ pass: t('pass'), fail: t('fail'), unknown: t('unknown') })[v]
const fpResult = (f, result) => act(async () => {
  await api(`/api/quality/first-piece/${f.id}/result`, { method: 'POST', body: { result, note: fpNote.value[f.id] || '' } })
  fpNote.value[f.id] = ''
  await loadLoop()
})
const fpOpen = () => act(async () => {
  await api('/api/quality/first-piece', { method: 'POST', body: fpNew.value })
  fpNew.value = { item_code: '', operation: '', machine: '', kind: 'tool_change', detail: '' }
  await loadLoop()
})
const offApprove = (o) => act(async () => {
  await api(`/api/quality/offsets/${o.id}/approve`, { method: 'POST', body: { password: pw.value['o' + o.id] || '', note: note.value['o' + o.id] || '' } })
  pw.value['o' + o.id] = ''
  await loadLoop()
})
const offReject = (o) => act(async () => {
  await api(`/api/quality/offsets/${o.id}/reject`, { method: 'POST', body: { note: note.value['o' + o.id] || '' } })
  await loadLoop()
})
const kindWord = (k) => ({ tool_change: t('tool change'), program_change: t('program change'), fixture_change: t('fixture change') })[k]
const offWord = (s) => ({ pending: t('Waiting'), approved: t('Approved, not yet on the machine'), applied: t('On the machine'), rejected: t('Sent back') })[s]
const checkTheme = { pass: 'green', fail: 'red', unknown: 'amber' }
// ADR-0043 43b: which operation and tool make each characteristic, from 问渠 CAM
const opsItems = ref([])
const opsItem = ref('')
const ops = ref(null)
async function loadOps() { ops.value = opsItem.value ? await api(`/api/quality/cam-operations?item=${encodeURIComponent(opsItem.value)}`) : null }
const tieWord = (m) => m.status === 'mapped' ? t('Op {op} · {tools}', { op: m.finish.operation, tools: m.finish.tools.join(', ') })
  : m.status === 'no_features' ? t('not tied: no features given') : t('not tied: no step machines its features')
load()
const check = () => act(async () => {
  res.value = await api('/api/quality/programs/check', { method: 'POST', body: ck.value })
  home.value = await api('/api/quality/programs')
})
const upload = () => act(async () => {
  await api('/api/quality/programs', { method: 'POST', body: up.value })
  up.value = { item_code: '', program_no: '', operation: '', drawing_no: '', drawing_rev: '', text: '' }
  home.value = await api('/api/quality/programs')
})
const approve = (p) => act(async () => {
  await api(`/api/quality/programs/${p.id}/approve`, { method: 'POST', body: { password: pw.value[p.id] || '', note: note.value[p.id] || '' } })
  pw.value[p.id] = ''
  home.value = await api('/api/quality/programs')
})
const reject = (p) => act(async () => {
  await api(`/api/quality/programs/${p.id}/reject`, { method: 'POST', body: { note: note.value[p.id] || '' } })
  home.value = await api('/api/quality/programs')
})
const toggle = (p) => act(async () => {
  open.value[p.id] = open.value[p.id] ? null : await api(`/api/quality/programs/${p.id}`)
})
const short = (h) => h ? h.slice(0, 16) : '—'
const theme = { pass: 'green', fail: 'red', unknown: 'amber', pending: 'amber', approved: 'green', rejected: 'red', superseded: 'gray' }
const by = (s) => (home.value?.programs || []).filter((p) => p.status === s)
const resultWord = (r) => ({ pass: t('Run'), fail: t('Do not run'), unknown: t('Unknown') })[r]
const statusWord = (s) => ({ pending: t('Waiting'), approved: t('Approved'), rejected: t('Sent back'), superseded: t('Superseded') })[s]
</script>

<template>
  <PageTop><template #title>{{ t('CAM programs') }}</template></PageTop>
  <p class="mb-4 max-w-2xl text-base text-ink-gray-7">{{ t('Before running, compare the program in the machine with the approved version. A program differs if even one character differs.') }}</p>
  <p v-if="error" class="wq-error mb-4 max-w-2xl">{{ error }}</p>

  <form v-if="home?.can_check" data-help="program-check" class="wq-panel mb-5 grid max-w-2xl gap-3 p-5" @submit.prevent="check">
    <h2 class="text-lg font-semibold">{{ t('Check at the machine') }}</h2>
    <div class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('Item') }}<input v-model="ck.item_code" class="wq-input font-mono" required></label>
      <label class="wq-field">{{ t('Program number') }}<input v-model="ck.program_no" class="wq-input font-mono" required placeholder="O1001"></label>
    </div>
    <label class="wq-field">{{ t('Program as read from the machine') }}<textarea v-model="ck.text" rows="5" class="wq-input font-mono text-sm" /></label>
    <label class="wq-field">{{ t('or its SHA-256') }}<input v-model="ck.read_sha256" class="wq-input font-mono text-sm"></label>
    <div class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('Machine') }}<input v-model="ck.machine" class="wq-input"></label>
      <label class="wq-field">{{ t('Lot') }}<input v-model="ck.lot_no" class="wq-input font-mono"></label>
    </div>
    <Button type="submit" variant="solid" size="lg" :label="t('Check program')" :disabled="busy" />
    <div v-if="res" class="rounded-3 border px-4 py-3" :class="{ pass: 'border-outline-green-3 bg-surface-green-2', fail: 'border-outline-red-3 bg-surface-red-2', unknown: 'border-outline-amber-3 bg-surface-amber-2' }[res.result]">
      <p class="text-xl font-semibold">{{ resultWord(res.result) }}</p>
      <p class="text-base">{{ res.reason }}</p>
      <p v-if="res.approved" class="mt-1 text-sm text-ink-gray-7">{{ t('Approved version {h}, by {who}', { h: short(res.approved.program_sha256), who: res.approved.approved_by }) }}</p>
      <table v-if="res.differences.length" class="mt-2 w-full text-sm">
        <thead class="text-ink-gray-5"><tr><th class="text-start font-normal">{{ t('Line') }}</th><th class="text-start font-normal">{{ t('Approved') }}</th><th class="text-start font-normal">{{ t('In the machine') }}</th></tr></thead>
        <tbody class="font-mono"><tr v-for="d in res.differences" :key="d.line"><td>{{ d.line }}</td><td>{{ d.approved ?? '—' }}</td><td>{{ d.read ?? '—' }}</td></tr></tbody>
      </table>
    </div>
  </form>

  <section v-for="s in ['pending', 'approved']" :key="s" class="mb-5 max-w-3xl">
    <h2 class="wq-h2">{{ s === 'pending' ? t('Waiting for approval') : t('Approved programs') }}</h2>
    <ul class="wq-panel divide-y divide-outline-gray-1 text-sm">
      <li v-for="p in by(s)" :key="p.id" class="grid gap-2 px-4 py-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-mono">{{ p.item_code }} {{ p.program_no }}</span>
          <span v-if="p.operation">{{ t('Op {op}', { op: p.operation }) }}</span>
          <span v-if="p.drawing_rev" class="text-ink-gray-6">{{ p.drawing_no }} {{ p.drawing_rev }}</span>
          <span class="font-mono text-ink-gray-6">{{ short(p.program_sha256) }}</span>
          <Badge :theme="theme[p.status]" :label="statusWord(p.status)" />
          <span class="ms-auto text-ink-gray-5">{{ t('{n} lines', { n: fmt(p.lines) }) }} · {{ p.source }}</span>
        </div>
        <p v-if="p.note" class="text-ink-gray-7">{{ p.note }}</p>
        <p v-if="p.decided_by" class="text-ink-gray-6">{{ t('Approved by {who}', { who: p.decided_by }) }}</p>
        <div class="flex flex-wrap items-center gap-2">
          <Button size="sm" :label="open[p.id] ? t('Hide text') : t('Show text')" @click="toggle(p)" />
          <template v-if="s === 'pending' && home?.can_edit">
            <input v-model="note[p.id]" class="wq-input h-7 w-44 text-sm" :placeholder="t('Note')">
            <input v-model="pw[p.id]" type="password" class="wq-input h-7 w-36 text-sm" :placeholder="t('Your password')" autocomplete="current-password">
            <Button size="sm" variant="solid" :label="t('Approve program')" :disabled="busy" @click="approve(p)" />
            <Button size="sm" :label="t('Send back')" :disabled="busy" @click="reject(p)" />
          </template>
        </div>
        <pre v-if="open[p.id]" class="max-h-80 overflow-auto rounded-2 bg-surface-gray-2 p-3 text-xs">{{ open[p.id].text }}</pre>
      </li>
      <li v-if="!by(s).length" class="wq-muted px-4 py-3">{{ t('None.') }}</li>
    </ul>
  </section>

  <form v-if="home?.can_edit" data-help="program-upload" class="wq-panel mb-5 grid max-w-2xl gap-3 p-5" @submit.prevent="upload">
    <h2 class="text-lg font-semibold">{{ t('Add a program by hand') }}</h2>
    <p class="text-sm text-ink-gray-6">{{ t('问渠 CAM sends released programs by itself (Integration centre, permission cam:send).') }}</p>
    <div class="grid grid-cols-3 gap-3">
      <label class="wq-field">{{ t('Item') }}<input v-model="up.item_code" class="wq-input font-mono" required></label>
      <label class="wq-field">{{ t('Program number') }}<input v-model="up.program_no" class="wq-input font-mono" required></label>
      <label class="wq-field">{{ t('Shop operation') }}<input v-model="up.operation" class="wq-input"></label>
    </div>
    <div class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('Drawing number') }}<input v-model="up.drawing_no" class="wq-input font-mono"></label>
      <label class="wq-field">{{ t('Drawing revision') }}<input v-model="up.drawing_rev" class="wq-input font-mono"></label>
    </div>
    <label class="wq-field">{{ t('Program text') }}<textarea v-model="up.text" rows="6" class="wq-input font-mono text-sm" required /></label>
    <Button type="submit" :label="t('Add for approval')" :disabled="busy" />
  </form>

  <section data-help="first-pieces" class="mb-5 max-w-3xl">
    <h2 class="wq-h2">{{ t('First pieces to check') }}</h2>
    <p class="mb-2 text-sm text-ink-gray-6">{{ t('After a tool, program or fixture change, good parts for that operation and machine cannot be reported until a first piece passes.') }}</p>
    <ul class="wq-panel divide-y divide-outline-gray-1 text-sm">
      <li v-for="f in fps?.first_pieces || []" :key="f.id" class="grid gap-2 px-4 py-3">
        <div class="flex flex-wrap items-center gap-2"><Badge theme="amber" :label="kindWord(f.kind)" />
          <span class="font-mono">{{ f.item_code }}</span><span>{{ t('Op {op}', { op: f.operation || '—' }) }}</span><span>{{ f.machine || '—' }}</span>
          <span class="text-ink-gray-6">{{ f.detail }}</span><span class="ms-auto text-ink-gray-5">{{ ago(f.at) }} · {{ f.source }}</span></div>
        <div v-if="fps.can_edit" class="flex flex-wrap items-center gap-2">
          <input v-model="fpNote[f.id]" class="wq-input h-7 w-64 text-sm" :placeholder="t('Measured, or what was wrong')">
          <Button size="sm" variant="solid" :label="t('First piece passed')" :disabled="busy" @click="fpResult(f, 'pass')" />
          <Button size="sm" :label="t('First piece failed')" :disabled="busy" @click="fpResult(f, 'fail')" /></div>
      </li>
      <li v-if="!(fps?.first_pieces || []).length" class="wq-muted px-4 py-3">{{ t('None waiting.') }}</li>
    </ul>
    <form v-if="fps?.can_report" class="mt-2 flex flex-wrap items-end gap-2 text-sm" @submit.prevent="fpOpen">
      <label class="wq-field">{{ t('Item') }}<input v-model="fpNew.item_code" class="wq-input h-8 w-32 font-mono" required></label>
      <label class="wq-field">{{ t('Shop operation') }}<input v-model="fpNew.operation" class="wq-input h-8 w-20"></label>
      <label class="wq-field">{{ t('Machine') }}<input v-model="fpNew.machine" class="wq-input h-8 w-28"></label>
      <label class="wq-field">{{ t('Change') }}<select v-model="fpNew.kind" class="wq-select h-8"><option value="tool_change">{{ t('tool change') }}</option><option value="program_change">{{ t('program change') }}</option><option value="fixture_change">{{ t('fixture change') }}</option></select></label>
      <label class="wq-field">{{ t('Note') }}<input v-model="fpNew.detail" class="wq-input h-8 w-40"></label>
      <Button type="submit" size="sm" :label="t('Ask for a first piece')" :disabled="busy" />
    </form>
  </section>

  <section data-help="probe" class="mb-5 max-w-3xl">
    <h2 class="wq-h2">{{ t('On-machine probe results to confirm') }}</h2>
    <p class="mb-2 text-sm text-ink-gray-6">{{ t('Judged by code against the accepted characteristic list. They count (SPC, offsets) only once confirmed.') }}</p>
    <ul class="wq-panel divide-y divide-outline-gray-1 text-sm">
      <li v-for="r in probes?.results || []" :key="r.id" class="grid gap-2 px-4 py-3">
        <div class="flex flex-wrap items-center gap-2"><span class="font-mono">{{ r.item_code }}</span><span>{{ t('Op {op}', { op: r.operation || '—' }) }}</span>
          <span>{{ r.machine || '—' }}</span><span v-if="r.lot_no" class="font-mono">{{ r.lot_no }}</span>
          <span class="ms-auto text-ink-gray-5">{{ ago(r.measured_at) }} · {{ r.source }}</span></div>
        <table class="wq-table"><tbody><tr v-for="(x, i) in r.results" :key="i">
          <td class="font-mono">#{{ x.characteristic }}</td><td>{{ x.description }}</td><td class="font-mono">{{ x.value }}{{ x.U_mm != null ? ' ± ' + x.U_mm : '' }}</td>
          <td class="font-mono text-ink-gray-6">{{ x.lsl ?? '—' }} … {{ x.usl ?? '—' }}</td>
          <td><Badge :theme="checkTheme[x.verdict]" :label="verdictWord(x.verdict)" :title="x.why_text" /></td></tr></tbody></table>
        <div v-if="probes.can_edit" class="flex flex-wrap items-center gap-2">
          <input v-model="prNote[r.id]" class="wq-input h-7 w-64 text-sm" :placeholder="t('Note (why, if rejected)')">
          <Button size="sm" variant="solid" :label="t('Confirm results')" :disabled="busy" @click="prDecide(r, true)" />
          <Button size="sm" :label="t('Reject results')" :disabled="busy" @click="prDecide(r, false)" /></div>
      </li>
      <li v-if="!(probes?.results || []).length" class="wq-muted px-4 py-3">{{ t('None waiting.') }}</li>
    </ul>
  </section>

  <section data-help="offsets" class="mb-5 max-w-3xl">
    <h2 class="wq-h2">{{ t('Offset proposals') }}</h2>
    <p class="mb-2 text-sm text-ink-gray-6">{{ t('问渠 CAM proposes an offset from the measured values and runs six checks. It counts only once approved here; CAM then puts it on the machine and reports its record.') }}</p>
    <ul class="wq-panel divide-y divide-outline-gray-1 text-sm">
      <li v-for="o in offs?.offsets || []" :key="o.id" class="grid gap-2 px-4 py-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-mono">{{ o.machine }} {{ o.tool }} {{ o.register }} {{ o.axis }}</span>
          <span class="font-mono font-semibold">{{ o.delta_mm > 0 ? '+' : '' }}{{ o.delta_mm }} mm</span>
          <span class="text-ink-gray-6">{{ o.item_code }} {{ t('Op {op}', { op: o.operation || '—' }) }}{{ o.characteristic ? ' · #' + o.characteristic : '' }}</span>
          <Badge :theme="{ pending: 'amber', approved: 'blue', applied: 'green', rejected: 'gray' }[o.status]" :label="offWord(o.status)" class="ms-auto" /></div>
        <p v-if="o.reason" class="text-ink-gray-7">{{ o.reason }}<span v-if="o.drafted_by === 'ai' && o.status === 'pending'" class="ms-2 text-ink-amber-7">{{ t('(AI wrote this, not checked)') }}</span></p>
        <div class="flex flex-wrap gap-1"><Badge v-for="c in o.checks" :key="c.no" :theme="checkTheme[c.result]" :label="t('Check {no}', { no: c.no })" :title="c.text" /></div>
        <p v-if="o.decided_by" class="text-ink-gray-6">{{ o.decided_by }}{{ o.decision_note ? ': ' + o.decision_note : '' }}{{ o.applied_record ? ' · ' + t('machining record {id}', { id: o.applied_record }) : '' }}</p>
        <div v-if="o.status === 'pending' && offs.can_edit" class="flex flex-wrap items-center gap-2">
          <input v-model="note['o' + o.id]" class="wq-input h-7 w-56 text-sm" :placeholder="o.unknown.length ? t('Why approve with unknown checks') : t('Note')">
          <input v-model="pw['o' + o.id]" type="password" class="wq-input h-7 w-36 text-sm" :placeholder="t('Your password')" autocomplete="current-password">
          <Button size="sm" variant="solid" :label="t('Approve offset')" :disabled="busy || o.failed.length > 0" @click="offApprove(o)" />
          <Button size="sm" :label="t('Send back')" :disabled="busy" @click="offReject(o)" /></div>
      </li>
      <li v-if="!(offs?.offsets || []).length" class="wq-muted px-4 py-3">{{ t('None.') }}</li>
    </ul>
  </section>

  <section data-help="cam-operations" class="mb-5 max-w-3xl">
    <h2 class="wq-h2">{{ t('Operations and tools per characteristic') }}</h2>
    <p v-if="!opsItems.length" class="wq-muted">{{ t('问渠 CAM has not sent an operations table yet.') }}</p>
    <div v-else class="wq-panel grid gap-3 p-4 text-sm">
      <label class="wq-field max-w-xs">{{ t('Item') }}<select v-model="opsItem" class="wq-select" @change="act(loadOps)"><option v-for="i in opsItems" :key="i.item_code" :value="i.item_code">{{ i.item_code }} {{ i.drawing_rev }}</option></select></label>
      <template v-if="ops">
        <p class="text-ink-gray-6">{{ t('{a} tied, {b} not tied · received {at} from {source}', { a: ops.counts.mapped, b: ops.counts.no_features + ops.counts.no_step, at: ago(ops.received_at), source: ops.source }) }}</p>
        <p v-if="!ops.list_check" class="text-ink-amber-7">{{ t('No accepted characteristic list for this item: the numbers are not checked.') }}</p>
        <p v-else-if="ops.list_check.not_in_list.length || ops.list_check.not_covered.length" class="text-ink-amber-7">
          {{ t('Against the accepted list: not on the list {a}; on the list but not sent {b}', { a: ops.list_check.not_in_list.join(', ') || '—', b: ops.list_check.not_covered.join(', ') || '—' }) }}</p>
        <table class="wq-table"><thead><tr><th>{{ t('No.') }}</th><th>{{ t('Features') }}</th><th>{{ t('Made in') }}</th><th>{{ t('All steps') }}</th></tr></thead>
          <tbody><tr v-for="m in ops.characteristics" :key="m.no" :class="m.status === 'mapped' ? '' : 'bg-surface-amber-1'">
            <td class="font-mono">{{ m.no }}</td><td class="font-mono">{{ m.features.join(', ') || '—' }}</td><td>{{ tieWord(m) }}</td>
            <td class="font-mono text-ink-gray-6">{{ m.touches.map((x) => x.operation + ' ' + x.tool).join(' → ') }}</td></tr></tbody></table>
      </template>
    </div>
  </section>

  <h2 class="wq-h2">{{ t('Latest checks') }}</h2>
  <ul class="wq-panel max-w-3xl divide-y divide-outline-gray-1 text-sm">
    <li v-for="c in home?.checks || []" :key="c.id" class="flex flex-wrap items-center gap-2 px-4 py-2">
      <Badge :theme="theme[c.result]" :label="resultWord(c.result)" />
      <span class="font-mono">{{ c.item_code }} {{ c.program_no }}</span>
      <span v-if="c.machine" class="text-ink-gray-6">{{ c.machine }}</span>
      <span v-if="c.lot_no" class="font-mono text-ink-gray-6">{{ c.lot_no }}</span>
      <span class="text-ink-gray-6">{{ c.reason }}</span>
      <span class="ms-auto text-ink-gray-5">{{ c.source }}</span>
    </li>
    <li v-if="!(home?.checks || []).length" class="wq-muted px-4 py-2">{{ t('No checks yet.') }}</li>
  </ul>
</template>
