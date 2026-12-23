<script setup>
// The layers of a draft inspection plan (ADR-0058): where each layer's sample comes from, and how many units may fail
// by severity.
import { Button } from 'frappe-ui'
import { t } from '../i18n'

const layers = defineModel('layers', { type: Array, required: true })
const accept = defineModel('accept', { type: Object, required: true })
const HOW = { table: 'from the sampling table', fixed: 'always the same number', ask: 'set when the lot arrives' }
const add = () => layers.value.push({ name: '', how: 'table', n: '', aql: '' })
const start = () => { layers.value = [{ name: t('Shipping carton'), how: 'ask', n: '', aql: '' }, { name: t('Single piece'), how: 'table', n: '', aql: '' }, { name: t('Taken apart'), how: 'fixed', n: 5, aql: '' }] }
</script>

<template>
  <div class="layers mb-4 rounded-3 border border-outline-gray-2 p-4" data-help="iqc-plan-layers">
    <template v-if="!layers.length">
      <p class="mb-2 text-base">{{ t('The lot is inspected as one sample.') }} <span class="text-ink-gray-5">{{ t('If cartons, inner bags and pieces each have their own sample, inspect in layers.') }}</span></p>
      <Button :label="t('Inspect in layers')" @click="start" />
    </template>
    <template v-else>
      <h3 class="mb-2 text-base font-medium">{{ t('Layers') }}</h3>
      <div v-for="(x, i) in layers" :key="i" class="mb-2 flex flex-wrap items-end gap-2">
        <label class="wq-field">{{ t('Layer') }}<input v-model="x.name" class="wq-input w-48"></label>
        <label class="wq-field">{{ t('How many') }}<select v-model="x.how" class="wq-select"><option v-for="(l, k) in HOW" :key="k" :value="k">{{ t(l) }}</option></select></label>
        <label v-if="x.how === 'fixed'" class="wq-field">{{ t('Number') }}<input v-model="x.n" type="number" min="1" class="wq-input w-24"></label>
        <label v-if="x.how === 'table'" class="wq-field">{{ t('AQL if another') }}<input v-model="x.aql" class="wq-input w-28" inputmode="decimal"></label>
        <Button size="sm" variant="ghost" :label="t('Remove')" @click="layers.splice(i, 1)" />
      </div>
      <Button size="sm" :label="t('Add a layer')" icon-left="lucide-plus" @click="add" />
      <div class="mt-3 flex flex-wrap items-end gap-3">
        <span class="pb-2 text-base">{{ t('Units allowed to fail in a layer:') }}</span>
        <label class="wq-field">{{ t('defect::critical') }}<input v-model="accept.critical" type="number" min="0" class="wq-input w-20"></label>
        <label class="wq-field">{{ t('defect::major') }}<input v-model="accept.major" type="number" min="0" class="wq-input w-20"></label>
        <label class="wq-field">{{ t('defect::minor') }}<select class="wq-select" :value="accept.minor === 'table' ? 'table' : 'n'" @change="accept.minor = $event.target.value === 'table' ? 'table' : 0"><option value="table">{{ t('Ac of the sampling table') }}</option><option value="n">{{ t('a number') }}</option></select></label>
        <label v-if="accept.minor !== 'table'" class="wq-field">{{ t('Number') }}<input v-model="accept.minor" type="number" min="0" class="wq-input w-20"></label>
      </div>
    </template>
  </div>
</template>
