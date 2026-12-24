<script setup>
// One retained sample (ADR-0069): where it is and until when, taking pieces out with Quality's approval, checks.
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import Trail from '../ui/Trail.vue'
import { label } from '../ui/themes'
import { api } from '../api'
import { t } from '../i18n'

const route = useRoute()
const s = ref(null)
const f = ref({})
const ask = ref({})
const d = ref({})
const out = ref({})
const look = ref({})
const ext = ref({})
const error = ref('')
const done = ref('')
const EDIT = ['place', 'conditions', 'conditions_ok', 'expires_on', 'no_expiry', 'supplier', 'po_no', 'description', 'note']
const ST = { retained: 'green', 'in use': 'amber', depleted: 'gray', disposed: 'gray' }
const waiting = computed(() => s.value?.moves.find((m) => !m.decision))
const outside = computed(() => s.value?.moves.find((m) => m.decision === 'approved' && !m.done_on))
const after = computed(() => (waiting.value ? s.value.left - waiting.value.qty : s.value.left))
function set(v) {
  s.value = v
  f.value = Object.fromEntries(EDIT.map((k) => [k, v[k] ?? (k === 'conditions_ok' ? null : '')]))
  ask.value = { kind: 'use', qty: '', reason: '', ref: '' }; d.value = { password: '', note: '' }; out.value = { back: '', note: '' }
  look.value = { place_ok: null, label_ok: null, pack_ok: null, note: '' }; ext.value = { until: '', note: '' }
}
async function load() { error.value = ''; try { set(await api(`/api/samples/${route.params.id}`)) } catch (e) { error.value = e.message } }
watch(() => route.params.id, load, { immediate: true })
async function call(what, body, message) {
  error.value = ''; done.value = ''
  try { set(await api(`/api/samples/${s.value.id}${what}`, { method: what ? 'POST' : 'PUT', body })); done.value = message } catch (e) { error.value = e.message }
}
const changed = () => Object.fromEntries(EDIT.filter((k) => (f.value[k] ?? '') !== (s.value[k] ?? '')).map((k) => [k, f.value[k]]))
const num = (x) => (x === '' ? null : Number(x))
const OKS = [['place_ok', 'In its place'], ['label_ok', 'Label readable'], ['pack_ok', 'Packaging sound']]
</script>

