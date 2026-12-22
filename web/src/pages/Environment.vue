<script setup>
// Temperature and humidity of the warehouse (ADR-0050): load the export, the reports by day, the week with its PDF
// and email text, and the settings.
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import EnvDays from '../components/EnvDays.vue'
import { api, apiForm } from '../api'
import { ago } from '../format'
import { t } from '../i18n'

const route = useRoute(), router = useRouter()
const v = ref(null), w = ref(null), error = ref(''), done = ref(''), busy = ref(false)
const TABS = { days: 'Days', week: 'Week', settings: 'Settings' }
const tab = computed({ get: () => route.query.tab || (v.value && !v.value.config ? 'settings' : 'days'), set: (x) => router.replace({ query: { ...route.query, tab: x } }) })
const THEME = { pass: 'green', warning: 'amber', fail: 'red', incomplete: 'gray', unknown: 'gray' }
const cfg = ref(null), reason = ref(''), why = ref({}), address = ref('')
const blank = () => ({ name: '', match: '', unit: '', min: '', warn_low: '', warn_high: '', max: '', limit_fails: true })
const NUM = ['min', 'warn_low', 'warn_high', 'max']
function show(x) {
  v.value = x
  const c = x.config || { kinds: [blank()], max_gap_minutes: 150, daily: false, report_hour: 7, signers: [], alert: [] }
  cfg.value = { daily: false, report_hour: 7, ...c, kinds: c.kinds.map((k) => ({ ...k, ...Object.fromEntries(NUM.map((n) => [n, k[n] ?? ''])) })), signers: [...c.signers], alert: [...c.alert] }
}
async function guard(fn) { error.value = ''; done.value = ''; busy.value = true; try { await fn() } catch (e) { error.value = e.message } finally { busy.value = false } }
const load = () => guard(async () => show(await api('/api/quality/environment')))
load()
const upload = (e) => { const file = e.target.files[0]; e.target.value = ''; if (file) guard(async () => {
  const form = new FormData(); form.append('file', file)
  const r = await apiForm('/api/quality/environment/readings', form)
  show(await api('/api/quality/environment'))
  done.value = t('{new} new readings of {n}, for {from} to {to}.', { new: r.import.new, n: r.import.readings, from: r.days[0], to: r.days.at(-1) }) + (r.import.refused.length ? ' ' + t('{n} lines could not be read.', { n: r.import.refused.length }) : '')
}) }
const save = () => guard(async () => {
  const kinds = cfg.value.kinds.map((k) => ({ ...k, ...Object.fromEntries(NUM.map((n) => [n, k[n] === '' ? null : Number(k[n])])) }))
  show(await api('/api/quality/environment/settings', { method: 'PUT', body: { config: { ...cfg.value, kinds, max_gap_minutes: Number(cfg.value.max_gap_minutes), report_hour: Number(cfg.value.report_hour) }, reason: reason.value } }))
  reason.value = ''; done.value = t('Saved. Days that are not signed yet were judged again.')
})
const connect = () => guard(async () => { address.value = (await api('/api/quality/environment/address', { method: 'POST' })).address; v.value = await api('/api/quality/environment') })
const sensor = (s) => guard(async () => { show(await api(`/api/quality/environment/sensors/${s.id}`, { method: 'POST', body: { active: !s.active, reason: why.value[s.id] || '' } })); why.value[s.id] = '' })
// the week people file: Sunday to Saturday
const sunday = (iso) => { const d = new Date(`${iso}T12:00:00Z`); d.setUTCDate(d.getUTCDate() - d.getUTCDay()); return d.toISOString().slice(0, 10) }
const start = computed(() => route.query.week || (v.value?.days.length ? sunday(v.value.days[0].day) : ''))
const move = (n) => { const d = new Date(`${start.value}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n * 7); router.replace({ query: { tab: 'week', week: d.toISOString().slice(0, 10) } }) }
watch([tab, start], () => { if (tab.value === 'week' && start.value) guard(async () => { w.value = await api(`/api/quality/environment/week/${start.value}`) }) }, { immediate: true })
const copy = async (x) => { await navigator.clipboard.writeText(x); done.value = t('Copied.') }
const flip = (list, p) => { const i = list.indexOf(p); i < 0 ? list.push(p) : list.splice(i, 1) }
const tone = (k, x) => { const c = v.value.config?.kinds.find((q) => q.name === k.name); if (x === null || !c) return ''
  const bad = (c.min !== null && (x < c.min || (c.limit_fails && x === c.min))) || (c.max !== null && (x > c.max || (c.limit_fails && x === c.max)))
  return bad ? 'bg-surface-red-1' : (c.warn_low !== null && x <= c.warn_low) || (c.warn_high !== null && x >= c.warn_high) ? 'bg-surface-amber-1' : '' }
</script>

<template>
  <PageTop :title="t('Temperature and humidity')">
    <label v-if="v?.can_import && v.config" class="wq-upload cursor-pointer text-base underline underline-offset-2">{{ t('Load an export (CSV)') }}<input type="file" accept=".csv" class="sr-only" @change="upload"></label></PageTop>
  <nav class="tabs -mt-2 mb-5 flex gap-5 overflow-x-auto border-b border-outline-gray-2"><a v-for="(l, k) in TABS" :key="k" href="#" class="-mb-px whitespace-nowrap border-b-2 pb-2 text-base" :class="tab === k ? 'border-outline-gray-9 font-medium text-ink-gray-9' : 'border-transparent text-ink-gray-5 hover:text-ink-gray-8'" @click.prevent="tab = k">{{ t(l) }}</a></nav>
  <p v-if="error" class="wq-error mb-4" role="alert">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7" role="status">{{ done }}</p>

  <template v-if="v && tab === 'days'">
    <p v-if="!v.config" class="wq-muted">{{ t('Set the limits and who signs first.') }}</p>
    <template v-else>
      <EnvDays v-if="v.days.length" class="mb-5" :days="v.days.slice(0, 7).reverse()" />
      <p v-if="!v.days.length" class="wq-muted">{{ t('No reports yet. Load the export of your monitoring system.') }}</p>
      <div v-else data-help="environment-days" class="wq-panel max-w-4xl overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Day') }}</th><th>{{ t('Result') }}</th><th>{{ t('What stood out') }}</th><th>{{ t('Reviewed by') }}</th></tr></thead>
        <tbody><tr v-for="d in v.days" :key="d.day"><td><RouterLink :to="`/quality/environment/${d.day}`" class="wq-link">{{ d.day }}</RouterLink></td><td><Badge :theme="THEME[d.result]" :label="d.word" /></td>
          <td>{{ [d.events && t('{n} times at a warning level or limit', { n: d.events }), d.gaps && t('{n} gaps', { n: d.gaps })].filter(Boolean).join(', ') || '—' }}</td><td>{{ d.signed_by || t('to sign') }}</td></tr></tbody></table></div>
    </template>
  </template>

  <template v-if="v && tab === 'week'">
    <p v-if="!start" class="wq-muted">{{ t('No reports yet. Load the export of your monitoring system.') }}</p>
    <template v-else-if="w">
      <div class="mb-4 flex flex-wrap items-center gap-3"><Button size="sm" icon="lucide-chevron-left" :aria-label="t('Week before')" @click="move(-1)" /><h2 class="text-base font-semibold text-ink-gray-9">{{ w.start }} – {{ w.end }}</h2><Button size="sm" icon="lucide-chevron-right" :aria-label="t('Week after')" @click="move(1)" />
        <Badge size="lg" :theme="THEME[w.result]" :label="w.word" /><a :href="`/api/quality/environment/week/${w.start}/pdf`" class="wq-link text-base" download>{{ t('Download the PDF') }}</a></div>
      <section v-for="k in w.kinds" :key="k.name" data-help="environment-week" class="mb-5"><h3 class="mb-2 text-base font-medium">{{ k.name }} ({{ k.unit }}), {{ t('highest / lowest') }}</h3>
        <div class="wq-panel overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Sensor') }}</th><th v-for="d in w.days" :key="d" class="text-right">{{ d.slice(5) }}</th></tr></thead>
          <tbody><tr v-for="s in k.sensors" :key="s.sensor"><td class="whitespace-nowrap">{{ s.sensor }}</td><td v-for="(x, i) in s.high" :key="i" class="whitespace-nowrap text-right"><span class="rounded-1 px-1" :class="tone(k, x)">{{ x ?? '—' }}</span> / <span class="rounded-1 px-1" :class="tone(k, s.low[i])">{{ s.low[i] ?? '—' }}</span></td></tr></tbody></table></div></section>
      <section class="wq-panel max-w-4xl p-5"><h3 class="mb-2 text-base font-medium">{{ t('Email text') }}</h3><p class="text-base font-medium">{{ w.mail.subject }}</p><pre class="mt-2 whitespace-pre-wrap font-sans text-base text-ink-gray-8">{{ w.mail.body }}</pre><Button class="mt-3" size="sm" icon-left="lucide-copy" :label="t('Copy')" @click="copy(`${w.mail.subject}\n\n${w.mail.body}`)" /></section>
    </template>
  </template>

  <template v-if="v && tab === 'settings' && cfg">
    <fieldset :disabled="!v.can_configure" data-help="environment-settings" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2">{{ t('Limits') }}</h2>
      <p class="wq-muted mb-3 max-w-3xl">{{ t('One line for each kind of sensor. A sensor belongs to the kind whose word is in its name. Leave a field empty where there is no limit.') }}</p>
      <div class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Kind') }}</th><th>{{ t('Word in the name') }}</th><th>{{ t('Unit') }}</th><th>{{ t('Lowest allowed') }}</th><th>{{ t('Low warning') }}</th><th>{{ t('High warning') }}</th><th>{{ t('Highest allowed') }}</th><th>{{ t('Exactly at the limit fails') }}</th><th></th></tr></thead>
        <tbody><tr v-for="(k, n) in cfg.kinds" :key="n"><td><input v-model="k.name" class="wq-input w-32" :aria-label="t('Kind')"></td><td><input v-model="k.match" class="wq-input w-24" :aria-label="t('Word in the name')"></td><td><input v-model="k.unit" class="wq-input w-16" :aria-label="t('Unit')"></td>
          <td v-for="x in NUM" :key="x"><input v-model="k[x]" type="number" step="any" class="wq-input w-24" :aria-label="x"></td><td><input v-model="k.limit_fails" type="checkbox" class="form-checkbox" :aria-label="t('Exactly at the limit fails')"></td>
          <td><Button size="sm" variant="ghost" :label="t('Remove')" @click="cfg.kinds.splice(n, 1)" /></td></tr></tbody></table></div>
      <Button class="mt-2" size="sm" :label="t('Add a kind')" @click="cfg.kinds.push(blank())" />
      <label class="wq-field mt-4 max-w-sm">{{ t('Longest time without a reading (minutes)') }}<input v-model="cfg.max_gap_minutes" type="number" min="5" max="1440" class="wq-input w-32"></label>
      <label class="wq-field mt-3 max-w-sm">{{ t('Hour of the daily report (0 to 23)') }}<input v-model="cfg.report_hour" type="number" min="0" max="23" class="wq-input w-32"></label>
      <label class="mt-3 flex max-w-3xl items-start gap-2 text-base"><input v-model="cfg.daily" type="checkbox" class="form-checkbox mt-0.5"><span>{{ t('Readings arrive by themselves every day. A day without any readings is then reported as incomplete.') }}</span></label>
      <div class="mt-4 grid max-w-4xl gap-4 md:grid-cols-2">
        <div v-for="[key, l] in [['signers', t('Who signs the daily report')], ['alert', t('Who else is told when a limit is passed')]]" :key="key"><h3 class="mb-1 text-sm text-ink-gray-6">{{ l }}</h3>
          <label v-for="p in v.people" :key="p" class="flex items-center gap-2 py-0.5 text-base"><input type="checkbox" class="form-checkbox" :checked="cfg[key].includes(p)" @change="flip(cfg[key], p)">{{ p }}</label></div></div>
      <div v-if="v.can_configure" class="mt-4 flex flex-wrap items-center gap-2"><input v-model="reason" class="wq-input w-80 max-w-full" :placeholder="t('Reason, e.g. the procedure that asks for it')" :aria-label="t('Reason')"><Button variant="solid" :loading="busy" :disabled="!reason.trim()" :label="t('Save')" @click="save" /></div>
      <p v-for="c in v.changes.slice(0, 3)" :key="c.at" class="wq-muted mt-1">{{ c.email }}, {{ ago(c.at) }}: {{ c.reason }}</p>
    </fieldset>
    <section v-if="v.can_connect && v.config" data-help="environment-connect" class="wq-panel mb-5 max-w-4xl p-5"><h2 class="wq-h2">{{ t('Automatic readings') }}</h2>
      <p class="text-base text-ink-gray-7">{{ v.sender ? (v.sender.last_used_at ? t('Connected. The last message came {when}.', { when: ago(v.sender.last_used_at) }) : t('An address was made {when}. Nothing has arrived yet.', { when: ago(v.sender.created_at) })) : t('The monitoring system can send each reading here the moment it has it. You are then told at once when a limit is passed.') }}</p>
      <ol class="my-3 ms-5 list-decimal text-base text-ink-gray-8"><li>{{ t('Make the address below.') }}</li><li>{{ t('Give it to the administrator of the monitoring system. In iMonnit it is the address of a data webhook (HTTP POST, JSON).') }}</li><li>{{ t('When the first readings are here, tick “Readings arrive by themselves” above and save.') }}</li></ol>
      <Button size="sm" :loading="busy" :label="v.sender ? t('Make a new address') : t('Make the address')" @click="connect" /><span v-if="v.sender" class="wq-muted ms-2">{{ t('A new address switches off the old one.') }}</span>
      <div v-if="address" class="mt-3"><p class="wq-muted mb-1">{{ t('Shown only now. Whoever has it can send readings, nothing else.') }}</p><code class="block break-all rounded-3 bg-surface-gray-2 p-2 text-sm">{{ address }}</code><Button class="mt-2" size="sm" icon-left="lucide-copy" :label="t('Copy')" @click="copy(address)" /></div></section>
    <section v-if="v.sensors.length" class="mb-5"><h2 class="wq-h2">{{ t('Sensors') }}</h2>
      <div class="wq-panel max-w-4xl overflow-x-auto"><table class="wq-table text-sm"><tbody><tr v-for="s in v.sensors" :key="s.id" :class="s.active ? '' : 'text-ink-gray-5'"><td>{{ s.name }}</td><td>{{ s.active ? '' : t('not in use: {why}', { why: s.changed }) }}</td>
        <td v-if="v.can_configure"><form class="flex items-center gap-2" @submit.prevent="sensor(s)"><input v-model="why[s.id]" class="wq-input w-48" :placeholder="t('Reason')" :aria-label="t('Reason')"><Button type="submit" size="sm" :disabled="!why[s.id]?.trim()" :label="s.active ? t('Take out of use') : t('Use again')" /></form></td></tr></tbody></table></div></section>
    <section v-if="v.imports.length"><h2 class="wq-h2">{{ t('Files loaded') }}</h2><ul class="text-sm text-ink-gray-7"><li v-for="i in v.imports" :key="i.id">{{ i.file_name }}: {{ t('{new} new readings of {n}', { new: i.new, n: i.readings }) }} · {{ i.email }}, {{ ago(i.at) }}</li></ul></section>
  </template>
</template>
