<script setup>
// The rest of a corrective action's plan (ADR-0068): source, days, team, the effect on requirements, the evidence each
// action will leave, the effectiveness check, and the approvals when the company asks for them.
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const props = defineProps({ record: { type: Object, required: true }, canEdit: Boolean, canApprove: Boolean, me: { type: String, default: '' } })
const emit = defineEmits(['changed'])
const router = useRouter()
const p = computed(() => props.record.planning)
const open = computed(() => !['closed', 'cancelled'].includes(props.record.status))
const f = ref({})
const check = ref({})
const acts = ref([])
const pw = ref({ plan: '', check: '' })
const error = ref('')
const KEYS = ['source', 'aware_on', 'due', 'effect', 'team']
watch(() => props.record, (c) => {
  f.value = Object.fromEntries(KEYS.map((k) => [k, k === 'team' ? c.team.map((x) => ({ ...x })) : c[k] ?? '']))
  check.value = Object.fromEntries(Object.keys(c.planning.check_fields).map((k) => [k, c.check_plan[k] || '']))
  acts.value = c.actions.filter((a) => !a.done).map((a) => ({ id: a.id, text: a.text, owner: a.owner || '', due: a.due || '', planned: a.planned }))
}, { immediate: true })
async function run(fn) {
  error.value = ''
  try { await fn(); emit('changed') } catch (e) { error.value = e.message }
}
const put = (body) => api(`/api/quality-capa-plan/${props.record.id}`, { method: 'PUT', body })
const save = () => run(async () => {
  await put(f.value)
  for (const a of acts.value) await put({ action_id: a.id, owner: a.owner, due: a.due, planned: a.planned })
})
const approve = (what) => run(async () => { await api(`/api/quality-capa-plan/${props.record.id}/approve/${what}`, { method: 'POST', body: { password: pw.value[what] } }); pw.value[what] = '' })
const ask = () => run(async () => { const s = await api('/api/scars', { method: 'POST', body: { capa_id: props.record.id, supplier: supplier.value } }); router.push(`/quality/supplier-request/${s.id}`) })
const supplier = ref('')
const DAYS = ['from', 'to']
const when = (what) => (what === 'plan' ? ['investigation', 'implementation'] : ['implementation', 'effectiveness']).includes(props.record.status)
</script>

