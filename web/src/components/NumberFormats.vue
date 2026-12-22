<script setup>
// The company's own document numbers (ADR-0045): shapes like ####-F##, the version behind them and the type each means.
import { onMounted, ref } from 'vue'
import { Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const props = defineProps({ types: { type: Object, required: true }, canEdit: Boolean })
const emit = defineEmits(['saved'])
const rows = ref([]), error = ref(''), notice = ref(''), busy = ref(false)
const load = async () => { rows.value = (await api('/api/docs/number-formats')).formats }
onMounted(() => load().catch((e) => { error.value = e.message }))
const add = () => rows.value.push({ shape: '', version: '.##', doc_type: 'procedure' })
async function save() {
  error.value = ''; notice.value = ''; busy.value = true
  try {
    rows.value = (await api('/api/docs/number-formats', { method: 'PUT', body: { formats: rows.value } })).formats
    notice.value = t('Number formats saved.'); emit('saved')
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>

<template>
  <section>
    <h2 class="wq-h2 mt-8">{{ t('Your number formats') }}</h2>
    <p class="wq-muted mb-3 max-w-3xl">{{ t('Write how your numbers look: # is a digit, @ a letter, * the rest. With ####-F## and the version .##, the file “0100-F02.03 Review log.pdf” is read as form 0100-F02, version 03. The number in the file name, the title block and the page footers is compared; a file that carries another number cannot go for approval.') }}</p>
    <p v-if="error" class="wq-error mb-2" role="alert">{{ error }}</p>
    <p v-if="notice" class="wq-muted mb-2" role="status">{{ notice }}</p>
    <div class="wq-panel overflow-x-auto">
      <table class="wq-table">
        <thead><tr><th>{{ t('Number') }}</th><th>{{ t('Version') }}</th><th>{{ t('Type') }}</th><th v-if="canEdit"></th></tr></thead>
        <tbody>
          <tr v-for="(r, n) in rows" :key="n">
            <td><input v-if="canEdit" v-model="r.shape" class="wq-input w-44 font-mono" :aria-label="t('Number')"><span v-else class="font-mono">{{ r.shape }}</span></td>
            <td><input v-if="canEdit" v-model="r.version" class="wq-input w-24 font-mono" :aria-label="t('Version')"><span v-else class="font-mono">{{ r.version }}</span></td>
            <td><select v-if="canEdit" v-model="r.doc_type" class="wq-input" :aria-label="t('Type')"><option v-for="(name, k) in props.types" :key="k" :value="k">{{ name }}</option></select><span v-else>{{ props.types[r.doc_type] }}</span></td>
            <td v-if="canEdit"><Button size="sm" variant="ghost" :label="t('Remove')" @click="rows.splice(n, 1)" /></td>
          </tr>
          <tr v-if="!rows.length"><td :colspan="canEdit ? 4 : 3" class="wq-muted">{{ t('None yet: numbers are read from labels such as “Doc No.” only.') }}</td></tr>
        </tbody>
      </table>
    </div>
    <div v-if="canEdit" class="mt-3 flex gap-2">
      <Button size="sm" :label="t('Add a format')" @click="add" />
      <Button size="sm" variant="solid" :loading="busy" :label="t('Save formats')" @click="save" />
    </div>
  </section>
</template>
