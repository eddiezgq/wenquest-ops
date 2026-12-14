<script setup>
// One estimate (ADR-0037): operations, materials and outside work with their basis; the price for each quantity is
// worked out by code from the shop's rates. Confirmed, it is frozen and can become ERPNext drafts.
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api, apiForm } from '../api'
import { t } from '../i18n'

const route = useRoute()
const v = ref(null)
const error = ref('')
const busy = ref(false)
const edit = ref(null)
const note = ref('')
const qty = ref(null)
const COLS = { operations: [['name', 'Shop operation'], ['work_center', 'Work centre'], ['setup_min', 'Setup minutes'], ['run_min', 'Minutes per piece']],
  materials: [['name', 'Material'], ['item_code', 'Item code'], ['qty_per_piece', 'Per piece'], ['unit', 'Unit'], ['unit_cost', 'Unit cost']],
  outside: [['name', 'Outside work'], ['vendor', 'Vendor'], ['cost_per_piece', 'Cost per piece']] }
const TITLES = { operations: 'Operations', materials: 'Materials', outside: 'Outside work' }

function take(d) { v.value = d; edit.value = d.status === 'draft' ? JSON.parse(JSON.stringify({ operations: d.operations, materials: d.materials, outside: d.outside })) : null; qty.value = qty.value ?? d.quantities[0] }
async function load() { try { take(await api(`/api/quotes/${route.params.id}`)) } catch (e) { error.value = e.message } }
watch(() => route.params.id, load, { immediate: true })
async function call(path, opts) { error.value = ''; busy.value = true; try { take(await api(path, opts)) } catch (e) { error.value = e.message } finally { busy.value = false } }
const save = () => call(`/api/quotes/${v.value.id}`, { method: 'PATCH', body: edit.value })
const ai = () => call(`/api/quotes/${v.value.id}/ai`, { method: 'POST' })
const confirm = async () => { await save(); if (!error.value) await call(`/api/quotes/${v.value.id}/confirm`, { method: 'POST' }) }
const mark = (status) => call(`/api/quotes/${v.value.id}/mark`, { method: 'POST', body: { status, note: note.value } })
const quotation = () => call(`/api/quotes/${v.value.id}/quotation`, { method: 'POST', body: { qty: qty.value } })
const workOrder = () => call(`/api/quotes/${v.value.id}/work-order`, { method: 'POST', body: { qty: qty.value } })
function drawing(ev) { const file = ev.target.files?.[0]; if (!file) return; const fd = new FormData(); fd.append('file', file); error.value = ''; apiForm(`/api/quotes/${v.value.id}/drawing`, fd).then(take, (e) => { error.value = e.message }) }
const add = (k) => edit.value[k].push({ basis: '' })
const money = (x) => (x == null ? t('unknown') : x.toFixed(2))
</script>

