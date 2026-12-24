<script setup>
// What the company asks of corrective actions and of suppliers (ADR-0068).
import { ref } from 'vue'
import { Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const v = ref(null)
const error = ref('')
const done = ref('')
api('/api/quality-capa-settings').then((x) => { v.value = x }).catch((e) => { error.value = e.message })
async function save() {
  error.value = ''; done.value = ''
  try {
    v.value = await api('/api/quality-capa-settings', { method: 'PUT', body: { approve_plan: v.value.approve_plan, contain_days: v.value.contain_days ? Number(v.value.contain_days) : null } })
    done.value = t('Saved.')
  } catch (e) { error.value = e.message }
}
</script>

<template>
  <section class="wq-panel mt-6 p-5" data-help="capa-settings">
    <h2 class="wq-h2 mt-0">{{ t('Plans of corrective actions, and suppliers') }}</h2>
    <p v-if="error" class="wq-error mb-3">{{ error }}</p><p v-if="done" class="mb-3 text-base text-ink-green-7">{{ done }}</p>
    <fieldset v-if="v" :disabled="!v.can_configure">
      <label class="flex items-start gap-2 text-base"><input v-model="v.approve_plan" type="checkbox" class="form-checkbox mt-0.5">{{ t('The plan is approved before it is carried out, and the effectiveness check before its result, each signed by someone in Quality other than the owner') }}</label>
      <label class="wq-field mt-3">{{ t('Working days a supplier has to answer with containment (empty: not asked)') }}<input v-model="v.contain_days" type="number" min="1" max="60" class="wq-input w-24"></label>
      <div v-if="v.can_configure" class="mt-4"><Button variant="solid" :label="t('Save')" @click="save" /></div>
    </fieldset>
  </section>
</template>
