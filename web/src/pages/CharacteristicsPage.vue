<script setup>
// Characteristic lists and inspection specifications (ADR-0038 38a): import a drawing's characteristics from Excel,
// QIF or WenQuest CAD, look them over and accept, then write how each is inspected and release it with your password.
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import Trail from '../ui/Trail.vue'
import { api, apiForm } from '../api'
import { t } from '../i18n'

const route = useRoute()
const router = useRouter()
const home = ref(null)
const lst = ref(null)
const spec = ref(null)
const error = ref('')
const busy = ref(false)
const up = ref({ file: null, code: '', drawing_no: '', drawing_rev: '', general_tolerance: '' })
const pw = ref('')
const rows = ref([])
const FIELDS = ['method', 'gauge', 'sampling', 'frequency', 'record']
const fieldLabel = { method: 'Method', gauge: 'Gauge', sampling: 'Sampling', frequency: 'Frequency', record: 'Record' }
const statusTheme = { draft: 'orange', accepted: 'green', released: 'green', retired: 'gray', discarded: 'gray' }
// a released specification is "issued", not a released lot (放行)
const statusText = (s) => t(s === 'released' ? 'issued' : s)
function basisText(l) {
  if (l.basis === 'unknown') return l.reason
  if (l.basis.startsWith('general ')) return t('general tolerance {g}', { g: l.basis.slice(8) })
  return { limits: t('limits given'), deviations: t('deviations given'), zone: t('tolerance zone'), attribute: t('pass / fail') }[l.basis] || l.basis
}

async function act(fn) {
  error.value = ''; busy.value = true
  try { await fn() } catch (e) { error.value = e.message } finally { busy.value = false }
}
async function load() {
  await act(async () => {
    lst.value = spec.value = null
    if (route.params.kind === 'list') lst.value = await api(`/api/chars/lists/${route.params.id}`)
    else if (route.params.kind === 'spec') {
      spec.value = await api(`/api/chars/specs/${route.params.id}`)
      rows.value = spec.value.lines.map((l) => ({ ...l }))
    } else home.value = await api('/api/chars')
  })
}
watch(() => route.fullPath, load, { immediate: true })

function limitText(c) {
  const l = c.limits || {}
  if (l.basis === 'unknown') return t('unknown')
  if (l.basis === 'attribute') return t('pass / fail')
  const f = (x) => (x === null || x === undefined ? '–' : String(+x.toFixed(6)))
  return `${f(l.lsl)} … ${f(l.usl)}`
}
const unknownNos = computed(() => new Set((lst.value?.unknown || []).map((u) => u.no)))