<template>
  <section data-help="capa-plan" class="wq-panel mt-6 p-5">
    <h2 class="wq-h2 mt-0">{{ t('Plan') }} <Badge v-if="p.approve_plan" :theme="p.plan.holds ? 'green' : 'amber'" :label="p.plan.holds ? t('approved') : p.plan.by ? t('changed since it was approved') : t('not approved')" /></h2>
    <p v-if="error" class="wq-error mb-3">{{ error }}</p>
    <fieldset :disabled="!canEdit || !open">
      <div class="grid gap-3 md:grid-cols-3">
        <label class="wq-field">{{ t('Where it came from') }}<select v-model="f.source" class="wq-select"><option value="" /><option v-for="(name, k) in p.sources" :key="k" :value="k">{{ name }}</option></select></label>
        <label class="wq-field">{{ t('Company first knew on') }}<input v-model="f.aware_on" type="date" class="wq-input"></label>
        <label class="wq-field">{{ t('All of it due') }}<input v-model="f.due" type="date" class="wq-input"></label>
        <label class="wq-field md:col-span-3">{{ t('Effect on regulatory requirements, safety and performance') }}<textarea v-model="f.effect" rows="2" class="wq-input" /></label>
      </div>
      <h3 class="mb-1 mt-4 text-base font-medium">{{ t('Team') }}</h3>
      <div v-for="(x, i) in f.team" :key="i" class="mb-2 flex flex-wrap gap-2"><input v-model="x.name" class="wq-input w-52" :placeholder="t('Name')"><input v-model="x.title" class="wq-input w-52" :placeholder="t('Title')"><input v-model="x.function" class="wq-input w-52" :placeholder="t('Part in the team')"><Button v-if="canEdit && open" size="sm" variant="ghost" :label="t('Remove')" @click="f.team.splice(i, 1)" /></div>
      <Button v-if="canEdit && open" size="sm" icon-left="lucide-plus" :label="t('Add a person')" @click="f.team.push({ name: '', title: '', function: '' })" />
      <template v-if="acts.length && ['draft', 'investigation', 'implementation'].includes(record.status)">
        <h3 class="mb-1 mt-4 text-base font-medium">{{ t('Actions still to do') }}</h3>
        <div v-for="a in acts" :key="a.id" class="mb-3"><p class="text-sm">{{ a.text }}</p><div class="flex flex-wrap gap-2"><input v-model="a.owner" class="wq-input w-56" :placeholder="t('Owner email')"><input v-model="a.due" type="date" class="wq-input w-40"><input v-model="a.planned" class="wq-input min-w-60 grow" :placeholder="t('The evidence there will be')"></div></div>
      </template>
      <Button v-if="canEdit && open" class="mt-3" :label="t('Save the plan')" @click="save" />
    </fieldset>
    <div v-if="p.approve_plan && !p.plan.holds && when('plan')" class="mt-4 text-sm">
      <p v-if="p.plan.missing.length" class="text-ink-gray-7">{{ t('Before it can be approved: {list}.', { list: p.plan.missing.join('; ') }) }}</p>
      <div v-else-if="canApprove && record.owner !== me" class="flex gap-2"><input v-model="pw.plan" type="password" class="wq-input w-44" :placeholder="t('Your password')" autocomplete="current-password"><Button data-help="capa-approve-plan" variant="solid" :label="t('Approve the plan (sign)')" :disabled="!pw.plan" @click="approve('plan')" /></div>
      <p v-else class="text-ink-gray-7">{{ t('Someone in Quality other than the owner approves the plan.') }}</p></div>
    <p v-if="p.plan.by && p.approve_plan" class="mt-2 text-sm text-ink-gray-5">{{ t('Last approved by {name}.', { name: p.plan.by }) }}</p>

    <template v-if="['implementation', 'effectiveness', 'closed'].includes(record.status)">
      <h2 class="wq-h2 mt-6" data-help="capa-check-plan">{{ t('How effectiveness will be checked') }} <Badge v-if="p.approve_plan" :theme="p.check.holds || record.status === 'closed' ? 'green' : 'amber'" :label="p.check.holds || record.status === 'closed' ? t('approved') : p.check.by ? t('changed since it was approved') : t('not approved')" /></h2>
      <fieldset :disabled="!canEdit || !open" class="grid gap-3 md:grid-cols-2">
        <label v-for="(name, k) in p.check_fields" :key="k" class="wq-field first-letter:uppercase">{{ name }}<input v-if="DAYS.includes(k)" v-model="check[k]" type="date" class="wq-input"><textarea v-else v-model="check[k]" rows="2" class="wq-input" /></label>
        <div class="md:col-span-2"><Button v-if="canEdit && open" :label="t('Save the check')" @click="run(() => put({ check_plan: check }))" /></div>
      </fieldset>
      <div v-if="p.approve_plan && !p.check.holds && when('check')" class="mt-4 text-sm">
        <p v-if="p.check.missing.length" class="text-ink-gray-7">{{ t('Before it can be approved: {list}.', { list: p.check.missing.join('; ') }) }}</p>
        <div v-else-if="canApprove && record.owner !== me" class="flex gap-2"><input v-model="pw.check" type="password" class="wq-input w-44" :placeholder="t('Your password')" autocomplete="current-password"><Button variant="solid" :label="t('Approve the check (sign)')" :disabled="!pw.check" @click="approve('check')" /></div>
        <p v-else class="text-ink-gray-7">{{ t('Someone in Quality other than the owner approves the check.') }}</p></div>
    </template>

    <h3 class="mb-1 mt-6 text-base font-medium">{{ t('Supplier requests') }}</h3>
    <p v-for="x in p.scars" :key="x.id" class="text-sm"><RouterLink :to="`/quality/supplier-request/${x.id}`" class="wq-link">{{ x.name }}</RouterLink> {{ x.supplier }} ({{ t(x.status) }})</p>
    <div v-if="canEdit && open" class="mt-2 flex flex-wrap gap-2"><input v-model="supplier" class="wq-input w-64" :placeholder="t('Supplier')"><Button data-help="capa-ask-supplier" :label="t('Ask a supplier for corrective action')" @click="ask" /></div>
  </section>
</template>
