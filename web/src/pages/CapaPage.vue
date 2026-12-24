<script setup>
// One corrective / preventive action in stages (ADR-0010): draft, investigation, implementation, effectiveness
// check, closed (signed by someone other than the owner) or cancelled.
import { computed, inject, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import Trail from '../ui/Trail.vue'
import OwnFields from '../components/OwnFields.vue'
import CauseLinks from '../components/CauseLinks.vue'
import CapaPlan from '../components/CapaPlan.vue'
import { api } from '../api'
import { ago } from '../format'
import { t } from '../i18n'

const ws = inject('workspace')
const route = useRoute()
const router = useRouter()
const c = ref(null)
const error = ref('')
const edit = ref({})
const add = ref({ text: '', owner: '', due: '', kind: 'corrective' })
const evidence = ref({})
const check = ref({ evidence: '', password: '' })
const cancel = ref('')
const me = computed(() => ws.value?.user.email)
const canEdit = computed(() => ws.value?.user.permissions.includes('quality:edit'))
// PLM (ADR-0026, 26d): a corrective action can start a design change of the product
const plm = computed(() => ws.value?.modules?.includes('plm') && canEdit.value)
const starting = ref(false)
async function designChange() {
  if (starting.value) return
  starting.value = true
  try {
    const r = await api('/api/changes', { method: 'POST', body: { title: c.value.title, kind: 'product', capa_id: c.value.id, reason: t('From corrective action {name}', { name: c.value.name }) } })
    router.push(`/quality/changes/${r.id}`)
  } catch (e) { error.value = e.message; starting.value = false }
}
const STAGES = ['draft', 'investigation', 'implementation', 'effectiveness', 'closed']
const FIELDS = { draft: ['title', 'description', 'owner', 'risk'], investigation: ['description', 'owner', 'risk', 'containment', 'root_cause'], implementation: ['owner'] }
const LABELS = { title: 'Title', description: 'Problem description', owner: 'Owner (email)', risk: 'Risk level', containment: 'Containment', root_cause: 'Root cause' }

function set(v) {
  c.value = v
  edit.value = Object.fromEntries((FIELDS[v.status] || []).map((k) => [k, v[k] || '']))
  check.value.password = ''
}
async function load() { try { set(await api(`/api/quality/capas/${route.params.id}`)) } catch (e) { error.value = e.message } }
async function step(s, body = {}) {
  error.value = ''
  try { set(await api(`/api/quality/capas/${c.value.id}/${s}`, { method: 'POST', body })) } catch (e) { error.value = e.message }
}
watch(() => route.params.id, load, { immediate: true })
const today = new Date().toISOString().slice(0, 10)
const NEXT = { draft: ['submit', 'Start investigation'], investigation: ['plan', 'Actions planned — start implementation'], implementation: ['effectiveness-check', 'All actions done — check effectiveness'] }
</script>

<template>
  <PageTop :title="c ? `${c.name} ${c.title}` : t('Corrective action')" :crumbs="[{ label: t('Quality'), to: '/quality?tab=capas' }]">
    <template v-if="c">
      <Badge :label="t(c.kind)" variant="outline" size="lg" class="capitalize" />
      <Badge v-if="c.risk" :theme="c.risk === 'high' ? 'red' : c.risk === 'medium' ? 'amber' : 'gray'" :label="t('{risk} risk', { risk: t(c.risk) })" size="lg" />
    </template>
    <Button v-if="plm && c && !['closed', 'cancelled'].includes(c.status)" icon-left="lucide-git-pull-request-arrow" :label="t('Start a design change')" :disabled="starting" @click="designChange" />
    <RouterLink v-if="c?.workflow" to="/quality?tab=workflows" class="hidden text-sm text-ink-gray-5 hover:underline sm:inline">{{ t('workflow v{v}', { v: c.workflow.version }) }}</RouterLink>
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="c">
    <ol data-help="capa-stages" class="stages mb-6 flex flex-wrap items-center gap-1">
      <template v-for="(s, i) in STAGES" :key="s">
        <li class="flex items-center gap-1.5 rounded-full px-3 py-1 text-sm capitalize"
            :class="c.status === s ? 'bg-surface-gray-7 font-medium text-ink-base' : STAGES.indexOf(s) < STAGES.indexOf(c.status) ? 'bg-surface-gray-2 text-ink-gray-8' : 'text-ink-gray-4'">
          <span v-if="STAGES.indexOf(s) < STAGES.indexOf(c.status)" class="lucide-check size-3.5" />{{ t(s) }}</li>
        <span v-if="i < STAGES.length - 1" class="lucide-chevron-right size-3.5 text-ink-gray-4" />
      </template>
      <li v-if="c.status === 'cancelled'" class="ms-2 rounded-full bg-surface-red-2 px-3 py-1 text-sm text-ink-red-7">{{ t('cancelled') }}</li>
    </ol>
    <div class="grid gap-6 lg:grid-cols-[3fr_2fr]">
      <section class="wq-panel p-5">
        <p v-if="c.ncrs.length" class="mb-3 text-sm text-ink-gray-6">{{ t('For') }} <template v-for="(x, i) in c.ncrs" :key="x.id"><span v-if="i">, </span><RouterLink :to="`/quality/ncr/${x.id}`" class="wq-link">{{ x.name }} {{ x.title }}</RouterLink></template></p>
        <dl class="wq-dl">
          <template v-for="k in ['description', 'owner', 'containment', 'root_cause']" :key="k"><template v-if="c[k]"><dt>{{ t(LABELS[k]) }}</dt><dd>{{ c[k] }}</dd></template></template>
          <template v-if="c.verification_result"><dt>{{ t('Effectiveness') }}</dt><dd>{{ t(c.verification_result) }} — {{ c.verification_method }} ({{ c.verified_by }})</dd></template>
          <template v-if="c.cancel_reason"><dt>{{ t('Cancelled because') }}</dt><dd>{{ c.cancel_reason }}</dd></template>
        </dl>
      </section>
      <form v-if="canEdit && FIELDS[c.status]" data-help="capa-next-step" class="form wq-panel grid h-fit gap-3 p-5" @submit.prevent="step('update', edit)">
        <label v-for="k in FIELDS[c.status]" :key="k" class="wq-field">{{ t(LABELS[k]) }}
          <select v-if="k === 'risk'" v-model="edit.risk" class="wq-select"><option value="">—</option><option value="low">{{ t('low') }}</option><option value="medium">{{ t('medium') }}</option><option value="high">{{ t('high') }}</option></select>
          <textarea v-else-if="['description', 'containment', 'root_cause'].includes(k)" v-model="edit[k]" class="wq-textarea" rows="2"></textarea>
          <input v-else v-model="edit[k]" class="wq-input"></label>
        <div class="flex flex-wrap gap-2"><Button type="submit" :label="t('Save')" /><Button variant="solid" :label="t(NEXT[c.status][1])" @click="step(NEXT[c.status][0])" /></div>
      </form>
      <section v-if="canEdit && c.status === 'effectiveness'" data-help="capa-effectiveness" class="wq-panel grid h-fit gap-2 p-5">
        <h3 class="text-base font-semibold text-ink-gray-9">{{ t('Effectiveness check') }}</h3>
        <p v-if="c.owner === me" class="wq-muted">{{ t('You own this action; someone else must close it as effective.') }}</p>
        <input v-model="check.evidence" class="wq-input" :placeholder="t('Evidence: data and period checked')">
        <input v-if="c.owner !== me" v-model="check.password" class="wq-input" type="password" :placeholder="t('Your password to sign')" autocomplete="current-password">
        <div class="flex flex-wrap gap-2">
          <Button v-if="c.owner !== me" variant="solid" icon-left="lucide-pen-line" :label="t('Effective — close (sign)')" @click="step('effectiveness', { result: 'effective', ...check })" />
          <Button :label="t('Not effective — back to implementation')" @click="step('effectiveness', { result: 'ineffective', evidence: check.evidence })" /></div>
      </section>
    </div>

    <h2 class="wq-h2 mt-8">{{ t('Actions') }}</h2>
    <div data-help="capa-actions" class="wq-panel overflow-x-auto">
      <table class="wq-table">
        <thead><tr><th>{{ t('Kind') }}</th><th>{{ t('Action') }}</th><th>{{ t('Owner') }}</th><th>{{ t('Due') }}</th><th>{{ t('Done') }}</th></tr></thead>
        <tbody><tr v-for="a in c.actions" :key="a.id">
          <td class="text-sm capitalize">{{ t(a.kind) }}</td><td>{{ a.text }}<div v-if="a.planned" class="text-sm text-ink-gray-5">{{ t('Evidence there will be: {text}', { text: a.planned }) }}</div></td><td class="text-sm text-ink-gray-6">{{ a.owner }}</td>
          <td class="whitespace-nowrap text-sm" :class="!a.done && a.due && a.due < today ? 'font-medium text-ink-red-7' : ''">{{ a.due }}
            <Badge v-if="!a.done && a.due && a.due < today" theme="red" :label="t('overdue')" class="ms-1" /></td>
          <td><template v-if="a.done"><span class="text-ink-green-7">✓</span> {{ a.done_by }} <div class="text-sm text-ink-gray-5">{{ a.evidence }}</div></template>
            <div v-else-if="(canEdit || a.owner === me) && ['investigation', 'implementation'].includes(c.status)" class="flex gap-2">
              <input v-model="evidence[a.id]" class="wq-input w-48" :placeholder="t('Evidence')"><Button :label="t('Done')" @click="step('action-done', { action_id: a.id, evidence: evidence[a.id] })" /></div></td></tr></tbody>
      </table>
    </div>
    <form v-if="canEdit && ['draft', 'investigation', 'implementation'].includes(c.status)" data-help="capa-add-action" class="mt-3 flex flex-wrap gap-2"
          @submit.prevent="step('action', add); add = { text: '', owner: '', due: '', kind: 'corrective' }">
      <select v-model="add.kind" class="wq-select"><option value="correction">{{ t('Correction') }}</option><option value="corrective">{{ t('Corrective') }}</option><option value="preventive">{{ t('Preventive') }}</option></select>
      <input v-model="add.text" class="wq-input max-w-80" :placeholder="t('New action')" required><input v-model="add.owner" class="wq-input max-w-56" :placeholder="t('Owner email')">
      <input v-model="add.due" class="wq-input w-40" type="date" :min="today"><Button type="submit" icon-left="lucide-plus" :label="t('Add')" /></form>

    <div v-if="canEdit && !['closed', 'cancelled'].includes(c.status)" class="mt-6 flex max-w-xl gap-2">
      <input v-model="cancel" class="wq-input flex-1" :placeholder="t('Reason to cancel')"><Button theme="red" :label="t('Cancel')" @click="step('cancel', { reason: cancel })" /></div>

    <CapaPlan :record="c" :can-edit="canEdit" :can-approve="ws?.user.permissions.includes('qms:configure')" :me="me" @changed="load" />
    <OwnFields :record="c" kind="capa" :can-edit="canEdit" @changed="set" />
    <CauseLinks kind="capa" :id="c.id" :status="c.status" />
    <h2 data-help="capa-signatures" class="wq-h2 mt-8">{{ t('Signatures') }}</h2>
    <Trail :items="c.signatures" kind="signatures" />
    <h2 class="wq-h2 mt-8">{{ t('History') }}</h2>
    <Trail :items="c.history" />
  </template>
</template>
