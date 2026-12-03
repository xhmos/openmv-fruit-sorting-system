<template>
  <div class="login-page">
    <div class="login-card">
      <div class="brand">
        <div class="logo">OpenMV</div>
        <h1>注册一级管理员</h1>
        <p>创建独立数据流，管理本流二级操作员</p>
      </div>

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        size="large"
        @keyup.enter="submit"
      >
        <el-form-item prop="username">
          <el-input
            v-model="form.username"
            placeholder="请设置账号（3~20 位字母、数字或下划线）"
            :prefix-icon="User"
            clearable
          />
        </el-form-item>
        <el-form-item prop="stream_name">
          <el-input
            v-model="form.stream_name"
            placeholder="请填写数据流名称（如：一号产线）"
            :prefix-icon="DataLine"
            clearable
          />
        </el-form-item>
        <el-form-item prop="password">
          <el-input
            v-model="form.password"
            type="password"
            placeholder="请设置密码（6~64 位）"
            :prefix-icon="Lock"
            show-password
          />
        </el-form-item>
        <el-form-item prop="confirm">
          <el-input
            v-model="form.confirm"
            type="password"
            placeholder="请再次输入密码"
            :prefix-icon="Lock"
            show-password
          />
        </el-form-item>
        <el-button type="primary" class="submit-btn" :loading="loading" @click="submit">
          注 册
        </el-button>
        <div class="register-link">
          已有账号？
          <el-link type="primary" :underline="false" @click="goLogin">返回登录</el-link>
        </div>
      </el-form>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { User, Lock, DataLine } from '@element-plus/icons-vue'
import { useUserStore } from '../store/user'

const router = useRouter()
const store = useUserStore()

const formRef = ref(null)
const loading = ref(false)
const form = reactive({ username: '', stream_name: '', password: '', confirm: '' })

const validateConfirm = (_rule, value, callback) => {
  if (value !== form.password) {
    callback(new Error('两次输入的密码不一致'))
  } else {
    callback()
  }
}

const rules = {
  username: [
    { required: true, message: '请输入账号', trigger: 'blur' },
    {
      pattern: /^[A-Za-z0-9_]{3,20}$/,
      message: '只能是 3~20 位字母、数字或下划线',
      trigger: 'blur',
    },
  ],
  stream_name: [
    { required: true, message: '请输入数据流名称', trigger: 'blur' },
    { min: 2, max: 30, message: '名称长度需在 2~30 位之间', trigger: 'blur' },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 6, max: 64, message: '密码长度需在 6~64 位之间', trigger: 'blur' },
  ],
  confirm: [
    { required: true, message: '请再次输入密码', trigger: 'blur' },
    { validator: validateConfirm, trigger: 'blur' },
  ],
}

function submit() {
  if (loading.value) return
  formRef.value.validate(async (valid) => {
    if (!valid) return
    loading.value = true
    try {
      await store.register({
        username: form.username,
        password: form.password,
        stream_name: form.stream_name,
      })
      ElMessage.success('注册成功，已进入你的数据流')
      router.replace('/dashboard')
    } catch (e) {
      // 错误提示由 axios 拦截器统一处理（重名、流名占用等）
    } finally {
      loading.value = false
    }
  })
}

function goLogin() {
  router.push('/login')
}
</script>

<style scoped>
.login-page {
  min-height: 100%;
  padding: 24px 16px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #0b3d91 0%, #1677ff 55%, #4d94ff 100%);
  position: relative;
  overflow-y: auto;
}

.login-card {
  position: relative;
  z-index: 1;
  width: 420px;
  max-width: 100%;
  padding: 38px 36px 26px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.98);
  box-shadow: 0 24px 60px rgba(6, 26, 64, 0.35);
}

.brand {
  text-align: center;
  margin-bottom: 26px;
}

.logo {
  display: inline-block;
  padding: 6px 14px;
  margin-bottom: 14px;
  border-radius: 8px;
  background: var(--el-color-primary);
  color: #fff;
  font-weight: 700;
  letter-spacing: 2px;
}

.brand h1 {
  margin: 0 0 8px;
  font-size: 19px;
  font-weight: 600;
  color: #14233c;
}

.brand p {
  margin: 0;
  font-size: 12px;
  letter-spacing: 1px;
  color: #8a97ab;
}

.submit-btn {
  width: 100%;
  margin-top: 6px;
  height: 44px;
  font-size: 15px;
  letter-spacing: 4px;
}

.register-link {
  margin-top: 16px;
  text-align: center;
  font-size: 13px;
  color: #8a97ab;
}

@media (max-width: 480px) {
  .login-page {
    padding: 20px 14px;
  }

  .login-card {
    width: 100%;
    padding: 26px 20px 20px;
    border-radius: 14px;
  }

  .brand h1 {
    font-size: 17px;
  }
}

@media (max-height: 560px) {
  .login-page {
    align-items: flex-start;
  }
}
</style>
