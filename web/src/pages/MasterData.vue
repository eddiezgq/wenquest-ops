<script setup>
// Items, suppliers and customers (ADR-0039 §2, issue #145). With ERPNext installed they come from ERPNext and are
// only listed here; when 问渠质量 is installed on its own they are kept here: add one, or paste many at once.
import { computed, ref, watch } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api, objectPath } from '../api'
import { t } from '../i18n'

const KINDS = [
  { key: 'item', type: 'Item', label: 'Items', extra: ['uom', 'group'] },
  { key: 'supplier', type: 'Supplier', label: 'Suppliers', extra: ['group'] },
  { key: 'customer', type: 'Customer', label: 'Customers', extra: ['group'] },
]
const kind = ref('item')
const k = computed(() => KINDS.find((x) => x.key === kind.value))
const v = ref(null)
const error = ref('')
const done = ref('')
const f = ref({ code: '', name: '', uom: '', group: '' })
const paste = ref('')
const extraLabel = { uom: 'Unit', group: 'Group' }

async function load() {
  error.value = ''
  try { v.value = await api(`/api/masterdata/${kind.value}`) } catch (e) { error.value = e.message }
}
watch(kind, () => { done.value = ''; load() }, { immediate: true })

async function send(rows) {
  error.value = ''; done.value = ''
  try {
    const r = await api(`/api/masterdata/${kind.value}`, { method: 'POST', body: { rows } })
    done.value = t('{created} added, {updated} changed, {unchanged} already the same.', r)
    await load()
    return true
  } catch (e) { error.value = e.message; return false }
}
async function addOne() {
  const row = { code: f.value.code, name: f.value.name }
  for (const x of k.value.extra) if (f.value[x]) row[x] = f.value[x]
  if (await send([row])) f.value = { code: '', name: '', uom: '', group: '' }
}
// one record a line: code, name, then the extra columns, separated by commas or tabs (pasted from a spreadsheet)
const pasted = computed(() => paste.value.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).map((l) => {
  const c = l.split(/\t|,/).map((x) => x.trim())
  const row = { code: c[0], name: c[1] || '' }
  k.value.extra.forEach((x, i) => { if (c[i + 2]) row[x] = c[i + 2] })
  return row
}))
async function addPasted() { if (await send(pasted.value)) paste.value = '' }
</script>

<template>
  <PageTop :crumbs="[{ label: t('Objects'), to: '/objects' }]"><template #title>{{ t('Master data') }}</template></PageTop>
  <div class="mb-4 flex gap-2">
    <Button v-for="x in KINDS" :key="x.key" :variant="kind === x.key ? 'solid' : 'subtle'" :label="t(x.label)" @click="kind = x.key" />
  </div>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>
  <p v-if="v && !v.editable" class="mb-4 max-w-3xl text-base text-ink-gray-7">{{ t('ERPNext keeps these records: change them in ERPNext. They show here after the next sync.') }}</p>
  <template v-if="v?.editable">
    <p class="mb-4 max-w-3xl text-base text-ink-gray-7">{{ t('Quality is installed without ERPNext, so items, suppliers and customers are kept here. If you add ERPNext later they move over.') }}</p>
    <form data-help="masterdata-form" class="wq-panel mb-4 flex flex-wrap items-end gap-3 p-5" @submit.prevent="addOne">
      <label class="wq-field">{{ t('Code') }}<input v-model="f.code" class="wq-input font-mono" maxlength="140" required></label>
      <label class="wq-field">{{ t('Name') }}<input v-model="f.name" class="wq-input" maxlength="140"></label>
      <label v-for="x in k.extra" :key="x" class="wq-field">{{ t(extraLabel[x]) }}<input v-model="f[x]" class="wq-input w-32" maxlength="60"></label>
      <Button type="submit" variant="solid" :label="t('Add')" :disabled="!f.code.trim()" />
    </form>
    <details class="wq-panel mb-5 p-5">
      <summary class="cursor-pointer text-base">{{ t('Paste many from a spreadsheet') }}</summary>
      <p class="my-2 text-sm text-ink-gray-6">{{ t('One a line: code, name') }}<span v-for="x in k.extra" :key="x">, {{ t(extraLabel[x]).toLowerCase() }}</span></p>
      <textarea v-model="paste" class="wq-input h-32 w-full font-mono" />
      <Button class="mt-2" :label="t('Add {n} records', { n: pasted.length })" :disabled="!pasted.length" @click="addPasted" />
    </details>
  </template>
  <section v-if="v" class="wq-panel p-5">
    <p v-if="!v.rows.length" class="wq-muted">{{ t('None yet.') }}</p>
    <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th>
      <th v-for="x in k.extra" :key="x">{{ t(extraLabel[x]) }}</th><th /></tr></thead>
      <tbody><tr v-for="r in v.rows" :key="r.code">
        <td><RouterLink :to="objectPath(k.type, r.code)" class="wq-link font-mono">{{ r.code }}</RouterLink></td><td>{{ r.name }}</td>
        <td v-for="x in k.extra" :key="x">{{ r[x] || '' }}</td>
        <td><Badge v-if="r.disabled" :label="t('disabled')" /></td></tr></tbody></table>
  </section>
</template>
