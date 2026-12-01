<template>
  <!-- 中文语言包从这里下发：Element Plus 改成按需引入后，不再有 app.use(ElementPlus) 统一配置 -->
  <el-config-provider :locale="zhCn">
    <router-view />
  </el-config-provider>
</template>

<script setup>
import zhCn from 'element-plus/es/locale/lang/zh-cn'
</script>
