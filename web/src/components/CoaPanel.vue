<script setup>
// Certificates of analysis for one incoming inspection (ADR-0042 §6, 42f): the supplier's file, its values read by
// the AI or typed, checked by a person against the certificate, and only then compared with the plan's limits.
import { ref, onMounted } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { api, apiForm } from '../api'
import { t } from '../i18n'

const props = defineProps({ inspection: { type: Object, required: true } })
const v = ref(null)
const error = ref('')
const busy = ref(false)
const edit = ref({})                  // coa id -> rows being corrected
const reason = ref('')
const ST = { new: 'gray', read: 'orange', checked: 'green', void: 'gray' }
const STL = { new: 'No values yet', read: 'Read, not checked', checked: 'Checked', void: 'Voided' }
const chars = () => props.inspection.plan.characteristics.map((c) => c.name)

async function load() { try { v.value = await api(`/api/iqc/inspections/${props.inspection.id}/coas`); edit.value = {} } catch (e) { error.value = e.message } }
onMounted(load)
async function act(fn) { error.value = ''; busy.value = true; try { v.value = await fn(); edit.value = {} } catch (e) { error.value = e.message } finally { busy.value = false } }
function upload(ev) {
  const f = ev.target.files?.[0]; if (!f) return
  const form = new FormData(); form.append('file', f)
  act(() => apiForm(`/api/iqc/inspections/${props.inspection.id}/coas`, form))
}
const read = (c) => act(() => api(`/api/iqc/coas/${c.id}/read`, { method: 'POST' }))
const start = (c) => { edit.value = { ...edit.value, [c.id]: c.values.length ? c.values.map((x) => ({ ...x })) : [{ printed_name: '', characteristic: '', value: '', passed: null, unit: '' }] } }
const check = (c) => act(() => api(`/api/iqc/coas/${c.id}/check`, { method: 'POST', body: edit.value[c.id] ? { values: edit.value[c.id] } : {} }))
const save = (c) => act(() => api(`/api/iqc/coas/${c.id}/values`, { method: 'POST', body: { values: edit.value[c.id] } }))
const voidIt = (c) => act(() => api(`/api/iqc/coas/${c.id}/void`, { method: 'POST', body: { reason: reason.value } }))
const why = ref('')
const switchSkip = (every) => act(async () => { await api('/api/iqc/skip-lot/switch', { method: 'POST', body: { supplier: props.inspection.supplier, item_code: props.inspection.item_code, every, reason: why.value } }); return api(`/api/iqc/inspections/${props.inspection.id}/coas`) })
const ok = (x) => (x === true ? t('within') : x === false ? t('outside') : '—')
</script>

