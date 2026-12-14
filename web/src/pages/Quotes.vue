<script setup>
// Estimates and quotes (ADR-0037): the shop's rates and markups, and the estimates. Prices are worked out by code
// from the shop's own rates; the AI only drafts operations and materials, each with its basis.
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const router = useRouter()
const v = ref(null)
const error = ref('')
const f = ref({ customer: '', item_code: '', part: '', quantities: '1, 10, 100' })
const r = ref({ work_center: '', rate: '' })
const ST = { draft: 'gray', confirmed: 'blue', won: 'green', lost: 'red', void: 'gray' }
const MK = { material_markup: 'Material markup %', outside_markup: 'Outside work markup %', price_markup: 'Price markup on cost %' }

async function load() { try { v.value = await api('/api/quotes') } catch (e) { error.value = e.message } }
onMounted(load)
async function act(fn) { error.value = ''; try { v.value = await fn() } catch (e) { error.value = e.message } }
const addRate = () => act(async () => { const x = await api('/api/quotes/rates', { method: 'POST', body: r.value }); r.value = { work_center: '', rate: '' }; return x })
const setMk = (k, val) => act(() => api('/api/quotes/settings', { method: 'POST', body: { [k]: val } }))
async function create() {
  error.value = ''
  try {
    const q = f.value.quantities.split(/[\s,]+/).filter(Boolean).map(Number)
    const x = await api('/api/quotes', { method: 'POST', body: { ...f.value, quantities: q } }); router.push(`/quotes/${x.id}`)
  } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :title="t('Estimates and quotes')" />
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <form data-help="quote-new" class="wq-panel mb-5 grid gap-3 p-5 md:grid-cols-5" @submit.prevent="create">
      <label class="wq-field md:col-span-2">{{ t('Part') }}<input v-model="f.part" class="wq-input"></label>
      <label class="wq-field">{{ t('Item code') }}<input v-model="f.item_code" class="wq-input"></label>
      <label class="wq-field">{{ t('Customer') }}<input v-model="f.customer" class="wq-input"></label>
      <label class="wq-field">{{ t('Quantities') }}<input v-model="f.quantities" class="wq-input"></label>
      <div><Button type="submit" variant="solid" :label="t('New estimate')" :disabled="!f.part.trim()" /></div>
    </form>
    <section class="wq-panel mb-5 p-5">
      <p v-if="!v.estimates.length" class="wq-muted">{{ t('None.') }}</p>
      <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Number') }}</th><th>{{ t('Part') }}</th><th>{{ t('Customer') }}</th><th>{{ t('Quantities') }}</th><th>{{ t('Status') }}</th></tr></thead>
        <tbody><tr v-for="x in v.estimates" :key="x.id"><td><RouterLink :to="`/quotes/${x.id}`" class="wq-link font-medium">{{ x.name }}</RouterLink></td><td>{{ x.part }} <span class="wq-muted font-mono">{{ x.item_code }}</span></td><td>{{ x.customer }}</td><td>{{ x.quantities.join(' / ') }}</td><td><Badge :theme="ST[x.status]" :label="t(x.status)" /></td></tr></tbody></table>
    </section>
    <section data-help="quote-rates" class="wq-panel p-5 text-sm">
      <h2 class="mb-1 text-lg font-semibold">{{ t('Shop rates') }}</h2>
      <p class="wq-muted mb-3 max-w-3xl">{{ t('Your own hourly rate per work centre and your markups. There are no defaults: a missing rate leaves the price unknown. Every change is kept.') }}</p>
      <div class="mb-3 flex flex-wrap gap-2"><span v-for="(rate, wc) in v.rates" :key="wc" class="rounded border border-outline-gray-2 px-2 py-1">{{ wc }}: {{ rate }}/h</span></div>
      <div class="mb-4 flex flex-wrap items-end gap-2">
        <label class="wq-field">{{ t('Work centre') }}<input v-model="r.work_center" class="wq-input w-40"></label>
        <label class="wq-field">{{ t('Rate per hour') }}<input v-model="r.rate" class="wq-input w-28" inputmode="decimal"></label>
        <Button :label="t('Save')" :disabled="!r.work_center.trim()" @click="addRate" />
      </div>
      <div class="flex flex-wrap gap-4">
        <label v-for="(l, k) in MK" :key="k" class="wq-field">{{ t(l) }}<input :value="v.settings[k] ?? ''" class="wq-input w-28" inputmode="decimal" @change="setMk(k, $event.target.value)"></label>
      </div>
    </section>
  </template>
</template>
