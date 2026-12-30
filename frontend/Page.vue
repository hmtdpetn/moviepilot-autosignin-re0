<script setup>
import { onMounted, ref } from 'vue'
import NativeParts from './NativeParts'

const props = defineProps({
  api: { type: Object, required: true },
  pluginId: { type: String, required: true },
})
const emit = defineEmits(['switch', 'close'])
const items = ref(null)
const failed = ref(false)

onMounted(async () => {
  try {
    const base = `plugin/${props.pluginId}/re0`
    const history = await props.api.get(`${base}/pt-history`)
    items.value = history.items
  } catch {
    failed.value = true
  }
})
</script>

<template>
  <VCardText>
    <VAlert v-if="failed" type="error" variant="tonal">无法读取签到详情，请关闭后重试。</VAlert>
    <VProgressLinear v-else-if="!items" indeterminate />
    <NativeParts v-else :items="items" />
  </VCardText>
  <VCardActions class="app-dialog-actions">
    <VBtn color="info" variant="tonal" @click="emit('switch')">配置</VBtn>
    <VSpacer />
    <VBtn variant="tonal" @click="emit('close')">关闭</VBtn>
  </VCardActions>
</template>
