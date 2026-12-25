<script setup>
// One inspection plan (ADR-0017, 17b): its AQL and characteristics while a draft; enabled with a password and then
// frozen; a change is a new version.
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import PlanLayers from '../components/PlanLayers.vue'
import { api } from '../api'
import { ago } from '../format'
import { t } from '../i18n'

const route = useRoute()
const router = useRouter()
const p = ref(null)
const error = ref('')
const done = ref('')
const busy = ref(false)
const aql = ref('')
const chars = ref([])
const note = ref('')
const password = ref('')
const layers = ref([])
const accept = ref({ critical: 0, major: 0, minor: 0 })
const copyTo = ref('')
// a characteristic's known defects are written one per line, "major: Dirt inside"
const toText = (ds) => (ds || []).map((d) => `${d.severity}: ${d.name}`).join('\n')
const fromText = (s) => String(s || '').split('\n').map((x) => x.trim()).filter(Boolean).map((x) => {
  const m = /^(critical|major|minor|致命|主要|次要)\s*[:：]\s*(.*)$/i.exec(x)
  return m ? { severity: { 致命: 'critical', 主要: 'major', 次要: 'minor' }[m[1]] || m[1].toLowerCase(), name: m[2] } : { severity: null, name: x }
})
const draft = computed(() => p.value?.status === 'draft')

