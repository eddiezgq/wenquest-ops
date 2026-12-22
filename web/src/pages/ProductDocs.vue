<script setup>
// Specifications seen by product (ADR-0053): all chapters of one product together, found by item number.
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const route = useRoute(), router = useRouter()
const v = ref(null), error = ref(''), q = ref(route.query.q || ''), open = ref(route.query.set || ''), shape = ref('')
const ST = { effective: 'green', approved: 'blue', in_review: 'amber', draft: 'gray' }
const WORD = { effective: 'in effect', approved: 'approved', in_review: 'waiting for approval', draft: 'draft' }
const one = computed(() => v.value?.sets.find((s) => s.key === open.value) || (v.value?.sets.length === 1 ? v.value.sets[0] : null))
async function load() {
  error.value = ''
  try { v.value = await api(`/api/doc-sets?q=${encodeURIComponent(q.value)}`); shape.value = v.value.shape } catch (e) { error.value = e.message }
}
onMounted(load)
let timer
watch(q, () => { clearTimeout(timer); timer = setTimeout(() => { open.value = ''; router.replace({ query: q.value ? { q: q.value } : {} }); load() }, 250) })
function show(key) { open.value = key; router.replace({ query: { ...(q.value ? { q: q.value } : {}), ...(key ? { set: key } : {}) } }) }
async function saveShape() {
  error.value = ''
  try { await api('/api/doc-sets/shape', { method: 'POST', body: { shape: shape.value } }); await load() } catch (e) { error.value = e.message }
}
const some = (a) => (a.length > 8 ? `${a.slice(0, 8).join(', ')} … (${a.length})` : a.join(', '))
</script>

<template>
  <PageTop :crumbs="[{ label: t('Documents'), to: '/documents' }]"><template #title>{{ t('By product') }}</template></PageTop>
  <p v-if="error" class="wq-error mb-4" role="alert">{{ error }}</p>
  <div data-help="product-search" class="mb-5 flex flex-wrap items-center gap-3">
    <input v-model="q" type="search" class="wq-input w-72 max-w-full" :placeholder="t('Item number, product or supplier')" :aria-label="t('Item number, product or supplier')">
    <span v-if="v" class="wq-muted">{{ t('{n} products', { n: v.sets.length }) }}</span>
  </div>

  <template v-if="v && !one">
    <p v-if="!v.sets.length" class="wq-muted">{{ q ? t('Nothing found.') : t('No specification with chapters in its number yet.') }}</p>
    <div v-else data-help="product-list" class="wq-panel overflow-x-auto"><table class="wq-table">
      <thead><tr><th>{{ t('Product') }}</th><th>{{ t('Supplier') }}</th><th>{{ t('Items') }}</th><th class="text-right">{{ t('Chapters') }}</th><th></th></tr></thead>
      <tbody><tr v-for="s in v.sets" :key="s.key"><td><a href="#" class="wq-link font-medium" @click.prevent="show(s.key)">{{ s.family || s.key }}</a><div class="text-sm text-ink-gray-5">{{ s.key }}</div></td>
        <td>{{ s.supplier || '–' }}</td><td>{{ some(s.items) || '–' }}</td>
        <td class="whitespace-nowrap text-right">{{ t('{n} of {all} in effect', { n: s.in_effect, all: s.chapters.length }) }}</td>
        <td><Badge v-if="s.differ" theme="amber" :label="t('items differ')" /> <Badge v-if="s.outdated" theme="amber" :label="t('copy outdated')" /></td></tr></tbody></table></div>
  </template>

  <section v-if="one" data-help="product-one" class="wq-panel p-5">
    <div class="mb-4 flex flex-wrap items-start gap-3"><div class="grow"><h2 class="text-xl font-semibold text-ink-gray-9">{{ one.family || one.key }}</h2><p class="wq-muted">{{ [one.key, one.supplier, one.customer].filter(Boolean).join(', ') }}</p></div>
      <Button v-if="open || v.sets.length > 1" :label="t('All products')" @click="q = ''; show('')" /></div>
    <p class="mb-4 max-w-4xl text-base text-ink-gray-7"><b class="font-medium">{{ t('Items') }}</b>: {{ one.items.join(', ') || t('not on the covers') }}</p>
    <div class="overflow-x-auto"><table class="wq-table"><thead><tr><th>{{ t('Chapter') }}</th><th></th><th>{{ t('Version') }}</th><th>{{ t('In effect since') }}</th><th>{{ t('Status') }}</th></tr></thead>
      <tbody><tr v-for="c in one.chapters" :key="c.no"><td class="font-mono">{{ c.no }}</td>
        <td><RouterLink :to="`/documents/${c.id}`" class="wq-link">{{ c.cover_chapter || c.title || c.number }}</RouterLink>
          <p v-if="c.items_differ" class="text-sm text-ink-amber-7">{{ t('This cover names other items: {items}', { items: c.cover_items.join(', ') }) }}</p>
          <p v-for="x in c.copies" :key="x.id" class="text-sm"><RouterLink :to="`/documents/${x.id}`" class="wq-link">{{ x.for ? t('Copy for {who}', { who: x.for }) : t('Copy for a customer') }}</RouterLink> <span :class="x.outdated ? 'text-ink-amber-7' : 'text-ink-gray-5'">{{ x.outdated ? t('made from version {rev}: out of date', { rev: x.revision || '?' }) : x.revision }}</span></p></td>
        <td>{{ c.revision || '–' }}</td><td>{{ c.effective_date || '–' }}</td>
        <td><Badge :theme="ST[c.status]" :label="t(WORD[c.status])" /><div v-for="x in c.coming" :key="x.id" class="text-sm"><RouterLink :to="`/documents/${x.id}`" class="wq-link">{{ x.revision }}</RouterLink> {{ t(WORD[x.status]) }}</div></td></tr></tbody></table></div>
  </section>

  <form v-if="v?.can_configure && !one" class="mt-5 flex flex-wrap items-end gap-2" @submit.prevent="saveShape">
    <label class="wq-field">{{ t('How a chapter stands in the number (* the product, # the chapter)') }}<input v-model="shape" class="wq-input w-40 font-mono"></label>
    <Button v-if="shape !== v.shape" type="submit" :label="t('Save')" /></form>
</template>