async function importFile() {
  await act(async () => {
    const f = new FormData()
    f.append('file', up.value.file)
    for (const k of ['code', 'drawing_no', 'drawing_rev', 'general_tolerance']) if (up.value[k]) f.append(k, up.value[k])
    const r = await apiForm('/api/chars/import', f)
    router.push(`/quality/characteristics/list/${r.id}`)
  })
}
const accept = () => act(async () => {
  await api(`/api/chars/lists/${lst.value.id}/accept`, { method: 'POST', body: { seen: lst.value.updated_at } })
  await load()
})
const discardList = () => act(async () => { await api(`/api/chars/lists/${lst.value.id}/discard`, { method: 'POST' }); await load() })
const newSpec = () => act(async () => {
  const s = await api(`/api/chars/lists/${lst.value.id}/spec`, { method: 'POST' })
  router.push(`/quality/characteristics/spec/${s.id}`)
})
const saveSpec = () => act(async () => {
  await api(`/api/chars/specs/${spec.value.id}`, { method: 'PUT',
    body: { rows: rows.value.map(({ characteristic, ...r }) => r) } })
  await load()
})
const release = () => act(async () => {
  await api(`/api/chars/specs/${spec.value.id}/release`, { method: 'POST',
    body: { password: pw.value, seen: spec.value.updated_at } })
  pw.value = ''
  await load()
})
const newVersion = () => act(async () => {
  const s = await api(`/api/chars/specs/${spec.value.id}/version`, { method: 'POST', body: {} })
  router.push(`/quality/characteristics/spec/${s.id}`)
})
const editable = computed(() => spec.value?.status === 'draft')
const con = ref({ kind: 'concession', part_code: '', qty_limit: '', valid_until: '', lots: '', reason: '', password: '' })
const registerCon = () => act(async () => {
  await api('/api/concessions', { method: 'POST', body: con.value })
  con.value = { kind: 'concession', part_code: '', qty_limit: '', valid_until: '', lots: '', reason: '', password: '' }
  await load()
})
const useLot = ref({})
const useCon = (c) => act(async () => {
  const x = useLot.value[c.id] || {}
  await api(`/api/concessions/${c.id}/use`, { method: 'POST', body: { lot_no: x.lot, qty: x.qty } })
  useLot.value[c.id] = {}
  await load()
})
const cmp = ref(null)
function madeIn(no) {                          // ADR-0043 43b: from 问渠 CAM's operations table, never guessed
  const m = lst.value?.made_by?.[no]
  if (!m) return ''
  if (m.status !== 'mapped') return t('not tied')
  return t('Op {op} · {tools}', { op: m.finish.operation, tools: m.finish.tools.join(', ') })
}
const FIELD_WORD = { lsl: 'lower limit', usl: 'upper limit', kind: 'Kind', nominal: 'Nominal', unit: 'Unit', datums: 'datums', basis: 'whether the limits are known' }
const cmpWith = ref('')
watch(cmpWith, (id) => act(async () => { cmp.value = id ? await api(`/api/chars/compare?old=${id}&new=${lst.value.id}`) : null }))
const faiReason = ref('new_part')
const faiDelta = ref('')
const newFai = () => act(async () => {
  const r = await api(`/api/chars/specs/${spec.value.id}/fai`, { method: 'POST', body: { reason: faiReason.value, delta_from: faiDelta.value || null } })
  router.push(`/quality/fai/${r.id}`)
})
const REASONS = { new_part: 'New part', design_change: 'Design change', new_supplier: 'New supplier', process_change: 'Process change', new_location: 'New location', lapse: 'Two years without production' }
</script>