<template>
  <PageTop :title="s ? `${s.name} ${s.item_code}` : t('Retained sample')" :crumbs="[{ label: t('Retained samples'), to: '/quality/samples' }]">
    <Badge v-if="s" :theme="ST[s.state]" size="lg" :label="t(label(s.state))" /><Badge v-if="s?.over" theme="blue" size="lg" :label="t('kept long enough')" /><Badge v-if="s?.check_late" theme="red" size="lg" :label="t('to be looked at')" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>
  <template v-if="s">
    <section data-help="sample-details" class="wq-panel mb-5 p-5">
      <dl class="mb-4 grid gap-x-6 gap-y-1 text-sm md:grid-cols-3">
        <div><dt class="inline text-ink-gray-5">{{ t('Lot number') + ' ' }}</dt><dd class="inline">{{ s.lot_no }}</dd></div>
        <div><dt class="inline text-ink-gray-5">{{ t('Left') + ' ' }}</dt><dd class="inline">{{ t('{n} of {all}', { n: s.left, all: s.qty }) }}</dd></div>
        <div><dt class="inline text-ink-gray-5">{{ t('Keep until') + ' ' }}</dt><dd class="inline"><b>{{ s.keep_until || t('not known') }}</b></dd></div>
        <div><dt class="inline text-ink-gray-5">{{ t('Put away') + ' ' }}</dt><dd class="inline">{{ s.retained_on }}, {{ s.created_by }}</dd></div>
        <div v-if="s.required"><dt class="inline text-ink-gray-5">{{ t('The company keeps') + ' ' }}</dt><dd class="inline">{{ s.required.qty }} ({{ s.required.name }})</dd></div>
        <div v-if="s.inspection"><dt class="inline text-ink-gray-5">{{ t('Inspection') + ' ' }}</dt><dd class="inline"><RouterLink :to="`/quality/iqc/${s.inspection.id}`" class="wq-link">{{ s.inspection.name }}</RouterLink></dd></div>
        <div v-if="s.check_due"><dt class="inline text-ink-gray-5">{{ t('Look at it by') + ' ' }}</dt><dd class="inline">{{ s.check_due }}</dd></div>
      </dl>
      <p v-if="s.few_reason" class="mb-3 text-sm text-ink-gray-7">{{ t('Fewer than the company keeps: {reason}', { reason: s.few_reason }) }}</p>
      <p v-if="s.extended" class="mb-3 text-sm text-ink-gray-7">{{ t('Kept longer: {reason}', { reason: s.extended }) }}</p>
      <p v-if="s.open.length" class="mb-3 rounded-3 bg-surface-amber-1 px-3 py-2 text-sm text-ink-amber-8">{{ t('Open about this lot: {list}. The sample is not disposed of meanwhile.', { list: s.open.join(', ') }) }}</p>
      <fieldset :disabled="!s.can_edit" class="grid gap-3 md:grid-cols-3">
        <label v-for="[k, name] in [['place', 'Where they are'], ['description', 'Description'], ['supplier', 'Supplier'], ['po_no', 'Purchase order']]" :key="k" class="wq-field">{{ t(name) }}<input v-model="f[k]" class="wq-input"></label>
        <label class="wq-field">{{ t('Stored') }}<select v-model="f.conditions" class="wq-select"><option value="" /><option v-for="(name, k) in s.condition_names" :key="k" :value="k">{{ name }}</option></select></label>
        <label class="wq-field">{{ t('Storage as required?') }}<select v-model="f.conditions_ok" class="wq-select"><option :value="null">{{ t('not checked') }}</option><option :value="true">{{ t('yes') }}</option><option :value="false">{{ t('no') }}</option></select></label>
        <label class="wq-field">{{ t('Expires on') }}<input v-model="f.expires_on" type="date" class="wq-input" :disabled="f.no_expiry"></label>
        <label class="flex items-center gap-2 self-end pb-2 text-sm"><input v-model="f.no_expiry" type="checkbox" class="form-checkbox">{{ t('It has no expiry date') }}</label>
        <label class="wq-field md:col-span-3">{{ t('Note') }}<input v-model="f.note" class="wq-input"></label>
      </fieldset>
      <Button v-if="s.can_edit" class="mt-3" :label="t('Save')" :disabled="!Object.keys(changed()).length" @click="call('', changed(), t('Saved.'))" />
    </section>

    <section data-help="sample-out" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('Taking pieces out') }}</h2>
      <table v-if="s.moves.length" class="wq-table mb-4 text-sm"><thead><tr><th>{{ t('What for') }}</th><th>{{ t('Pieces') }}</th><th>{{ t('Asked by') }}</th><th>{{ t('Decided') }}</th><th>{{ t('Result') }}</th></tr></thead>
        <tbody><tr v-for="m in s.moves" :key="m.id"><td>{{ m.kind === 'dispose' ? t('Dispose of') : t('Use') }}: {{ m.reason }} <span v-if="m.ref" class="text-ink-gray-5">({{ m.ref }})</span></td><td>{{ m.qty }}</td><td>{{ m.asked_by }}</td>
          <td><template v-if="m.decision">{{ t(m.decision) }}, {{ m.decided_by }}<div v-if="m.refused" class="text-ink-gray-5">{{ m.refused }}</div></template><Badge v-else theme="amber" :label="t('waiting for a decision')" /></td>
          <td><template v-if="m.done_on">{{ m.kind === 'dispose' ? m.done_on : t('{n} back; {text}', { n: m.back, text: m.finding }) }}</template></td></tr></tbody></table>
      <template v-if="waiting && s.can_decide">
        <p v-if="waiting.asked_by === s.me" class="wq-muted">{{ t('You asked for it; someone else decides.') }}</p>
        <template v-else>
          <p v-if="s.required && waiting.kind === 'use' && after < s.required.qty" class="mb-2 text-sm text-ink-amber-8">{{ t('{n} would stay on the shelf; the company keeps {all}.', { n: after, all: s.required.qty }) }}</p>
          <div class="flex flex-wrap items-end gap-2"><input v-model="d.password" type="password" class="wq-input w-44" :placeholder="t('Your password')" autocomplete="current-password"><Button variant="solid" :label="t('Approve (sign)')" :disabled="!d.password" @click="call('/decide', { approve: true, password: d.password }, t('Approved.'))" />
            <input v-model="d.note" class="wq-input w-72" :placeholder="t('Why it is refused')"><Button :label="t('Refuse (sign)')" :disabled="!d.password || !d.note.trim()" @click="call('/decide', { approve: false, password: d.password, note: d.note }, t('Refused.'))" /></div></template>
      </template>
      <div v-else-if="waiting" class="wq-muted">{{ t('Quality decides.') }}</div>
      <div v-if="outside && s.can_edit" class="mt-2 flex flex-wrap items-end gap-2"><label class="wq-field">{{ t('Pieces back on the shelf') }}<input v-model="out.back" type="number" min="0" :max="outside.qty" class="wq-input w-28"></label><label class="wq-field grow">{{ t('What was seen') }}<input v-model="out.note" class="wq-input"></label><Button variant="solid" :label="t('Write the result')" :disabled="out.back === '' || !out.note.trim()" @click="call('/result', { back: num(out.back), note: out.note }, t('Saved.'))" /></div>
      <form v-if="s.can_edit && !waiting && s.left" class="mt-3 flex flex-wrap items-end gap-2" @submit.prevent="call('/ask', { ...ask, qty: num(ask.qty) }, t('Asked. Quality decides.'))">
        <select v-model="ask.kind" class="wq-select"><option value="use">{{ t('Use') }}</option><option value="dispose">{{ t('Dispose of') }}</option></select><input v-model="ask.qty" type="number" min="1" :max="s.left" class="wq-input w-24" :placeholder="t('Pieces')"><input v-model="ask.reason" class="wq-input min-w-52 grow" :placeholder="t('Why')"><input v-model="ask.ref" class="wq-input w-52" :placeholder="t('Complaint or report number')"><Button type="submit" :label="t('Ask')" :disabled="ask.qty === '' || !ask.reason.trim()" /></form>
      <div v-if="s.can_decide && s.left" class="mt-4 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-4"><label class="wq-field">{{ t('Keep longer, until') }}<input v-model="ext.until" type="date" class="wq-input"></label><input v-model="ext.note" class="wq-input w-72" :placeholder="t('Why')"><Button :label="t('Keep longer')" :disabled="!ext.until || !ext.note.trim()" @click="call('/extend', ext, t('Saved.'))" /></div>
    </section>

    <section data-help="sample-checks" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('Checks') }}</h2>
      <p v-for="c in s.checks" :key="c.id" class="text-sm">{{ c.on_day }}, {{ c.email }}: <span v-for="[k, name] in OKS" :key="k" class="me-3" :class="c[k] ? '' : 'font-medium text-ink-red-7'">{{ t(name) }}: {{ c[k] ? t('yes') : t('no') }}</span>{{ c.note }}</p>
      <div v-if="s.can_edit && s.left" class="mt-3 flex flex-wrap items-end gap-3"><label v-for="[k, name] in OKS" :key="k" class="wq-field">{{ t(name) }}<select v-model="look[k]" class="wq-select"><option :value="null" /><option :value="true">{{ t('yes') }}</option><option :value="false">{{ t('no') }}</option></select></label>
        <input v-model="look.note" class="wq-input min-w-52 grow" :placeholder="t('What is not in order')"><Button :label="t('Looked at')" :disabled="OKS.some(([k]) => look[k] === null)" @click="call('/check', look, t('Saved.'))" /></div>
    </section>
    <h2 class="wq-h2 mt-6">{{ t('Signatures') }}</h2>
    <Trail :items="s.signatures" kind="signatures" />
    <h2 class="wq-h2 mt-6">{{ t('History') }}</h2>
    <Trail :items="s.history" />
  </template>
</template>
