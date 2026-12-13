<script setup>
// Report a problem from the floor (ADR-0042 §3): scan the item, say how many and where, take a photo, send. It opens a
// nonconformance and its first hold; Quality writes the description and cause later. One screen, phone first.
import { computed, inject, ref } from 'vue'
import { Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { apiForm } from '../api'
import { t } from '../i18n'

const ws = inject('workspace')
const blank = () => ({ item_code: '', qty: '', location: '', lot_no: '', note: '' })
const f = ref(blank())
const photos = ref([])
const error = ref('')
const sent = ref(null)
const busy = ref(false)
const canEdit = computed(() => ws.value?.user.permissions.includes('quality:edit'))
const first = ref(null)

function next(e) {
  const fields = [...e.target.form.querySelectorAll('input, textarea')]
  const i = fields.indexOf(e.target)
  if (i >= 0 && i < fields.length - 1) { e.preventDefault(); fields[i + 1].focus() }
}
function pick(e) { photos.value = [...photos.value, ...e.target.files].slice(0, 5); e.target.value = '' }
async function send() {
  error.value = ''; busy.value = true
  try {
    const form = new FormData()
    for (const [k, v] of Object.entries(f.value)) form.append(k, v)
    for (const p of photos.value) form.append('photos', p)
    sent.value = await apiForm('/api/quality/quick-report', form)
    f.value = { ...blank(), location: f.value.location }
    photos.value = []
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
function again() { sent.value = null; setTimeout(() => first.value?.focus(), 0) }
</script>

<template>
  <PageTop><template #title>{{ t('Report on the floor') }}</template></PageTop>
  <p class="mb-4 max-w-xl text-base text-ink-gray-7">{{ t('Scan the item, say how many and where they are held, add a photo. Quality writes the description and cause later.') }}</p>
  <p v-if="error" class="wq-error mb-4 max-w-xl">{{ error }}</p>

  <div v-if="sent" class="wq-panel max-w-xl p-5" data-help="quick-report-sent">
    <p class="text-lg font-semibold text-ink-green-7">{{ t('Reported as {name}.', { name: sent.name }) }}</p>
    <p class="wq-muted mt-1">{{ t('Keep the parts where you said; Quality will count and sort them.') }}</p>
    <div class="mt-4 flex flex-wrap gap-2">
      <Button variant="solid" :label="t('Report another')" @click="again" />
      <RouterLink v-if="canEdit" :to="`/quality/ncr/${sent.id}`" class="wq-link self-center">{{ t('See this report') }}</RouterLink>
    </div>
  </div>

  <form v-else data-help="quick-report" class="wq-panel grid max-w-xl gap-4 p-5" @submit.prevent="send">
    <label class="wq-field">{{ t('Item') }}<input ref="first" v-model="f.item_code" class="wq-input font-mono text-lg" autofocus required @keydown.enter="next"></label>
    <div class="grid grid-cols-2 gap-3">
      <label class="wq-field">{{ t('How many') }}<input v-model="f.qty" inputmode="decimal" class="wq-input text-lg" required @keydown.enter="next"></label>
      <label class="wq-field">{{ t('Lot (if known)') }}<input v-model="f.lot_no" class="wq-input font-mono" @keydown.enter="next"></label>
    </div>
    <label class="wq-field">{{ t('Held where') }}<input v-model="f.location" class="wq-input" :placeholder="t('e.g. red bin at line 2')" required @keydown.enter="next"></label>
    <label class="wq-field">{{ t('What you saw (optional)') }}<textarea v-model="f.note" class="wq-textarea" rows="2"></textarea></label>
    <div>
      <label class="inline-flex cursor-pointer items-center gap-2 rounded-3 border border-outline-gray-3 px-3 py-2 text-base">
        {{ t('Take or add a photo') }}
        <input type="file" accept="image/*" capture="environment" multiple class="sr-only" @change="pick"></label>
      <ul v-if="photos.length" class="mt-2 flex flex-wrap gap-2 text-sm text-ink-gray-6">
        <li v-for="(p, i) in photos" :key="i" class="rounded-2 bg-surface-gray-2 px-2 py-1">{{ p.name }}
          <button type="button" class="ms-1 text-ink-gray-5" :aria-label="t('Remove')" @click="photos.splice(i, 1)">×</button></li>
      </ul>
    </div>
    <Button type="submit" variant="solid" size="lg" :label="t('Send report')" :loading="busy" />
  </form>
</template>
