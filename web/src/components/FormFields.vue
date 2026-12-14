<script setup>
// The fields of a form (ADR-0040 40a), filled in or read. Field types come from the form type's configuration.
import { t } from '../i18n'

const props = defineProps({ fields: { type: Array, required: true }, values: { type: Object, required: true },
  readonly: { type: Boolean, default: false }, people: { type: Array, default: () => [] } })

function addRow(f) { (props.values[f.key] ||= []).push({}) }
function delRow(f, i) { props.values[f.key].splice(i, 1) }
const show = (v) => (Array.isArray(v) ? v.join(', ') : v ?? '')
</script>

<template>
  <div class="grid gap-3 md:grid-cols-2">
    <template v-for="f in fields" :key="f.key">
      <div v-if="f.type === 'table'" class="md:col-span-2">
        <div class="mb-1 text-sm font-medium text-ink-gray-7">{{ f.label }}<span v-if="f.required && !readonly" class="text-ink-red-6"> *</span></div>
        <table class="wq-table text-sm"><thead><tr><th v-for="c in f.columns" :key="c.key">{{ c.label || c.key }}</th><th v-if="!readonly" /></tr></thead>
          <tbody><tr v-for="(row, i) in values[f.key] || []" :key="i">
            <td v-for="c in f.columns" :key="c.key">
              <span v-if="readonly">{{ show(row[c.key]) }}</span>
              <select v-else-if="c.type === 'choice'" v-model="row[c.key]" class="wq-select"><option value="" /><option v-for="o in c.options || []" :key="o">{{ o }}</option></select>
              <input v-else v-model="row[c.key]" class="wq-input" :type="['number', 'money'].includes(c.type) ? 'number' : c.type === 'date' ? 'date' : 'text'">
            </td>
            <td v-if="!readonly"><button type="button" class="wq-link text-sm" @click="delRow(f, i)">{{ t('Remove') }}</button></td>
          </tr></tbody></table>
        <button v-if="!readonly" type="button" class="wq-link mt-1 text-sm" @click="addRow(f)">{{ t('Add a row') }}</button>
      </div>
      <label v-else class="wq-field" :class="{ 'md:col-span-2': f.type === 'long_text' }">
        <span>{{ f.label }}<span v-if="f.required && !readonly" class="text-ink-red-6"> *</span></span>
        <div v-if="readonly" class="text-base text-ink-gray-8 whitespace-pre-wrap">{{ show(values[f.key]) || '—' }}</div>
        <textarea v-else-if="f.type === 'long_text'" v-model="values[f.key]" class="wq-input" rows="3" />
        <select v-else-if="f.type === 'choice'" v-model="values[f.key]" class="wq-select"><option value="" /><option v-for="o in f.options || []" :key="o">{{ o }}</option></select>
        <select v-else-if="f.type === 'person'" v-model="values[f.key]" class="wq-select"><option value="" /><option v-for="p in people" :key="p">{{ p }}</option></select>
        <input v-else v-model="values[f.key]" class="wq-input" :type="['number', 'money'].includes(f.type) ? 'number' : f.type === 'date' ? 'date' : 'text'" :min="f.min" :max="f.max">
      </label>
    </template>
  </div>
</template>
