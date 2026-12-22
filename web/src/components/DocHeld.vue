<script setup>
// A revision that takes effect only when it has been read (ADR-0052): who still has to, and what quality decides.
import { computed, ref } from 'vue'
import { Button } from 'frappe-ui'
import { t } from '../i18n'

const props = defineProps({ d: { type: Object, required: true } })
const emit = defineEmits(['step'])
const f = ref({ reason: '', effective_on: '', password: '' })
const waiting = computed(() => props.d.training.filter((x) => x.status === 'pending'))
function go(now) {
  const b = now ? { reason: f.value.reason, password: f.value.password } : { reason: f.value.reason, effective_on: f.value.effective_on }
  f.value.password = ''
  emit('step', 'release', b, now ? t('In effect now.') : t('Moved to {date}.', { date: b.effective_on }))
}
</script>

<template>
  <section data-help="doc-held" class="wq-panel mt-5 p-5">
    <h2 class="wq-h2">{{ d.held_since ? t('Waiting for its readers') : t('Being read before it takes effect') }}</h2>
    <p class="text-base text-ink-gray-7">{{ waiting.length ? t('Still to read: {people}', { people: waiting.map((x) => x.email).join(', ') }) : t('Everyone has read it. It takes effect on its day.') }}</p>
    <form v-if="d.may_release && waiting.length" class="mt-3 flex flex-wrap items-end gap-3" @submit.prevent>
      <label class="wq-field grow">{{ t('Reason') }}<input v-model="f.reason" class="wq-input"></label>
      <label class="wq-field">{{ t('Move to a later day') }}<input v-model="f.effective_on" type="date" class="wq-input w-40"></label>
      <Button :label="t('Postpone')" :disabled="!f.reason.trim() || !f.effective_on" @click="go(false)" />
      <label class="wq-field">{{ t('Your password to sign') }}<input v-model="f.password" type="password" class="wq-input w-44" autocomplete="current-password"></label>
      <Button :label="t('Put in effect now')" :disabled="!f.reason.trim() || !f.password" @click="go(true)" />
    </form>
  </section>
</template>