<template>
  <PageTop :crumbs="[{ label: t('Estimates and quotes'), to: '/quotes' }]">
    <template #title>{{ v ? `${v.name} · ${v.part}` : '' }}</template>
    <Badge v-if="v" :label="t(v.status)" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <section class="wq-panel mb-5 flex flex-wrap items-center gap-3 p-5 text-sm">
      <span>{{ t('Customer') }}: {{ v.customer || '—' }}</span><span>{{ t('Item code') }}: <span class="font-mono">{{ v.item_code || '—' }}</span></span>
      <span>{{ t('Quantities') }}: {{ v.quantities.join(' / ') }}</span>
      <span v-if="v.drawing_name">{{ t('Drawing') }}: {{ v.drawing_name }}</span>
      <label v-if="v.status === 'draft'" class="wq-link cursor-pointer">{{ t('Attach the drawing (PDF)') }}<input type="file" accept=".pdf,image/*" class="sr-only" @change="drawing"></label>
      <Button v-if="v.status === 'draft' && v.can_ai" icon-left="lucide-sparkles" :label="t('Draft the lines with AI')" :loading="busy" @click="ai" />
    </section>
    <section v-for="(cols, k) in COLS" :key="k" :data-help="`quote-${k}`" class="wq-panel mb-5 p-5 text-sm">
      <h2 class="mb-2 font-semibold">{{ t(TITLES[k]) }}</h2>
      <div class="overflow-x-auto"><table class="wq-table">
        <thead><tr><th v-for="[f, l] in cols" :key="f">{{ t(l) }}</th><th>{{ t('Basis') }}</th><th v-if="edit" /></tr></thead>
        <tbody><tr v-for="(x, i) in (edit ? edit[k] : v[k])" :key="i" :class="x.source === 'ai' && !x.basis_ok ? 'bg-surface-amber-1' : ''">
          <td v-for="[f] in cols" :key="f"><input v-if="edit" v-model="x[f]" class="wq-input w-32"><span v-else>{{ x[f] }}</span></td>
          <td><input v-if="edit" v-model="x.basis" class="wq-input w-56"><span v-else>{{ x.basis }}</span>
            <span v-if="x.source === 'ai'" class="ms-1 text-xs" :class="x.basis_ok ? 'wq-muted' : 'text-ink-red-6'">{{ x.basis_ok ? 'AI' : t('AI estimate, no basis: change it') }}</span></td>
          <td v-if="edit"><Button size="sm" variant="ghost" :label="t('Remove')" @click="edit[k].splice(i, 1)" /></td>
        </tr></tbody></table></div>
      <Button v-if="edit" class="mt-2" size="sm" :label="t('Add a row')" @click="add(k)" />
    </section>
    <section data-help="quote-prices" class="wq-panel mb-5 p-5 text-sm">
      <h2 class="mb-2 font-semibold">{{ t('Price') }}</h2>
      <table class="wq-table"><thead><tr><th>{{ t('Quantity') }}</th><th>{{ t('Cost') }}</th><th>{{ t('Price') }}</th><th>{{ t('Each') }}</th><th>{{ t('Missing') }}</th></tr></thead>
        <tbody><tr v-for="p in v.prices" :key="p.qty"><td>{{ p.qty }}</td><td>{{ money(p.cost) }}</td><td class="font-medium">{{ money(p.price) }}</td><td>{{ money(p.unit_price) }}</td><td class="text-ink-red-6">{{ p.unknown.join(', ') }}</td></tr></tbody></table>
      <p v-if="v.status === 'draft' && v.problems.length" class="wq-error mt-2">{{ v.problems.join('; ') }}</p>
      <div v-if="v.status === 'draft'" class="mt-3 flex gap-2"><Button :label="t('Save')" @click="save" /><Button variant="solid" :label="t('Confirm the estimate')" @click="confirm" /></div>
      <div v-else class="mt-3 flex flex-wrap items-end gap-2">
        <label class="wq-field">{{ t('Quantity') }}<select v-model.number="qty" class="wq-select"><option v-for="q in v.quantities" :key="q" :value="q">{{ q }}</option></select></label>
        <Button v-if="v.has_erp && !v.quotation_draft && ['confirmed', 'won'].includes(v.status)" :label="t('Draft the ERPNext quotation')" @click="quotation" />
        <Button v-if="v.status === 'confirmed'" theme="green" :label="t('Won')" @click="mark('won')" />
        <Button v-if="v.has_erp && v.can_work_order && v.status === 'won' && !v.work_order_draft" :label="t('Draft the ERPNext work order')" @click="workOrder" />
        <template v-if="v.status === 'confirmed'"><input v-model="note" class="wq-input w-48" :placeholder="t('Why')"><Button :label="t('Lost')" :disabled="!note.trim()" @click="mark('lost')" /></template>
        <RouterLink v-if="v.quotation_draft || v.work_order_draft" to="/drafts" class="wq-link">{{ t('Drafts') }}</RouterLink>
      </div>
    </section>
    <section v-if="v.history.length" class="wq-panel mb-5 p-5 text-sm">
      <h2 class="mb-2 font-semibold">{{ t('Shop history (work reports)') }}</h2>
      <ul><li v-for="h in v.history" :key="h.ref">{{ h.item_code }} {{ h.item_name }} · {{ h.operation }}: {{ h.min_per_piece }} {{ t('min per piece') }} ({{ h.lots }} {{ t('lots') }})</li></ul>
    </section>
  </template>
</template>
