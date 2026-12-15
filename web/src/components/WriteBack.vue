<script setup>
// D7 write-back of an 8D (ADR-0042 §4): for each controlled document that keeps the problem from coming back, the new
// version (checked by code) or why it is not changed (signed by someone else). The 8D completes only when all six pass.
import { ref, watch } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const props = defineProps({ ncr: { type: Object, required: true } })
const v = ref(null)
const error = ref('')
const f = ref({})
const THEME = { ok: 'green', failed: 'red', missing: 'gray', to_confirm: 'amber' }
const STATE = { ok: 'Done', failed: 'Check failed', missing: 'Not written', to_confirm: 'Waits for a signature' }
const TYPE = { pfmea: 'PFMEA', control_plan: 'Control plan', iqc_plan: 'Incoming inspection plan', document: 'Controlled document', cam_program: 'CAM program' }
const HINT = { pfmea: 'e.g. PFMEA-00001', control_plan: 'e.g. CP-00001', iqc_plan: 'item code', document: 'document number', cam_program: 'item/program no.' }

const form = (x) => (f.value[x.kind] ||= { mode: x.reason ? 'reason' : 'link', ref_type: x.ref_type || x.ref_types[0], ref: '', version: '', reason: x.reason || '', password: '' })
async function act(fn) { error.value = ''; try { v.value = await fn() } catch (e) { error.value = e.message } }
const base = () => `/api/quality/ncrs/${props.ncr.id}/writeback`
watch(() => [props.ncr.id, props.ncr.eightd?.complete], () => act(() => api(base())), { immediate: true })
const save = (x) => {
  const d = form(x)
  const body = d.mode === 'reason' ? { reason: d.reason } : { ref_type: d.ref_type, ref: d.ref, version: d.version }
  return act(() => api(`${base()}/${x.kind}`, { method: 'POST', body }))
}
const confirm = (x) => act(() => api(`${base()}/${x.kind}/confirm`, { method: 'POST', body: { password: form(x).password } }))
const open = () => v.value && v.value.can_edit && !v.value.complete
</script>

<template>
  <div v-if="v" data-help="ncr-writeback" class="mt-5 border-t border-outline-gray-1 pt-4">
    <h3 class="text-base font-semibold text-ink-gray-9">{{ t('D7 write-back: what changed in the controlled documents') }}</h3>
    <p class="mb-3 text-sm text-ink-gray-6">{{ t('Each needs the issued new version, or the reason it is not changed signed by someone else. The new control plan must check something more or less often; the new PFMEA must re-rate occurrence or detection.') }}</p>
    <p v-if="error" class="wq-error mb-3">{{ error }}</p>
    <ul class="divide-y divide-outline-gray-1">
      <li v-for="x in v.items" :key="x.kind" class="py-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="w-44 font-medium text-ink-gray-9">{{ t(x.label) }}</span>
          <Badge :theme="THEME[x.status]" :label="t(STATE[x.status])" />
          <span v-if="x.ref_label" class="font-mono text-sm">{{ x.ref_label }}</span>
          <span v-if="x.reason" class="text-sm text-ink-gray-7">{{ t('Not changed:') }} {{ x.reason }}</span>
          <span v-if="x.confirmed_by" class="text-sm text-ink-gray-5">{{ t('signed by {who}', { who: x.confirmed_by }) }}</span>
          <span v-if="x.why && x.status !== 'missing'" class="text-sm" :class="x.status === 'failed' ? 'text-ink-red-7' : 'text-ink-gray-6'">{{ x.why }}</span>
        </div>
        <div v-if="open()" class="mt-2 flex flex-wrap items-center gap-2 ps-0 md:ps-44">
          <select v-model="form(x).mode" class="wq-select w-36"><option value="link">{{ t('New version') }}</option><option value="reason">{{ t('Not changed') }}</option></select>
          <template v-if="form(x).mode === 'link'">
            <select v-if="x.ref_types.length > 1" v-model="form(x).ref_type" class="wq-select w-48"><option v-for="rt in x.ref_types" :key="rt" :value="rt">{{ t(TYPE[rt]) }}</option></select>
            <input v-model="form(x).ref" class="wq-input w-40 font-mono" :placeholder="t(HINT[form(x).ref_type])">
            <input v-model="form(x).version" class="wq-input w-24" :placeholder="form(x).ref_type === 'document' ? t('revision') : form(x).ref_type === 'cam_program' ? t('hash (first 8+)') : t('version')">
          </template>
          <input v-else v-model="form(x).reason" class="wq-input w-80" :placeholder="t('why it is not changed')">
          <Button :label="t('Save')" @click="save(x)" />
          <template v-if="x.status === 'to_confirm' && x.email !== v.me">
            <input v-model="form(x).password" type="password" class="wq-input w-40" :placeholder="t('Your password')" autocomplete="current-password">
            <Button variant="solid" :label="t('Sign the reason')" @click="confirm(x)" />
          </template>
        </div>
      </li>
    </ul>
  </div>
</template>
