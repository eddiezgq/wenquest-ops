<script setup>
// Draft an inspection plan from the item's product specification (ADR-0060): choose the chapters and the other sizes,
// the AI drafts, code checks every value against the words, a person checks the draft.
import { computed, ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const props = defineProps({ item: { type: String, default: '' }, aql: { type: [String, Number], default: '' } })
const s = ref(null)
const none = ref('')
const error = ref('')
const busy = ref(false)
const picked = ref([])
const also = ref([])
const made = ref([])
watch(() => props.item, async (item) => {
  s.value = null; none.value = ''; error.value = ''; also.value = []
  if (!item) return
  try {
    const got = await api(`/api/iqc/specification?item=${encodeURIComponent(item)}`)
    if (item !== props.item) return
    s.value = got; picked.value = got.chapters.filter((c) => c.usual).map((c) => c.id)
  } catch (e) { none.value = e.message }
}, { immediate: true })
const others = computed(() => (s.value?.items || []).filter((x) => x !== props.item))
const all = computed({ get: () => others.value.length > 0 && also.value.length === others.value.length, set: (v) => { also.value = v ? [...others.value] : [] } })
async function draft() {
  error.value = ''; busy.value = true; made.value = []
  try {
    made.value = (await api('/api/iqc/plans-from-specification', { method: 'POST', body: { item_code: props.item, aql: Number(props.aql), chapters: picked.value, also: also.value } })).plans
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>

<template>
  <div v-if="item || made.length" class="from-spec mt-4 rounded-3 border border-outline-gray-2 p-4" data-help="iqc-from-spec">
    <p v-if="none" class="wq-muted">{{ none }}</p>
    <template v-if="s">
      <h3 class="mb-1 text-base font-medium">{{ t('Draft it from the specification {name}', { name: `${s.set} ${s.family}` }) }}</h3>
      <p class="wq-muted mb-3 max-w-3xl">{{ t('The AI reads the chapters and drafts what to check, with the words each value stands on. Values the specification does not hold are left open. You check the draft; someone else enables it.') }}</p>
      <div class="mb-3 flex flex-wrap gap-x-5 gap-y-1"><label v-for="c in s.chapters" :key="c.id" class="flex items-center gap-2 text-sm"><input v-model="picked" type="checkbox" class="form-checkbox" :value="c.id">{{ c.number }} {{ c.title }}</label></div>
      <details v-if="others.length" class="mb-3"><summary class="cursor-pointer text-sm text-ink-gray-7">{{ t('Also draft the other items of this specification ({n} chosen)', { n: also.length }) }}</summary>
        <label class="my-2 flex items-center gap-2 text-sm"><input v-model="all" type="checkbox" class="form-checkbox">{{ t('All {n}', { n: others.length }) }}</label>
        <div class="flex flex-wrap gap-x-4 gap-y-1"><label v-for="x in others" :key="x" class="flex items-center gap-1 text-sm"><input v-model="also" type="checkbox" class="form-checkbox" :value="x">{{ x }}</label></div></details>
      <Button v-if="s.can_ai" variant="solid" icon-left="lucide-sparkles" :label="busy ? t('Reading, this takes a minute…') : t('Draft from the specification')" :loading="busy" :disabled="!(Number(aql) > 0) || !picked.length" @click="draft" />
      <span v-if="s.can_ai && !(Number(aql) > 0)" class="ms-2 text-sm text-ink-gray-5">{{ t('Give the AQL first.') }}</span>
      <p v-if="!s.can_ai" class="wq-muted">{{ t('The AI is not available to you here; write the plan yourself.') }}</p>
    </template>
    <p v-if="error" class="wq-error mt-3">{{ error }}</p>
    <ul v-if="made.length" class="mt-3 text-sm"><li v-for="p in made" :key="p.id"><RouterLink :to="`/quality/iqc/plans/${p.id}`" class="wq-link">{{ t('Plan for {item}', { item: p.item_code }) }}</RouterLink>
      <span :class="p.to_check ? 'text-ink-amber-7' : 'text-ink-gray-5'"> {{ p.to_check ? t('{n} values left open', { n: p.to_check }) : t('every value found') }}</span></li></ul>
  </div>
</template>
