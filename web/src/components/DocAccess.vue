<script setup>
// Documents only some people open (ADR-0055): which numbers, who, and why.
import { onMounted, ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const v = ref(null), error = ref(''), why = ref({})
const blank = () => ({ shape: '', label: '', roles: [], people: [], reason: '' })
const f = ref(blank())
onMounted(() => api('/api/doc-access').then((r) => { v.value = r }).catch((e) => { error.value = e.message }))
async function call(path, body) { error.value = ''; try { v.value = await api(`/api/doc-access${path}`, { method: 'POST', body }); return true } catch (e) { error.value = e.message } }
async function add() { if (await call('', f.value)) f.value = blank() }
const who = (r) => [...r.roles.map((x) => t(x.replace('_', ' '))), ...r.people].join(', ')
</script>

<template>
  <section v-if="v" data-help="doc-access" class="wq-panel mt-5 p-5">
    <h2 class="wq-h2">{{ t('Documents only some people open') }}</h2>
    <p class="mb-3 max-w-3xl text-base text-ink-gray-7">{{ t('Others see that the document exists, its number and version, but not what it says: no text, file or search hits. The owner opens everything; so do people named to sign a document or asked to read it.') }}</p>
    <p v-if="error" class="wq-error mb-2" role="alert">{{ error }}</p>
    <div class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Numbers') }}</th><th>{{ t('What they are') }}</th><th>{{ t('Who may open them') }}</th><th>{{ t('Reason') }}</th><th /></tr></thead>
      <tbody><tr v-for="r in v.rules" :key="r.id" :class="r.ended_at ? 'text-ink-gray-5' : ''"><td class="font-mono">{{ r.shape }}</td><td>{{ r.label }}</td><td>{{ who(r) }}</td><td>{{ r.reason }}</td>
        <td><Badge v-if="r.ended_at" :label="t('ended {date}', { date: r.ended_at.slice(0, 10) })" />
          <form v-else-if="v.can_configure" class="flex gap-1" @submit.prevent="call(`/${r.id}/end`, { reason: why[r.id] || '' })"><input v-model="why[r.id]" class="wq-input w-32" :placeholder="t('Reason')" :aria-label="t('Reason')"><Button type="submit" size="sm" variant="ghost" :label="t('End')" :disabled="!why[r.id]?.trim()" /></form></td></tr>
        <tr v-if="!v.rules.length"><td colspan="5" class="wq-muted">{{ t('Everyone who sees the library opens every document.') }}</td></tr></tbody></table></div>
    <form v-if="v.can_configure" class="mt-4 flex flex-wrap items-end gap-3" @submit.prevent="add">
      <label class="wq-field">{{ t('Numbers (# a digit, @ a letter, * the rest)') }}<input v-model="f.shape" class="wq-input w-36 font-mono" placeholder="*-C05"></label>
      <label class="wq-field">{{ t('What they are') }}<input v-model="f.label" class="wq-input w-52"></label>
      <fieldset class="text-sm"><legend class="mb-1">{{ t('Roles') }}</legend><div class="flex flex-wrap gap-x-3 gap-y-1"><label v-for="r in v.roles.filter((x) => x !== 'owner')" :key="r" class="flex items-center gap-1"><input v-model="f.roles" type="checkbox" class="form-checkbox" :value="r">{{ t(r.replace('_', ' ')) }}</label></div></fieldset>
      <fieldset class="text-sm"><legend class="mb-1">{{ t('And these people') }}</legend><div class="flex max-w-2xl flex-wrap gap-x-3 gap-y-1"><label v-for="p in v.people" :key="p" class="flex items-center gap-1"><input v-model="f.people" type="checkbox" class="form-checkbox" :value="p">{{ p }}</label></div></fieldset>
      <label class="wq-field grow">{{ t('Reason') }}<input v-model="f.reason" class="wq-input"></label>
      <Button type="submit" variant="solid" :label="t('Restrict')" :disabled="!f.shape.trim() || !f.reason.trim() || !(f.roles.length + f.people.length)" />
    </form>
  </section>
</template>
