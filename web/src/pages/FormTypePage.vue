<script setup>
// A form type (ADR-0040 40a): its fields and its route as JSON, checked as you go, with a preview of the form.
// Someone who did not edit it enables it with their password; an enabled type is fixed and a change is a new version.
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import FormFields from '../components/FormFields.vue'
import { api } from '../api'
import { t } from '../i18n'

const route = useRoute()
const router = useRouter()
const v = ref(null)
const text = ref('')
const error = ref('')
const password = ref('')
const sample = ref({})

function take(d) { v.value = d; text.value = JSON.stringify(d.config, null, 2); sample.value = {} }
async function load() { error.value = ''; try { take(await api(`/api/forms/types/${route.params.id}`)) } catch (e) { error.value = e.message } }
watch(() => route.params.id, load, { immediate: true })
const parsed = computed(() => { try { return { cfg: JSON.parse(text.value) } } catch (e) { return { bad: e.message } } })
const preview = computed(() => (Array.isArray(parsed.value.cfg?.fields) ? parsed.value.cfg.fields.filter((f) => f && f.key) : []))
const changed = computed(() => v.value && parsed.value.cfg && JSON.stringify(parsed.value.cfg) !== JSON.stringify(v.value.config))

async function save() {
  error.value = ''
  try { take(await api(`/api/forms/types/${v.value.id}`, { method: 'PATCH', body: { config: parsed.value.cfg } })) } catch (e) { error.value = e.message }
}
async function enable() {
  error.value = ''
  try { take(await api(`/api/forms/types/${v.value.id}/enable`, { method: 'POST', body: { password: password.value } })); password.value = '' } catch (e) { error.value = e.message }
}
async function newVersion() {
  error.value = ''
  try { const r = await api('/api/forms/types', { method: 'POST', body: { config: v.value.config } }); router.push(`/forms/types/${r.id}`) } catch (e) { error.value = e.message }
}
function steps(list, depth = 0) {
  const out = []
  for (const s of list || []) {
    if (s?.parallel) { out.push({ depth, text: t('At the same time:') }); s.parallel.forEach((br, i) => { out.push({ depth: depth + 1, text: `${t('Branch')} ${i + 1}` }); out.push(...steps(br, depth + 2)) }) }
    else if (s) out.push({ depth, text: `${s.label || s.id} — ${(s.approvers || []).map((a) => Object.entries(a).map(([k, x]) => `${k}: ${x}`).join(' ')).join(' / ')}${s.mode === 'all' ? ` (${t('all must approve')})` : ''}${s.when ? ` · ${t('only when')} ${JSON.stringify(s.when)}` : ''}${s.sign ? ` · ${t('signed')}` : ''}` })
  }
  return out
}
</script>

<template>
  <PageTop :crumbs="[{ label: t('Forms and approvals'), to: '/forms' }]">
    <template #title>{{ v ? `${v.config.label} · v${v.version}` : '' }}</template>
    <Badge v-if="v" :theme="{ draft: 'gray', enabled: 'green', retired: 'gray' }[v.status]" :label="t(v.status)" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <div v-if="v" class="grid gap-5 lg:grid-cols-2">
    <section data-help="form-type-json" class="wq-panel p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Configuration') }}</h2>
      <p class="wq-muted mb-2 text-sm">{{ t('Fields: text, long_text, number, money, date, choice, person, department, item, supplier, customer, attachment, table. Approvers: person, role, dept_head, chain (levels of managers), field (a person field). A step may have mode any or all, a condition (when), sign and due_hours; parallel holds branches.') }}</p>
      <textarea v-model="text" class="wq-input font-mono text-xs" style="min-height: 32rem" rows="28" :readonly="v.status !== 'draft' || !v.can_configure" spellcheck="false" />
      <p v-if="parsed.bad" class="wq-error mt-2 text-sm">{{ t('Not JSON') }}: {{ parsed.bad }}</p>
      <ul v-if="v.problems.length && !changed" class="wq-error mt-2 text-sm"><li v-for="p in v.problems" :key="p">{{ p }}</li></ul>
      <div v-if="v.status === 'draft' && v.can_configure" class="mt-3 flex flex-wrap items-end gap-2">
        <Button variant="solid" :label="t('Save')" :disabled="!changed || !!parsed.bad" @click="save" />
        <p v-if="!changed && v.editors.includes(v.me)" class="wq-muted text-sm">{{ t('Someone who did not edit it enables it.') }}</p>
        <template v-else-if="!changed && !v.problems.length">
          <label class="wq-field">{{ t('Your password') }}<input v-model="password" type="password" class="wq-input w-48" autocomplete="current-password"></label>
          <Button theme="green" :label="t('Enable')" :disabled="!password" @click="enable" />
        </template>
      </div>
      <div v-else-if="v.status === 'enabled' && v.can_configure" class="mt-3"><Button :label="t('Start a new version')" @click="newVersion" /></div>
      <p v-if="v.fingerprint" class="wq-muted mt-2 font-mono text-xs">{{ t('Fingerprint') }} {{ v.fingerprint.slice(0, 16) }} · {{ v.enabled_by }}</p>
    </section>
    <section class="wq-panel p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Preview') }}</h2>
      <FormFields :fields="preview" :values="sample" />
      <h3 class="mb-1 mt-5 font-semibold">{{ t('Route') }}</h3>
      <ul class="text-sm"><li v-for="(s, i) in steps(parsed.cfg?.steps)" :key="i" :style="{ paddingInlineStart: `${s.depth}rem` }">{{ s.text }}</li></ul>
    </section>
  </div>
</template>