<template>
  <section data-help="iqc-coa" class="wq-panel mb-5 p-5 text-sm">
    <h2 class="wq-h2">{{ t('Certificates of analysis') }}</h2>
    <p class="wq-muted mb-2 max-w-3xl">{{ t('The supplier’s certificate for this lot. The AI can read its values; a person checks them against the certificate, and only a checked certificate is compared with the plan’s limits and counted for the supplier.') }}</p>
    <p v-if="error" class="wq-error mb-2">{{ error }}</p>
    <p v-if="v?.skipped.length" class="mb-2">{{ t('Skip-lot: not tested on this lot') }}: {{ v.skipped.join(', ') }}</p>
    <div v-if="v?.skip" data-help="iqc-skip" class="mb-3 flex flex-wrap items-end gap-2">
      <span>{{ v.skip.every > 1 ? t('Skip-lot: general characteristics tested on one lot in {n}', { n: v.skip.every }) : t('Skip-lot: every characteristic on every lot') }}</span>
      <template v-if="v.skip.suggestion">
        <span class="font-medium">· {{ v.skip.suggestion.reason }}</span>
        <template v-if="v.can_edit"><input v-model="why" class="wq-input w-56" :placeholder="t('Reason')"><Button size="sm" :label="t('Confirm the switch')" :disabled="!why.trim()" @click="switchSkip(v.skip.suggestion.to)" /></template>
      </template>
    </div>
    <template v-if="v">
      <div v-for="c in v.coas" :key="c.id" class="mb-3 rounded border border-outline-gray-1 p-3">
        <div class="mb-2 flex flex-wrap items-center gap-2">
          <a :href="`/api/iqc/coas/${c.id}/file`" target="_blank" class="wq-link font-medium">{{ c.file_name }}</a>
          <Badge :theme="ST[c.status]" :label="t(STL[c.status])" />
          <span v-if="c.checked_by" class="wq-muted">{{ c.checked_by }}</span>
          <template v-if="v.can_edit && ['new', 'read'].includes(c.status) && !edit[c.id]">
            <Button v-if="v.can_ai" size="sm" icon-left="lucide-sparkles" :label="t('Read with AI')" :loading="busy" @click="read(c)" />
            <Button size="sm" :label="c.values.length ? t('Correct the values') : t('Enter the values')" @click="start(c)" />
            <Button v-if="c.status === 'read'" size="sm" variant="solid" :label="t('Checked against the certificate')" :loading="busy" @click="check(c)" />
          </template>
        </div>
        <table v-if="edit[c.id]" class="wq-table">
          <thead><tr><th>{{ t('On the certificate') }}</th><th>{{ t('Characteristic') }}</th><th>{{ t('Value') }}</th><th>{{ t('Pass') }}</th><th>{{ t('Unit') }}</th><th /></tr></thead>
          <tbody><tr v-for="(r, i) in edit[c.id]" :key="i">
            <td><input v-model="r.printed_name" class="wq-input w-40"></td>
            <td><select v-model="r.characteristic" class="wq-select"><option :value="null" /><option v-for="n in chars()" :key="n" :value="n">{{ n }}</option></select></td>
            <td><input v-model="r.value" class="wq-input w-24" inputmode="decimal"></td>
            <td><select v-model="r.passed" class="wq-select"><option :value="null" /><option :value="true">{{ t('pass') }}</option><option :value="false">{{ t('fail') }}</option></select></td>
            <td><input v-model="r.unit" class="wq-input w-20"></td>
            <td><Button size="sm" variant="ghost" :label="t('Remove')" @click="edit[c.id].splice(i, 1)" /></td>
          </tr></tbody>
        </table>
        <div v-if="edit[c.id]" class="mt-2 flex gap-2">
          <Button size="sm" :label="t('Add a row')" @click="edit[c.id].push({ printed_name: '', characteristic: null, value: '', passed: null, unit: '' })" />
          <Button size="sm" :label="t('Save')" @click="save(c)" />
          <Button size="sm" variant="solid" :label="t('Checked against the certificate')" @click="check(c)" />
        </div>
        <table v-else-if="c.values.length" class="wq-table">
          <thead><tr><th>{{ t('On the certificate') }}</th><th>{{ t('Characteristic') }}</th><th>{{ t('Value') }}</th><th>{{ t('Limits') }}</th><th>{{ t('Result') }}</th></tr></thead>
          <tbody><tr v-for="(r, i) in c.comparison || c.values" :key="i">
            <td>{{ r.printed_name }}<span v-if="r.source === 'ai'" class="wq-muted"> · AI</span></td><td>{{ r.characteristic || '—' }}</td>
            <td>{{ r.value ?? (r.passed === true ? t('pass') : r.passed === false ? t('fail') : '') }} {{ r.unit }}</td>
            <td>{{ c.comparison ? [r.lsl != null ? `≥ ${r.lsl}` : '', r.usl != null ? `≤ ${r.usl}` : ''].filter(Boolean).join(' ') : '' }}</td>
            <td :class="r.conforms === false ? 'font-medium text-ink-red-6' : ''">{{ c.comparison ? ok(r.conforms) : t('not compared until checked') }}</td>
          </tr></tbody>
        </table>
        <div v-if="v.can_edit && c.status !== 'void'" class="mt-2 flex items-end gap-2">
          <input v-model="reason" class="wq-input w-64" :placeholder="t('Why void it')">
          <Button size="sm" theme="red" :label="t('Void')" :disabled="!reason.trim()" @click="voidIt(c)" />
        </div>
      </div>
      <label v-if="v.can_edit" class="wq-link cursor-pointer">{{ t('Add a certificate (PDF, photo, spreadsheet)') }}<input type="file" class="sr-only" accept=".pdf,image/*,.xlsx,.csv,.txt" @change="upload"></label>
    </template>
  </section>
</template>
