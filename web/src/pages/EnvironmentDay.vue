<script setup>
// One day of temperature and humidity (ADR-0050): the result, what stood out, every sensor, and the signature.
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { label } from '../ui/themes'
import { t } from '../i18n'

const route = useRoute()
const d = ref(null), error = ref(''), done = ref(''), busy = ref(false)
const f = ref({ note: '', password: '' })
const THEME = { pass: 'green', warning: 'amber', fail: 'red', incomplete: 'gray', unknown: 'gray' }
const DO = {
  warning: 'Check the air conditioning, the dehumidifier and the doors. Write what you found and did, then sign.',
  incomplete: 'Check the battery, the gateway and the internet connection. Load the missing readings, or explain the gap, then sign.',
  fail: 'An investigation is open. Put product that may be affected on hold, ask the manufacturer about the impact, and record the cause and the actions there. Write here what was done at once, then sign.',
  unknown: 'This day could not be judged: the limits are not set, or a sensor has none.',
}
async function load() { error.value = ''; done.value = ''; try { d.value = await api(`/api/quality/environment/${route.params.day}`); f.value = { note: '', password: '' } } catch (e) { error.value = e.message; d.value = null } }
watch(() => route.params.day, load, { immediate: true })
async function sign() {
  error.value = ''; busy.value = true
  try { d.value = await api(`/api/quality/environment/${route.params.day}/sign`, { method: 'POST', body: f.value }); done.value = t('Signed.') } catch (e) { error.value = e.message } finally { busy.value = false; f.value.password = '' }
}
const kinds = computed(() => [...new Set((d.value?.content.sensors || []).map((s) => s.kind))])
const time = (x) => x.replace('T', ' ').slice(5, 16)
const at = (x) => new Date(x).toLocaleString()
const signs = computed(() => d.value?.can_sign && d.value.result !== 'unknown')
</script>

<template>
  <PageTop :crumbs="[{ label: t('Temperature and humidity'), to: '/quality/environment' }]"><template #title>{{ route.params.day }}</template>
    <Badge v-if="d" size="lg" :theme="THEME[d.result]" :label="d.word" /></PageTop>
  <p v-if="error" class="wq-error mb-4" role="alert">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7" role="status">{{ done }}</p>
  <template v-if="d">
    <nav class="mb-4 flex gap-4 text-base"><RouterLink v-if="d.near.before" :to="`/quality/environment/${d.near.before}`" class="wq-link">← {{ d.near.before }}</RouterLink><RouterLink v-if="d.near.after" :to="`/quality/environment/${d.near.after}`" class="wq-link">{{ d.near.after }} →</RouterLink></nav>

    <section v-if="d.result !== 'pass'" class="wq-panel mb-5 max-w-4xl p-5">
      <h2 class="wq-h2">{{ t('What stood out') }}</h2>
      <ul class="ms-5 list-disc text-base text-ink-gray-8">
        <li v-for="l in d.lines" :key="l.text" :class="l.result === 'fail' ? 'font-medium text-ink-red-7' : ''">{{ l.text }}</li>
        <li v-for="g in d.content.gaps" :key="g.sensor + g.from">{{ t('{sensor}: no reading from {from} to {to}', { sensor: g.sensor, from: time(g.from), to: time(g.to) }) }}</li>
        <li v-for="s in d.content.unread" :key="s">{{ t('{sensor}: no limits are set for this sensor', { sensor: s }) }}</li></ul>
      <p class="mt-3 text-base text-ink-gray-7">{{ t(DO[d.result]) }}</p>
      <p v-if="d.ncr_id" class="mt-2 text-base"><RouterLink :to="`/quality/ncr/${d.ncr_id}`" class="wq-link">{{ t('Investigation {name}', { name: d.ncr }) }}</RouterLink> ({{ t(label(d.ncr_status)) }})</p>
    </section>

    <section v-if="signs || d.signed_by" data-help="environment-sign" class="wq-panel mb-5 max-w-4xl p-5">
      <h2 class="wq-h2">{{ t('Review') }}</h2>
      <template v-if="d.signed_by"><p class="text-base text-ink-gray-8">{{ t('Signed by {who} on {when}.', { who: d.signed_by, when: at(d.signed_at) }) }}</p><p v-if="d.note" class="mt-1 whitespace-pre-line text-base text-ink-gray-7">{{ d.note }}</p></template>
      <form v-else @submit.prevent="sign">
        <label class="wq-field">{{ d.result === 'pass' ? t('Note (optional)') : t('What was found and what was done') }}<textarea v-model="f.note" rows="3" class="wq-textarea" /></label>
        <div class="mt-3 flex flex-wrap items-end gap-2"><label class="wq-field">{{ t('Your password to sign') }}<input v-model="f.password" type="password" class="wq-input w-56" autocomplete="current-password"></label>
          <Button type="submit" variant="solid" icon-left="lucide-pen-line" :loading="busy" :disabled="!f.password || (d.result !== 'pass' && !f.note.trim())" :label="t('Sign')" /></div>
      </form>
    </section>
    <p v-else-if="d.week" class="mb-5 text-base"><RouterLink :to="`/quality/environment?tab=week&week=${d.week}`" class="wq-link">{{ t('Signed with its week: open the week') }}</RouterLink></p>
    <p v-else-if="d.config" class="wq-muted mb-5">{{ t('Waits for the signature of {names}.', { names: d.config.signers.join(', ') }) }}</p>
    <p v-for="e in d.earlier" :key="e.revision" class="wq-muted mb-2">{{ t('Earlier revision {n}, signed by {who}: {note}. Data that came later changed the day.', { n: e.revision, who: e.signed_by, note: e.note || '—' }) }}</p>

    <ul v-if="d.slow.length" class="mb-5 ms-5 list-disc text-base text-ink-gray-7"><li v-for="s in d.slow" :key="s">{{ s }}</li></ul>
    <section v-for="k in kinds" :key="k" class="mb-5"><h2 class="wq-h2">{{ k }}</h2>
      <div class="wq-panel max-w-4xl overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Sensor') }}</th><th class="text-right">{{ t('Lowest') }}</th><th class="text-right">{{ t('Highest') }}</th><th class="text-right">{{ t('Readings') }}</th><th></th></tr></thead>
        <tbody><tr v-for="s in d.content.sensors.filter((x) => x.kind === k)" :key="s.sensor"><td>{{ s.sensor }}</td><td class="text-right">{{ s.low ?? '—' }}</td><td class="text-right">{{ s.high ?? '—' }} {{ s.unit }}</td><td class="text-right">{{ s.readings }}</td>
          <td><Badge v-if="s.result !== 'pass'" :theme="THEME[s.result]" :label="t(s.result)" /></td></tr></tbody></table></div></section>
  </template>
</template>
