<script setup>
// Who signs dispositions that need approval, and the company's risk scale (ADR-0059).
import { ref } from 'vue'
import { Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const v = ref(null)
const board = ref([])
const max = ref(5)
const bands = ref([])
const error = ref('')
const done = ref('')
function fill(x) {
  v.value = x
  board.value = x.board.map((b) => ({ ...b })); max.value = x.scale?.max || 5; bands.value = (x.scale?.bands || []).map((b) => ({ ...b }))
}
api('/api/quality/review-board').then(fill).catch((e) => { error.value = e.message })
async function save() {
  error.value = ''; done.value = ''
  try {
    fill(await api('/api/quality/review-board', { method: 'PUT', body: { board: board.value.filter((b) => b.email),
      scale: bands.value.length ? { max: Number(max.value), bands: bands.value.map((b) => ({ ...b, to: Number(b.to) })) } : null } }))
    done.value = t('Saved.')
  } catch (e) { error.value = e.message }
}
const addBand = () => bands.value.push({ to: bands.value.length ? '' : Number(max.value) ** 3, text: '', block: false, capa: false })
</script>

<template>
  <section v-if="v" class="board wq-panel mt-6 p-5" data-help="ncr-board">
    <h2 class="wq-h2 mt-0">{{ t('Review board and risk scores') }}</h2>
    <p v-if="error" class="wq-error mb-3">{{ error }}</p><p v-if="done" class="mb-3 text-base text-ink-green-7">{{ done }}</p>
    <p class="wq-muted mb-3 max-w-3xl">{{ t('Everyone on the board signs a disposition that needs approval, except the person who submitted it. Someone marked “only when needed” may sign and is not waited for. With nobody here, any one other person approves it.') }}</p>
    <fieldset :disabled="!v.can_configure">
      <div v-for="(b, i) in board" :key="i" class="mb-2 flex flex-wrap items-end gap-2">
        <label class="wq-field">{{ t('Person') }}<select v-model="b.email" class="wq-select w-56"><option value="" /><option v-for="p in v.people" :key="p.email" :value="p.email">{{ p.name }}</option></select></label>
        <label class="wq-field">{{ t('Function') }}<input v-model="b.function" class="wq-input w-56"></label>
        <label class="flex items-center gap-1 pb-1 text-sm"><input v-model="b.optional" type="checkbox" class="form-checkbox">{{ t('only when needed') }}</label>
        <Button v-if="v.can_configure" size="sm" variant="ghost" :label="t('Remove')" @click="board.splice(i, 1)" /></div>
      <Button v-if="v.can_configure" size="sm" icon-left="lucide-plus" :label="t('Add a person')" @click="board.push({ email: '', function: '' })" />
      <h3 class="mb-1 mt-5 text-base font-medium">{{ t('Risk scores') }}</h3>
      <p class="wq-muted mb-3 max-w-3xl">{{ t('RPN is how bad × how often × how hard to find. Enter the bands of your own procedure; with none, no scores are asked.') }}</p>
      <div v-if="bands.length" class="mb-2"><label class="wq-field">{{ t('Scores go from 1 to') }}<input v-model="max" type="number" min="2" max="10" class="wq-input w-20"></label></div>
      <div v-for="(b, i) in bands" :key="i" class="mb-2 flex flex-wrap items-end gap-2">
        <label class="wq-field">{{ t('RPN up to') }}<input v-model="b.to" type="number" min="1" class="wq-input w-24"></label>
        <label class="wq-field">{{ t('What to do') }}<input v-model="b.text" class="wq-input w-80 max-w-full"></label>
        <label class="flex items-center gap-1 pb-1 text-sm"><input v-model="b.capa" type="checkbox" class="form-checkbox">{{ t('needs a corrective action') }}</label>
        <label class="flex items-center gap-1 pb-1 text-sm"><input v-model="b.block" type="checkbox" class="form-checkbox">{{ t('may not be used') }}</label>
        <Button v-if="v.can_configure" size="sm" variant="ghost" :label="t('Remove')" @click="bands.splice(i, 1)" /></div>
      <Button v-if="v.can_configure" size="sm" icon-left="lucide-plus" :label="t('Add a band')" @click="addBand" />
      <div v-if="v.can_configure" class="mt-4"><Button variant="solid" :label="t('Save')" @click="save" /></div>
    </fieldset>
  </section>
</template>
