<script setup>
// Control plans (ADR-0042 §4): per operation, what is checked, how, how often and what to do when it fails.
// Drafted from the flow chart, PFMEA and inspection spec; approved by someone else, then fixed.
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const router = useRouter()
const v = ref(null)
const error = ref('')
const status = ref('current')
const show = ref(false)
const f = ref({ title: '', item_code: '', phase: 'production', flow_chart: '', spec_id: '', cam_operations: false, owner: '' })
const ST = { draft: 'gray', approved: 'green', superseded: 'gray', withdrawn: 'gray' }
const PHASE = { prototype: 'Prototype', pre_launch: 'Pre-launch', production: 'Mass production' }

async function load() { try { v.value = await api(`/api/control-plans?status=${status.value}`) } catch (e) { error.value = e.message } }
watch(status, load, { immediate: true })
async function create() {
  error.value = ''
  try { const r = await api('/api/control-plans', { method: 'POST', body: f.value }); router.push(`/quality/control-plans/${r.id}`) } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :crumbs="[{ label: t('Quality'), to: '/quality' }]">
    <template #title>{{ t('Control plans') }}</template>
    <Button v-if="v?.can_edit" variant="solid" icon-left="lucide-plus" :label="t('New control plan')" @click="show = !show" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <form v-if="show" data-help="cp-new" class="wq-panel mb-5 grid gap-3 p-5 md:grid-cols-3" @submit.prevent="create">
    <label class="wq-field md:col-span-2">{{ t('Name') }}<input v-model="f.title" class="wq-input"></label>
    <label class="wq-field">{{ t('Phase') }}<select v-model="f.phase" class="wq-select"><option v-for="(l, k) in PHASE" :key="k" :value="k">{{ t(l) }}</option></select></label>
    <label class="wq-field">{{ t('Draft rows from the flow chart') }}<select v-model="f.flow_chart" class="wq-select"><option value="" /><option v-for="c in v?.options.flow_charts" :key="c.name" :value="c.name">{{ c.name }} {{ c.title }}</option></select></label>
    <label class="wq-field">{{ t('and from the inspection spec') }}<select v-model="f.spec_id" class="wq-select"><option value="" /><option v-for="s in v?.options.specs" :key="s.id" :value="s.id">{{ s.part_code }} v{{ s.version }}</option></select></label>
    <label class="wq-field">{{ t('Item code') }}<input v-model="f.item_code" class="wq-input" :placeholder="t('taken from the spec if empty')"></label>
    <label class="flex items-center gap-2 self-end text-base"><input v-model="f.cam_operations" type="checkbox">{{ t('and from 问渠 CAM: operations, machines, tools') }}</label>
    <label class="wq-field">{{ t('Owner') }}<select v-model="f.owner" class="wq-select"><option value="" /><option v-for="p in v?.people" :key="p">{{ p }}</option></select></label>
    <div class="self-end"><Button type="submit" variant="solid" :label="t('Start')" :disabled="!f.title.trim()" /></div>
  </form>
  <section v-if="v" data-help="control-plans" class="wq-panel p-5">
    <p class="mb-3 max-w-3xl text-base text-ink-gray-6">{{ t('A control plan says, operation by operation, which characteristics are checked, to what specification, how, how many pieces how often, and what to do when a check fails. Process checks follow it; an 8D that changes how often something is checked changes it.') }}</p>
    <div class="mb-3"><select v-model="status" class="wq-select w-40"><option value="current">{{ t('Current') }}</option><option value="draft">{{ t('Drafts') }}</option><option value="approved">{{ t('Approved') }}</option><option value="all">{{ t('All versions') }}</option></select></div>
    <p v-if="!v.plans.length" class="wq-muted">{{ t('None.') }}</p>
    <div v-else class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Number') }}</th><th>{{ t('Version') }}</th><th>{{ t('Name') }}</th><th>{{ t('Item') }}</th><th>{{ t('Phase') }}</th><th>{{ t('Status') }}</th><th>{{ t('Rows') }}</th><th>{{ t('Approved') }}</th></tr></thead>
      <tbody><tr v-for="r in v.plans" :key="r.id">
        <td><RouterLink :to="`/quality/control-plans/${r.id}`" class="wq-link font-medium">{{ r.name }}</RouterLink></td>
        <td>{{ r.version }}</td><td>{{ r.title }}</td><td class="font-mono">{{ r.item_code }}</td><td>{{ t(PHASE[r.phase]) }}</td><td><Badge :theme="ST[r.status]" :label="t(r.status)" /></td>
        <td>{{ r.rows }}</td><td>{{ r.approved_at ? `${r.approved_at.slice(0, 10)} · ${r.approved_by}` : '' }}</td></tr></tbody></table></div>
  </section>
</template>
