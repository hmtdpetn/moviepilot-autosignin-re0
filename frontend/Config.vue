<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import NativeParts from './NativeParts'

const props = defineProps({
  api: { type: Object, required: true },
  pluginId: { type: String, required: true },
  initialConfig: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['save', 'switch', 'close'])
const form = ref({ ...props.initialConfig })
const items = ref([])
const status = ref(null)
const cookie = ref('')
const pending = ref(false)
const notice = ref('')
const success = ref(false)
const ptqqCookie = ref('')
const ptqqPending = ref(false)
const ptqqNotice = ref('')
const ptqqSuccess = ref(false)
const loadFailure = ref(false)
const proxyFile = ref(null)
const importing = ref(false)
const importNotice = ref('')
const importSuccess = ref(false)
const base = `plugin/${props.pluginId}/re0`
const routes = computed(() => [{ title: '直连', value: 'direct' }, ...(status.value?.nodes ?? [])])
const re0ProxyChanged = computed(() => form.value.re0_route !== status.value?.route
  || form.value.proxy_sites?.includes('re0') !== status.value?.proxy_sites?.includes('re0'))
const ptqqConfigured = computed(() => status.value?.ptqq?.configured === true)
const ptqqProxyChanged = computed(() => form.value.re0_route !== status.value?.route
  || form.value.proxy_sites?.includes('ptqq') !== status.value?.proxy_sites?.includes('ptqq'))
const busy = computed(() => importing.value || pending.value || ptqqPending.value)

onMounted(async () => {
  try {
    const [pt, re0] = await Promise.all([
      props.api.get(`${base}/pt-form`),
      props.api.get(`${base}/status`),
    ])
    items.value = pt.items
    form.value.re0_route = re0.route
    form.value.proxy_sites = [...re0.proxy_sites]
    form.value.ptqq_enabled = re0.ptqq?.enabled ?? false
    form.value.ptqq_ua = re0.ptqq?.ua ?? ''
    status.value = re0
  } catch {
    loadFailure.value = true
  }
})

onBeforeUnmount(() => {
  cookie.value = ''
  ptqqCookie.value = ''
})

async function importNodes() {
  const file = Array.isArray(proxyFile.value) ? proxyFile.value[0] : proxyFile.value
  if (!file || busy.value) return
  importNotice.value = ''
  importSuccess.value = false
  if (file.size > 2 * 1024 * 1024) {
    importNotice.value = '文件超过 2 MB，请单独导出所需节点。'
    return
  }
  importing.value = true
  try {
    const result = await props.api.post(`${base}/proxies`, await file.arrayBuffer(), {
      headers: { 'Content-Type': 'application/octet-stream' }, feedback: 'silent',
    })
    importSuccess.value = result.success === true
    if (importSuccess.value) {
      status.value = { ...status.value, nodes: result.nodes }
      proxyFile.value = null
      const skipped = result.skipped ? `，跳过 ${result.skipped} 个不支持的条目` : ''
      importNotice.value = `已导入 ${result.count} 个节点${skipped}。可在上方选择节点，然后保存配置。`
    } else {
      importNotice.value = result.message || '未能导入代理节点。'
    }
  } catch {
    importNotice.value = '导入失败，请检查 MP 连接。'
  } finally {
    importing.value = false
  }
}

async function validate() {
  if (!cookie.value || busy.value || !status.value || re0ProxyChanged.value) return
  notice.value = ''
  pending.value = true
  try {
    const response = await props.api.post(`${base}/cookie`, { cookie: cookie.value }, { feedback: 'silent' })
    success.value = response.success === true
    notice.value = response.message || '验证未完成，请稍后再试。'
    if (success.value) {
      cookie.value = ''
      status.value = { ...status.value, configured: true }
    }
  } catch {
    success.value = false
    notice.value = '验证未完成，请检查 MP 连接。'
  } finally {
    pending.value = false
  }
}

async function validatePtqq() {
  if (!ptqqCookie.value || busy.value || !status.value || ptqqProxyChanged.value) return
  ptqqNotice.value = ''
  ptqqPending.value = true
  const ua = (form.value.ptqq_ua ?? '').replace(/[\x00-\x1f\x7f-\x9f]/g, '').trim().slice(0, 512)
  try {
    const response = await props.api.post(`${base}/ptqq/cookie`, { cookie: ptqqCookie.value, ua }, { feedback: 'silent' })
    ptqqSuccess.value = response.success === true
    ptqqNotice.value = response.message || '验证未完成，请稍后再试。'
    if (ptqqSuccess.value) {
      ptqqCookie.value = ''
      form.value.ptqq_ua = ua
      status.value = { ...status.value, ptqq: { ...status.value.ptqq, configured: true, ua } }
    }
  } catch {
    ptqqSuccess.value = false
    ptqqNotice.value = '验证未完成，请检查 MP 连接。'
  } finally {
    ptqqPending.value = false
  }
}
</script>

<template>
  <VCardText>
    <VAlert v-if="loadFailure" type="error" variant="tonal">无法读取插件设置，请关闭后重试。</VAlert>
    <VProgressLinear v-else-if="!status" indeterminate />
    <template v-else>
      <h3 class="mb-3">插件代理</h3>
      <VSelect v-model="form.re0_route" label="代理节点"
        :items="routes" :disabled="busy"
        hint="选择直连时，不启用插件专用代理。" persistent-hint />
      <VSelect v-model="form.proxy_sites" class="mt-3" label="代理站点" :items="status.proxy_site_options"
        multiple chips closable-chips :disabled="busy"
        hint="仅已选站点使用所选节点；更改后请保存配置。" persistent-hint />
      <VFileInput v-model="proxyFile" class="mt-3" accept=".json,.yaml,.yml,.zip"
        label="代理文件" hint="支持含节点的 Clash JSON、YAML 和 FlClash 本地备份。导入会更新同名节点。"
        persistent-hint :disabled="busy" />
      <VBtn class="mb-3" color="primary" variant="tonal" :loading="importing"
        :disabled="!proxyFile || busy" @click="importNodes">
        导入代理节点
      </VBtn>
      <VAlert v-if="importNotice" class="mb-3" :type="importSuccess ? 'success' : 'warning'" variant="tonal" role="status">
        {{ importNotice }}
      </VAlert>
      <VDivider class="my-5" />
      <h3 class="mb-3">Re0 签到</h3>
      <VSwitch v-model="form.re0_enabled" label="启用 Re0 每日签到" color="primary"
        hint="保存配置后，每天北京时间 08:00 进行普通签到。"
        persistent-hint :disabled="!status.configured && !form.re0_enabled" />
      <p class="mt-3 mb-2">{{ status.configured ? '已保存 Cookie，过期后可在此更换。' : '尚未配置 Re0 Cookie。' }}</p>
      <VTextField v-model="cookie" type="password" autocomplete="off" :maxlength="16384"
        label="Re0 Cookie" placeholder="粘贴浏览器里的完整 Cookie 请求头"
        hint="只读取 Re0 登录状态，验证通过后保存。" persistent-hint
        :disabled="pending" @keydown.enter.prevent="validate" />
      <VBtn color="primary" variant="tonal" :loading="pending"
        :disabled="!cookie || busy || re0ProxyChanged" @click="validate">
        验证并保存 Cookie
      </VBtn>
      <VAlert v-if="re0ProxyChanged" class="mt-3" type="info" variant="tonal" role="status">
        代理节点或 Re0 的代理选择已更改，请先保存配置，再验证 Cookie。
      </VAlert>
      <VAlert v-else-if="notice" class="mt-3" :type="success ? 'success' : 'warning'" variant="tonal" role="status">
        {{ notice }}
      </VAlert>
      <VDivider class="my-5" />
      <h3 class="mb-3">PTQQ 签到</h3>
      <VSwitch v-model="form.ptqq_enabled" label="启用 PTQQ 每日签到" color="primary"
        hint="保存配置后，每天北京时间 08:05 进行每日签到。"
        persistent-hint :disabled="!ptqqConfigured && !form.ptqq_enabled" />
      <p class="mt-3 mb-2">{{ ptqqConfigured ? '已保存 Cookie，过期后可在此更换。' : '尚未配置 PTQQ Cookie。' }}</p>
      <VTextField v-model="ptqqCookie" type="password" autocomplete="off" :maxlength="16384"
        label="PTQQ Cookie" placeholder="粘贴浏览器里的完整 Cookie 请求头"
        hint="只读取 PTQQ 登录状态，验证通过后保存。" persistent-hint
        :disabled="ptqqPending" @keydown.enter.prevent="validatePtqq" />
      <VTextField v-model="form.ptqq_ua" class="mt-3" label="PTQQ User-Agent（可选）" :maxlength="512"
        hint="留空使用默认 Chrome UA；建议与浏览器抓包一致。" persistent-hint :disabled="ptqqPending" />
      <VBtn color="primary" variant="tonal" :loading="ptqqPending"
        :disabled="!ptqqCookie || busy || ptqqProxyChanged" @click="validatePtqq">
        验证并保存 Cookie
      </VBtn>
      <VAlert v-if="ptqqProxyChanged" class="mt-3" type="info" variant="tonal" role="status">
        代理节点或 PTQQ 的代理选择已更改，请先保存配置，再验证 Cookie。
      </VAlert>
      <VAlert v-else-if="ptqqNotice" class="mt-3" :type="ptqqSuccess ? 'success' : 'warning'" variant="tonal" role="status">
        {{ ptqqNotice }}
      </VAlert>
      <VDivider class="my-5" />
      <h3 class="mb-3">PT 站点签到</h3>
      <NativeParts :items="items" :model="form" />
    </template>
  </VCardText>
  <VCardActions class="app-dialog-actions">
    <VBtn color="info" variant="tonal" @click="emit('switch')">签到详情</VBtn>
    <VSpacer />
    <VBtn variant="tonal" @click="emit('close')">关闭</VBtn>
    <VBtn color="primary" variant="tonal" :disabled="!status || busy"
      @click="emit('save', { ...form })">保存配置</VBtn>
  </VCardActions>
</template>