function fill(v) {
  p.value = v
  aql.value = String(v.aql)
  note.value = v.note || ''
  chars.value = v.characteristics.map((c) => ({ ...c, lsl: c.lsl ?? '', usl: c.usl ?? '', layer: c.layer ?? '', severity: c.severity ?? '', defectText: toText(c.defects) }))
  layers.value = (v.layers || []).map((x) => ({ ...x, n: x.n ?? '', aql: x.aql ?? '' }))
  accept.value = { critical: 0, major: 0, minor: 0, ...(v.accept || {}) }
}
async function load() {
  error.value = ''
  try { fill(await api(`/api/iqc/plans/${route.params.id}`)) } catch (e) { error.value = e.message }
}
watch(() => route.params.id, load, { immediate: true })
async function call(path, method, body, message) {
  error.value = ''; done.value = ''; busy.value = true
  try {
    const v = await api(path, { method, body })
    if (v.id !== p.value.id) router.push(`/quality/iqc/plans/${v.id}`)
    fill(v); done.value = message; password.value = ''
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
const num = (v) => (v === '' || v === null ? null : Number(v))
const save = () => call(`/api/iqc/plans/${p.value.id}`, 'PUT', { aql: Number(aql.value), note: note.value,
  layers: layers.value.map((x) => ({ name: x.name, how: x.how, n: x.how === 'fixed' ? num(x.n) : null, aql: x.how === 'table' ? num(x.aql) : null })),
  accept: { critical: num(accept.value.critical), major: num(accept.value.major), minor: accept.value.minor === 'table' ? 'table' : num(accept.value.minor) },
  characteristics: chars.value.map(({ defectText, ...c }) => ({ ...c, layer: layers.value.length ? c.layer : null, defects: layers.value.length && c.kind === 'attribute' ? fromText(defectText) : null, lsl: c.kind === 'measured' ? num(c.lsl) : null, usl: c.kind === 'measured' ? num(c.usl) : null, unit: c.kind === 'measured' ? c.unit : '' })) }, t('Saved.'))
const enable = () => call(`/api/iqc/plans/${p.value.id}/enable`, 'POST', { password: password.value, seen: p.value.updated_at }, t('Enabled: lots of this item are now inspected to this plan.'))
const discard = () => call(`/api/iqc/plans/${p.value.id}/discard`, 'POST', {}, t('Discarded.'))
const newVersion = () => call(`/api/iqc/plans/${p.value.id}/new-version`, 'POST', {}, t('A new draft version: change it, then have it enabled.'))
const add = () => chars.value.push({ name: '', kind: layers.value.length ? 'attribute' : 'measured', lsl: '', usl: '', unit: '', method: '', layer: layers.value.length === 1 ? layers.value[0].name : '', severity: '', defectText: '' })
const copied = ref([])
async function copy() {
  error.value = ''; done.value = ''; busy.value = true
  try {
    const v = await api(`/api/iqc/plans/${p.value.id}/copy`, { method: 'POST', body: { items: copyTo.value.split(/[\s,，;；]+/).filter(Boolean) } })
    copied.value = v.copied; copyTo.value = ''; done.value = t('{n} draft plans made. Change what differs, then have each enabled.', { n: v.copied.length })
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
const noSeverity = computed(() => chars.value.filter((c) => !c.severity).length)
const fillSeverity = (s) => chars.value.forEach((c) => { c.severity ||= s })
const src = (c) => p.value?.sources?.chars?.[c.name] || null
const byLayer = computed(() => (p.value?.layers ? p.value.layers.map((x) => ({ ...x, chars: p.value.characteristics.filter((c) => c.layer === x.name) })) : [{ name: null, chars: p.value?.characteristics || [] }]))
const sampleText = (x) => x.how === 'fixed' ? t('{n} pieces', { n: x.n }) : x.how === 'ask' ? t('set when the lot arrives') : x.aql ? t('from the sampling table, AQL {aql}', { aql: x.aql }) : t('from the sampling table')
const limits = (c) => c.kind === 'attribute' ? t('pass / fail') : [c.lsl !== null && c.lsl !== '' ? `≥ ${c.lsl}` : '', c.usl !== null && c.usl !== '' ? `≤ ${c.usl}` : ''].filter(Boolean).join(' ' + t('and') + ' ') + (c.unit ? ` ${c.unit}` : '')
</script>

<template>
  <PageTop :crumbs="[{ label: t('Incoming inspection'), to: '/quality/iqc?tab=plans' }]">
    <template #title>{{ p ? t('Plan for {item}, version {v}', { item: p.item_code, v: p.version }) : t('Plan') }}</template>
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>
  <template v-if="p">
    <section data-help="iqc-plan" class="wq-panel mb-5 p-5">
      <div class="mb-3 flex flex-wrap items-center gap-2">
        <Badge :theme="p.status === 'enabled' ? 'green' : draft ? 'amber' : 'gray'" :label="t(p.status)" />
        <span class="text-sm text-ink-gray-5">{{ t('drafted by {who} {when}', { who: p.created_by, when: ago(p.created_at) }) }}<template v-if="p.enabled_by"> · {{ t('enabled by {who} {when}', { who: p.enabled_by, when: ago(p.enabled_at) }) }}
          · {{ t('fingerprint {fp}', { fp: p.fingerprint.slice(0, 12) + '…' }) }}</template></span>
      </div>
      <p v-if="p.sources" class="mb-3 text-sm text-ink-gray-7">{{ t('Drafted from:') }} <RouterLink v-for="d in p.sources.docs" :key="d.id" :to="`/documents/${d.id}`" class="wq-link me-2">{{ d.number }}.{{ d.revision }}</RouterLink></p>
      <p v-for="d in p.outdated" :key="d.number" class="mb-3 rounded-3 bg-surface-amber-1 px-3 py-2 text-sm text-ink-amber-8">{{ t('{number} is at revision {to} now; this plan was drafted from {from}. Check what changed and make a new version if needed.', { number: d.number, to: d.to, from: d.from }) }} <RouterLink :to="`/documents/${d.id}`" class="wq-link">{{ t('Open') }}</RouterLink></p>
      <template v-if="draft && p.can_edit">
        <div class="mb-3 flex flex-wrap items-end gap-3">
          <label class="wq-field">AQL<input v-model="aql" class="wq-input w-24" inputmode="decimal"></label>
          <label class="wq-field grow">{{ t('Note') }}<input v-model="note" class="wq-input"></label>
        </div>
        <PlanLayers v-model:layers="layers" v-model:accept="accept" />
        <p v-if="layers.length && noSeverity" class="fill mb-3 flex flex-wrap items-center gap-2 text-sm text-ink-gray-7">{{ t('{n} checks do not say how bad failing them is. Set all of them to', { n: noSeverity }) }}
          <Button v-for="s in ['critical', 'major', 'minor']" :key="s" size="sm" :label="t(`defect::${s}`)" @click="fillSeverity(s)" /></p>
        <div class="overflow-x-auto"><table class="chars wq-table text-sm">
          <thead><tr><th>{{ t('Characteristic') }}</th><th v-if="layers.length">{{ t('Layer') }}</th><th v-if="layers.length">{{ t('If it fails') }}</th><th>{{ t('Kind') }}</th><th>{{ t('Lower limit') }}</th><th>{{ t('Upper limit') }}</th><th>{{ t('Unit') }}</th><th>{{ t('Method') }}</th><th :title="t('A general characteristic may be tested on one lot in N once the supplier earns it (skip-lot rule, Incoming inspection page)')">{{ t('Skip-lot') }}</th><th /></tr></thead>
          <tbody><tr v-for="(c, i) in chars" :key="i">
            <td><input v-model="c.name" class="wq-input w-40">
              <span v-if="src(c)?.problem" class="problem mt-1 block max-w-56 text-xs text-ink-amber-7">{{ src(c).problem }}</span>
              <span v-else-if="src(c)?.typed_by" class="mt-1 block max-w-56 text-xs text-ink-gray-5">{{ t('limits typed by {who}', { who: src(c).typed_by }) }}</span>
              <span v-if="src(c)?.quote" class="mt-1 block max-w-56 text-xs text-ink-gray-5"><RouterLink v-if="src(c).document_id" :to="`/documents/${src(c).document_id}`" class="wq-link">{{ src(c).number }}</RouterLink> “{{ src(c).quote }}”<template v-if="src(c).tolerance_quote"> “{{ src(c).tolerance_quote }}”</template></span></td>
            <td v-if="layers.length"><select v-model="c.layer" class="wq-select"><option value="" /><option v-for="x in layers" :key="x.name" :value="x.name">{{ x.name }}</option></select></td>
            <td v-if="layers.length"><select v-model="c.severity" class="wq-select"><option value="" /><option v-for="s in ['critical', 'major', 'minor']" :key="s" :value="s">{{ t(`defect::${s}`) }}</option></select>
              <textarea v-if="c.kind === 'attribute'" v-model="c.defectText" rows="3" class="wq-input mt-1 h-auto w-56" :aria-label="t('Known defects')" :placeholder="t('Known defects, one per line, for example major: Dirt inside')" /></td>
            <td><select v-model="c.kind" class="wq-select"><option value="measured">{{ t('measured') }}</option><option value="attribute">{{ t('pass / fail') }}</option></select></td>
            <td><input v-model="c.lsl" :disabled="c.kind !== 'measured'" class="wq-input w-24" inputmode="decimal"></td>
            <td><input v-model="c.usl" :disabled="c.kind !== 'measured'" class="wq-input w-24" inputmode="decimal"></td>
            <td><input v-model="c.unit" :disabled="c.kind !== 'measured'" class="wq-input w-20"></td>
            <td><input v-model="c.method" class="wq-input w-48"></td>
            <td class="text-center"><input v-model="c.skip_lot" type="checkbox"></td>
            <td><Button size="sm" variant="ghost" :label="t('Remove')" @click="chars.splice(i, 1)" /></td></tr></tbody></table></div>
        <div class="mt-3 flex flex-wrap gap-2">
          <Button :label="t('Add a characteristic')" icon-left="lucide-plus" @click="add" />
          <Button variant="solid" :label="t('Save')" :loading="busy" @click="save" />
          <Button :label="t('Discard the draft')" @click="discard" />
        </div>
        <div v-if="p.can_configure" data-help="iqc-plan-enable" class="mt-5 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-4">
          <p class="wq-muted w-full">{{ t('Save first. Enabling freezes the plan and retires the version in use.') }}<template v-if="p.settings.plan_by_other">{{ ' ' + t('Someone other than {who} enables it.', { who: p.created_by }) }}</template></p>
          <label class="wq-field">{{ t('Your password') }}<input v-model="password" type="password" class="wq-input w-48" autocomplete="current-password"></label>
          <Button variant="solid" :label="t('Enable (sign)')" :disabled="!password" :loading="busy" @click="enable" />
        </div>
      </template>
      <template v-else>
        <p class="mb-2 text-base">AQL {{ p.aql }}<template v-if="p.note"> · {{ p.note }}</template></p>
        <p v-if="p.accept" class="mb-3 text-sm text-ink-gray-7">{{ t('Units allowed to fail in a layer:') }} {{ t('defect::critical') }} {{ p.accept.critical }}, {{ t('defect::major') }} {{ p.accept.major }}, {{ t('defect::minor') }} {{ p.accept.minor === 'table' ? t('Ac of the sampling table') : p.accept.minor }}</p>
        <div v-for="x in byLayer" :key="x.name || ''" class="mb-3">
          <h3 v-if="x.name" class="mb-1 text-base font-medium">{{ x.name }} <span class="font-normal text-ink-gray-5">{{ sampleText(x) }}</span></h3>
          <table class="wq-table text-sm"><thead><tr><th>{{ t('Characteristic') }}</th><th v-if="x.name">{{ t('If it fails') }}</th><th>{{ t('Limits') }}</th><th>{{ t('Method') }}</th></tr></thead>
            <tbody><tr v-for="c in x.chars" :key="c.name"><td>{{ c.name }}<span v-if="c.skip_lot" class="wq-muted"> · {{ t('skip-lot') }}</span><span v-if="src(c)?.quote" class="block text-xs text-ink-gray-5">{{ src(c).number }} “{{ src(c).quote }}”</span></td>
              <td v-if="x.name">{{ t(`defect::${c.severity}`) }}<span v-for="d in c.defects || []" :key="d.name" class="block text-ink-gray-5">{{ d.name }} ({{ t(`defect::${d.severity}`) }})</span></td><td>{{ limits(c) }}</td><td>{{ c.method }}</td></tr></tbody></table></div>
        <Button v-if="p.can_edit && p.status !== 'discarded' && !p.versions.some((v) => v.status === 'draft')" class="mt-3" :label="t('Make a new version')" @click="newVersion" />
      </template>
      <form v-if="p.can_edit && p.characteristics.length && p.status !== 'discarded'" class="copy mt-5 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-4" @submit.prevent="copy">
        <label class="wq-field grow">{{ t('Copy this plan to other items (sizes of the same product)') }}<input v-model="copyTo" class="wq-input" :placeholder="t('Item numbers, separated by spaces')"></label>
        <Button type="submit" :label="t('Copy')" :disabled="!copyTo.trim()" :loading="busy" />
        <p v-if="copied.length" class="w-full text-sm"><RouterLink v-for="x in copied" :key="x.id" :to="`/quality/iqc/plans/${x.id}`" class="wq-link me-3">{{ x.item_code }}</RouterLink></p>
      </form>
    </section>
    <section class="wq-panel p-5 text-sm">
      <h2 class="wq-h2">{{ t('Versions and history') }}</h2>
      <ul class="mb-3"><li v-for="v in p.versions" :key="v.id"><RouterLink :to="`/quality/iqc/plans/${v.id}`" class="wq-link">{{ t('version {n}', { n: v.version }) }}</RouterLink> {{ t(v.status) }}</li></ul>
      <ul><li v-for="(x, i) in p.history" :key="i" class="text-ink-gray-7">{{ ago(x.at) }} · {{ x.email }} · {{ t(x.action) }} {{ x.note }}</li>
        <li v-for="(s, i) in p.signatures" :key="`s${i}`" class="text-ink-gray-7">{{ ago(s.at) }} · {{ t('signed by {name} ({email}): {meaning}', { name: s.name, email: s.email, meaning: s.meaning }) }}</li></ul>
    </section>
  </template>
</template>