<template>
  <!-- the lists and specifications -->
  <template v-if="!route.params.kind">
    <PageTop :crumbs="[{ label: t('Quality'), to: '/quality' }]"><template #title>{{ t('Characteristic lists') }}</template></PageTop>
    <p class="mb-4 max-w-3xl text-base text-ink-gray-7">{{ t('One list per drawing: every inspection takes its characteristics from it. Import it from Excel or a QIF file (WenQuest CAD sends it directly), check it and accept it; then write how each characteristic is inspected and release that with your password.') }}</p>
    <p v-if="error" class="wq-error mb-4">{{ error }}</p>
    <div v-if="home?.holds.length" class="mb-5 rounded-3 border border-outline-amber-3 bg-surface-amber-2 px-4 py-3 text-base text-ink-amber-8">
      <p class="mb-1 font-medium">{{ t('Inspection on hold until the new drawing revision is in its inspection documents') }}</p>
      <ul class="list-disc ps-5"><li v-for="h in home.holds" :key="h.id">
        {{ t('{part}: changed under {change}', { part: h.part_code, change: h.change_name }) }}<span v-if="h.spec_open"> · {{ t('inspection specification v{v} waits for a new version', { v: h.spec_version }) }}</span><span v-if="h.plan_open"> · {{ t('incoming plan v{v} waits for a new version', { v: h.plan_version }) }}</span>
      </li></ul>
    </div>
    <form v-if="home?.can_edit" data-help="chars-import" class="wq-panel mb-5 flex flex-wrap items-end gap-3 p-5" @submit.prevent="importFile">
      <label class="wq-field">{{ t('File (Excel or QIF)') }}<input type="file" accept=".xlsx,.qif,.xml,.json" class="wq-input" @change="(e) => (up.file = e.target.files[0])"></label>
      <label class="wq-field">{{ t('Part code') }}<input v-model="up.code" class="wq-input w-36 font-mono"></label>
      <label class="wq-field">{{ t('Drawing no.') }}<input v-model="up.drawing_no" class="wq-input w-36"></label>
      <label class="wq-field">{{ t('Revision') }}<input v-model="up.drawing_rev" class="wq-input w-20"></label>
      <label class="wq-field">{{ t('General tolerance') }}<input v-model="up.general_tolerance" class="wq-input w-36" placeholder="ISO 2768-m"></label>
      <Button type="submit" variant="solid" :label="t('Import')" :disabled="!up.file || busy" />
      <a class="wq-link text-sm" href="/api/chars/template.xlsx">{{ t('Excel template') }}</a>
    </form>
    <section v-if="home" class="wq-panel mb-5 p-5">
      <h2 class="mb-3 text-lg font-semibold">{{ t('Characteristic lists') }}</h2>
      <p v-if="!home.lists.length" class="wq-muted">{{ t('None yet.') }}</p>
      <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Part code') }}</th><th>{{ t('Drawing no.') }}</th><th>{{ t('Revision') }}</th><th>{{ t('Characteristics') }}</th><th>{{ t('Source') }}</th><th>{{ t('Status') }}</th></tr></thead>
        <tbody><tr v-for="l in home.lists" :key="l.id">
          <td><RouterLink :to="`/quality/characteristics/list/${l.id}`" class="wq-link font-mono">{{ l.part_code }}</RouterLink></td>
          <td>{{ l.drawing_no }}</td><td>{{ l.drawing_rev }}</td><td>{{ l.n }}</td><td>{{ l.source }}</td>
          <td><Badge :theme="statusTheme[l.status]" :label="t(l.status)" /></td></tr></tbody></table>
    </section>
    <section v-if="home" class="wq-panel mb-5 p-5">
      <h2 class="mb-3 text-lg font-semibold">{{ t('Inspection specifications') }}</h2>
      <p v-if="!home.specs.length" class="wq-muted">{{ t('None yet.') }}</p>
      <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Part code') }}</th><th>{{ t('Version') }}</th><th>{{ t('Status') }}</th><th>{{ t('Released by') }}</th></tr></thead>
        <tbody><tr v-for="s in home.specs" :key="s.id">
          <td><RouterLink :to="`/quality/characteristics/spec/${s.id}`" class="wq-link font-mono">{{ s.part_code }}</RouterLink></td>
          <td>{{ s.version }}</td><td><Badge :theme="statusTheme[s.status]" :label="statusText(s.status)" /></td><td>{{ s.released_by || '' }}</td></tr></tbody></table>
    </section>
    <section v-if="home" class="wq-panel p-5">
      <h2 class="mb-3 text-lg font-semibold">{{ t('First article reports') }}</h2>
      <p v-if="!home.reports.length" class="wq-muted">{{ t('None yet.') }}</p>
      <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Report') }}</th><th>{{ t('Part code') }}</th><th>{{ t('Serial or lot') }}</th><th>{{ t('Status') }}</th><th>{{ t('Outcome') }}</th></tr></thead>
        <tbody><tr v-for="r in home.reports" :key="r.id">
          <td><RouterLink :to="`/quality/fai/${r.id}`" class="wq-link font-mono">{{ r.name }}</RouterLink></td><td class="font-mono">{{ r.part_code }}</td><td>{{ r.serial }}</td>
          <td><Badge :theme="r.status === 'signed' ? 'green' : r.status === 'voided' ? 'gray' : 'orange'" :label="t(r.status)" /></td>
          <td><Badge v-if="r.outcome" :theme="r.outcome === 'pass' ? 'green' : 'red'" :label="t(r.outcome)" /></td></tr></tbody></table>
    </section>
    <section v-if="home" data-help="concessions" class="wq-panel mt-5 p-5">
      <h2 class="mb-1 text-lg font-semibold">{{ t('Concessions and trial lots') }}</h2>
      <p class="mb-3 text-sm text-ink-gray-7">{{ t('Each has a part, a quantity, a last day and the lots it may cover, and is signed by the person agreeing. It runs out by date or quantity; it does not lift an inspection hold.') }}</p>
      <table v-if="home.concessions.length" class="wq-table mb-4 text-sm"><thead><tr><th>{{ t('No.') }}</th><th>{{ t('Kind') }}</th><th>{{ t('Part code') }}</th><th>{{ t('Used') }}</th><th>{{ t('Last day') }}</th><th>{{ t('Status') }}</th><th /></tr></thead>
        <tbody><tr v-for="c in home.concessions" :key="c.id">
          <td class="font-mono">{{ c.name }}</td><td>{{ t(c.kind === 'trial' ? 'Trial lot' : 'Concession') }}</td><td class="font-mono">{{ c.part_code }}</td>
          <td>{{ c.qty_used }} / {{ c.qty_limit }}</td><td>{{ c.valid_until }}</td><td><Badge :theme="c.status === 'active' ? 'green' : 'gray'" :label="t(c.status)" /></td>
          <td><form v-if="c.status === 'active' && home.can_edit" class="flex gap-2" @submit.prevent="useCon(c)">
            <input v-model="(useLot[c.id] ||= {}).lot" class="wq-input w-24" :placeholder="t('Lot')"><input v-model="(useLot[c.id] ||= {}).qty" class="wq-input w-16" :placeholder="t('Qty')">
            <Button type="submit" size="sm" :label="t('Use')" /></form></td></tr></tbody></table>
      <form v-if="home.can_edit" class="flex flex-wrap items-end gap-3" @submit.prevent="registerCon">
        <label class="wq-field">{{ t('Kind') }}<select v-model="con.kind" class="wq-input"><option value="concession">{{ t('Concession') }}</option><option value="trial">{{ t('Trial lot') }}</option></select></label>
        <label class="wq-field">{{ t('Part code') }}<input v-model="con.part_code" class="wq-input w-32 font-mono"></label>
        <label class="wq-field">{{ t('Quantity limit') }}<input v-model="con.qty_limit" class="wq-input w-20"></label>
        <label class="wq-field">{{ t('Last day') }}<input v-model="con.valid_until" type="date" class="wq-input"></label>
        <label class="wq-field">{{ t('Lots') }}<input v-model="con.lots" class="wq-input w-32"></label>
        <label class="wq-field">{{ t('Why') }}<input v-model="con.reason" class="wq-input w-64"></label>
        <label class="wq-field">{{ t('Your password') }}<input v-model="con.password" type="password" class="wq-input w-36" autocomplete="current-password"></label>
        <Button type="submit" variant="solid" :label="t('Sign and register')" :disabled="busy || !con.password" />
      </form>
    </section>
  </template>

  <!-- one list -->
  <template v-else-if="lst">
    <PageTop :crumbs="[{ label: t('Characteristic lists'), to: '/quality/characteristics' }]">
      <template #title>{{ lst.part_code }} · {{ lst.drawing_no || t('no drawing no.') }} {{ lst.drawing_rev }}</template>
    </PageTop>
    <p v-if="error" class="wq-error mb-4">{{ error }}</p>
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <Badge :theme="statusTheme[lst.status]" :label="t(lst.status)" />
      <a class="wq-link text-sm" :href="`/api/chars/lists/${lst.id}/export.qif`">QIF</a>
      <span class="text-sm text-ink-gray-6">{{ t('{n} characteristics from {source}', { n: lst.doc.characteristics.length, source: lst.source }) }}</span>
      <span v-if="lst.doc.part.general_tolerance" class="text-sm text-ink-gray-6">{{ t('General tolerance') }}: {{ lst.doc.part.general_tolerance }}</span>
      <template v-if="lst.status === 'draft'">
        <Button variant="solid" :label="t('Accept the list')" :disabled="busy || lst.unchecked.length > 0" @click="accept" />
        <Button :label="t('Discard')" :disabled="busy" @click="discardList" />
      </template>
      <Button v-if="lst.status === 'accepted' && !lst.specs.some((s) => s.status === 'draft')" variant="solid" :label="t('Write the inspection specification')" :disabled="busy" @click="newSpec" />
      <RouterLink v-for="s in lst.specs" :key="s.id" :to="`/quality/characteristics/spec/${s.id}`" class="wq-link text-sm">{{ t('Specification v{v}', { v: s.version }) }} ({{ statusText(s.status) }})</RouterLink>
    </div>
    <p v-if="lst.unchecked.length" class="wq-error mb-4">{{ t('AI read these and no one has checked them yet: {nos}', { nos: lst.unchecked.join(', ') }) }}</p>
    <p v-if="lst.unknown.length" class="mb-4 rounded-3 border border-outline-amber-3 bg-surface-amber-2 px-3 py-2 text-base text-ink-amber-7">{{ t('{n} characteristics have unknown limits: inspections cannot pass them, and the specification cannot be released until a new list fixes them.', { n: lst.unknown.length }) }}</p>
    <section class="wq-panel p-5">
      <table class="wq-table text-sm"><thead><tr><th>{{ t('No.') }}</th><th>{{ t('Kind') }}</th><th>{{ t('Description') }}</th><th>{{ t('Nominal') }}</th><th>{{ t('Limits') }}</th><th>{{ t('Basis') }}</th><th>{{ t('Criticality') }}</th><th>{{ t('Made in') }}</th></tr></thead>
        <tbody><tr v-for="c in lst.doc.characteristics" :key="c.no" :class="unknownNos.has(c.no) ? 'bg-surface-amber-1' : ''">
          <td class="font-mono">{{ c.no }}</td><td>{{ t(c.kind) }}</td><td>{{ c.description }}</td>
          <td class="font-mono">{{ c.nominal ?? '' }}{{ c.fit ? ' ' + c.fit : '' }}</td>
          <td class="font-mono">{{ limitText(c) }} <span class="text-ink-gray-5">{{ c.unit }}</span></td>
          <td class="text-ink-gray-6">{{ basisText(c.limits) }}</td>
          <td>{{ c.criticality ? t(c.criticality) : '' }}</td>
          <td class="text-ink-gray-7">{{ madeIn(c.no) }}</td></tr></tbody></table>
    </section>
    <section v-if="lst.earlier.length" data-help="chars-compare" class="wq-panel mt-5 p-5">
      <label class="wq-field mb-3">{{ t('Compare with an earlier revision') }}
        <select v-model="cmpWith" class="wq-input w-64"><option value="" />
          <option v-for="e in lst.earlier" :key="e.id" :value="e.id">{{ e.drawing_no }} {{ e.drawing_rev }}</option></select></label>
      <template v-if="cmp">
        <p class="mb-2 text-base">{{ t('{a} added, {r} removed, {c} changed, {w} reworded, {s} the same', { a: cmp.added.length, r: cmp.removed.length, c: cmp.changed.length, w: cmp.reworded.length, s: cmp.same }) }}</p>
        <table class="wq-table text-sm"><thead><tr><th>{{ t('No.') }}</th><th>{{ t('What changed') }}</th><th>{{ t('Old revision') }}</th><th>{{ t('New revision') }}</th></tr></thead>
          <tbody>
            <tr v-for="no in cmp.added" :key="'a' + no"><td class="font-mono">{{ no }}</td><td>{{ t('added') }}</td><td /><td /></tr>
            <tr v-for="no in cmp.removed" :key="'r' + no"><td class="font-mono">{{ no }}</td><td>{{ t('removed') }}</td><td /><td /></tr>
            <tr v-for="c in cmp.changed" :key="'c' + c.no"><td class="font-mono">{{ c.no }}</td><td>{{ c.fields.map((f) => t(FIELD_WORD[f] || f)).join(', ') }}</td>
              <td class="font-mono">{{ c.before.lsl }} … {{ c.before.usl }}</td><td class="font-mono">{{ c.after.lsl }} … {{ c.after.usl }}</td></tr>
          </tbody></table>
        <p v-if="cmp.spec" class="mt-3 text-sm text-ink-gray-7">{{ t('Inspection specification v{v} of the earlier revision: drop {drop}; add {add}; look again at {review}. Make its new version on this list.', { v: cmp.spec.version, drop: cmp.spec.drop.join(', ') || '–', add: cmp.spec.add.join(', ') || '–', review: cmp.spec.review.join(', ') || '–' }) }}</p>
      </template>
    </section>
    <Trail class="mt-5" :items="lst.history" />
  </template>

  <!-- one specification -->
  <template v-else-if="spec">
    <PageTop :crumbs="[{ label: t('Characteristic lists'), to: '/quality/characteristics' }, { label: spec.part_code, to: `/quality/characteristics/list/${spec.char_list_id}` }]">
      <template #title>{{ t('Inspection specification') }} {{ spec.part_code }} v{{ spec.version }}</template>
    </PageTop>
    <p v-if="error" class="wq-error mb-4">{{ error }}</p>
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <Badge :theme="statusTheme[spec.status]" :label="statusText(spec.status)" />
      <a class="wq-link text-sm" :href="`/api/chars/specs/${spec.id}/export.qif`" :title="t('The inspection plan in QIF 3.0, for a CMM program')">{{ t('QIF plan') }}</a>
      <span v-if="spec.released_by" class="text-sm text-ink-gray-6">{{ t('Released by {who}', { who: spec.released_by }) }}</span>
      <Button v-if="editable" :label="t('Save')" :disabled="busy" @click="saveSpec" />
      <Button v-if="spec.status === 'released' || spec.status === 'retired'" :label="t('New version')" :disabled="busy" @click="newVersion" />
      <p v-if="spec.held" class="w-full rounded-3 border border-outline-amber-3 bg-surface-amber-2 px-3 py-2 text-base text-ink-amber-8">{{ spec.held }}</p>
      <template v-if="spec.status === 'released' && !spec.held">
        <select v-model="faiReason" class="wq-input"><option v-for="(label, k) in REASONS" :key="k" :value="k">{{ t(label) }}</option></select>
        <select v-if="spec.earlier.length" v-model="faiDelta" class="wq-input"><option value="">{{ t('All characteristics') }}</option>
          <option v-for="e in spec.earlier" :key="e.id" :value="e.id">{{ t('Only what changed since revision {rev}', { rev: e.drawing_rev || e.id }) }}</option></select>
        <Button variant="solid" :label="t('Start a first article report')" :disabled="busy" @click="newFai" />
      </template>
    </div>
    <ul v-if="editable && spec.problems.length" class="mb-4 list-disc pl-6 text-sm text-ink-amber-7">
      <li v-for="p in spec.problems.slice(0, 8)" :key="p">{{ p }}</li>
      <li v-if="spec.problems.length > 8">{{ t('and {n} more', { n: spec.problems.length - 8 }) }}</li>
    </ul>
    <section class="wq-panel overflow-x-auto p-5">
      <table class="wq-table text-sm"><thead><tr><th>{{ t('No.') }}</th><th>{{ t('Requirement') }}</th>
        <th v-for="f in FIELDS" :key="f">{{ t(fieldLabel[f]) }}</th><th>{{ t('CC / SC') }}</th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.no">
          <td class="font-mono">{{ r.no }}</td>
          <td class="whitespace-nowrap">{{ r.characteristic?.description }} <span class="font-mono text-ink-gray-6">{{ r.characteristic ? limitText(r.characteristic) : '' }}</span></td>
          <td v-for="f in FIELDS" :key="f"><input v-if="editable" v-model="r[f]" class="wq-input w-36" maxlength="300"><span v-else>{{ r[f] }}</span></td>
          <td><select v-if="editable" v-model="r.special" class="wq-input"><option value="" /><option>CC</option><option>SC</option></select><span v-else>{{ r.special }}</span></td>
        </tr></tbody></table>
    </section>
    <form v-if="editable" class="wq-panel mt-5 flex flex-wrap items-end gap-3 p-5" @submit.prevent="release">
      <p class="w-full text-sm text-ink-gray-7">{{ t('Releasing freezes this specification; a change is a new version, and releasing that retires this one. Save your changes first.') }}</p>
      <label class="wq-field">{{ t('Your password') }}<input v-model="pw" type="password" class="wq-input" autocomplete="current-password"></label>
      <Button type="submit" variant="solid" :label="t('Sign and release')" :disabled="!pw || busy || spec.problems.length > 0" />
    </form>
    <Trail class="mt-5" :items="spec.signatures" kind="signatures" />
    <Trail class="mt-3" :items="spec.history" />
  </template>
</template>
