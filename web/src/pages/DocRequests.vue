<script setup>
// Document change requests (ADR-0048): the list, and whether documents change only under an approved request.
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const router = useRouter()
const v = ref(null), error = ref(''), reason = ref('')
const THEME = { draft: 'gray', submitted: 'amber', approved: 'blue', closed: 'green', cancelled: 'gray' }
const load = async () => { try { v.value = await api('/api/doc-requests') } catch (e) { error.value = e.message } }
load()
async function rule() {
  error.value = ''
  try { await api('/api/doc-requests/rule', { method: 'POST', body: { required: !v.value.required, reason: reason.value } }); reason.value = ''; await load() } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :crumbs="[{ label: t('Documents'), to: '/documents' }]"><template #title>{{ t('Document change requests') }}</template>
    <Button v-if="v?.can_edit" variant="solid" icon-left="lucide-plus" :label="t('New request')" @click="router.push('/documents/requests/new')" /></PageTop>
  <p v-if="error" class="wq-error mb-4" role="alert">{{ error }}</p>
  <template v-if="v">
    <p class="wq-muted mb-4 max-w-3xl">{{ v.required ? t('A controlled document gets a new revision, or becomes obsolete, only under an approved request.') : t('Requests are optional here: a document can also change without one.') }}</p>
    <p v-if="!v.rows.length" class="wq-muted mb-6">{{ t('No requests yet.') }}</p>
    <div v-else data-help="request-list" class="wq-panel mb-6 overflow-x-auto"><table class="wq-table">
      <thead><tr><th>{{ t('Request') }}</th><th>{{ t('Title') }}</th><th>{{ t('Documents') }}</th><th>{{ t('Requested by') }}</th><th>{{ t('Status') }}</th></tr></thead>
      <tbody><tr v-for="r in v.rows" :key="r.id"><td class="whitespace-nowrap"><RouterLink :to="`/documents/requests/${r.id}`" class="wq-link">{{ r.name }}</RouterLink></td>
        <td>{{ r.title }}</td><td class="max-w-80 truncate" :title="r.numbers">{{ r.numbers }}</td><td>{{ r.requester }}</td><td><Badge :theme="THEME[r.status]" :label="t(r.status)" /></td></tr></tbody></table></div>
    <form v-if="v.can_configure" class="flex flex-wrap items-center gap-2" @submit.prevent="rule">
      <input v-model="reason" class="wq-input w-80 max-w-full" :placeholder="t('Reason, e.g. the procedure that asks for it')" :aria-label="t('Reason')">
      <Button type="submit" :disabled="!reason.trim()" :label="v.required ? t('Make requests optional') : t('Require a request for every change')" />
    </form>
  </template>
</template>
