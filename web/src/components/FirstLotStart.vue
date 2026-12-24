<script setup>
// On an incoming inspection: its first article, or why this delivery may need one and how to open it (ADR-0070).
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const props = defineProps({ inspection: { type: Object, required: true } })
const router = useRouter()
const show = ref(false)
const reasons = ref([])
const note = ref('')
const error = ref('')
async function open() {
  error.value = ''
  try {
    const f = await api('/api/first-lots', { method: 'POST', body: { inspection_id: props.inspection.id, reasons: reasons.value, note: note.value } })
    router.push(`/quality/first-lots/${f.id}`)
  } catch (e) { error.value = e.message }
}
</script>

<template>
  <div class="mt-2 text-sm" data-help="iqc-first-article">
    <p v-if="inspection.first_article.record">{{ t('First article') }} <RouterLink :to="`/quality/first-lots/${inspection.first_article.record.id}`" class="wq-link">{{ inspection.first_article.record.name }}</RouterLink> <Badge :theme="inspection.first_article.record.status === 'decided' ? 'green' : 'amber'" :label="t(inspection.first_article.record.status === 'decided' ? inspection.first_article.record.verdict : 'open')" /></p>
    <template v-else-if="inspection.status !== 'void'">
      <p v-if="inspection.first_article.hint" class="mb-1 rounded-3 bg-surface-amber-1 px-3 py-2 text-ink-amber-8">{{ inspection.first_article.hint }} {{ t('It may need a first article.') }}</p>
      <a v-if="inspection.can_edit && !show" href="#" class="wq-link" @click.prevent="show = true">{{ t('This is a first article') }}</a>
      <form v-if="show" class="mt-1" @submit.prevent="open">
        <p class="mb-1 font-medium">{{ t('Why it is a first article') }}</p>
        <div class="mb-2 grid gap-1 sm:grid-cols-2 lg:grid-cols-3"><label v-for="(name, k) in inspection.first_article.reasons" :key="k" class="flex items-center gap-2"><input v-model="reasons" type="checkbox" :value="k" class="form-checkbox">{{ name }}</label></div>
        <input v-if="reasons.includes('other')" v-model="note" class="wq-input mb-2 w-96 max-w-full" :placeholder="t('What the other reason is')">
        <p v-if="error" class="wq-error mb-2">{{ error }}</p>
        <Button type="submit" :label="t('Open the first article')" :disabled="!reasons.length" /> <span v-if="inspection.po_no" class="ms-2 text-ink-gray-5">{{ t('It covers every inspection of this purchase order.') }}</span></form>
    </template>
  </div>
</template>
