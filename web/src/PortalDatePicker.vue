<script setup>
import { ElConfigProvider, ElDatePicker } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/es/components/date-picker/style/css'

defineProps({
  label: { type: String, required: true },
  modelValue: String,
  disabled: Boolean,
})
defineEmits(['update:modelValue'])
</script>

<template>
  <ElConfigProvider :locale="zhCn">
    <ElDatePicker class="portal-date" popper-class="portal-calendar" type="date"
      placement="bottom-start" :fallback-placements="['top-start','bottom-end','top-end']"
    :popper-options="{ modifiers: [{ name: 'preventOverflow', options: { padding: 8 } }] }"
    :aria-label="label" :disabled="disabled" :model-value="modelValue"
      format="YYYY/MM/DD" value-format="YYYY-MM-DD" placeholder="选择日期"
      @update:model-value="$emit('update:modelValue', $event || '')"/>
  </ElConfigProvider>
</template>

<style>
.portal-date.el-date-editor.el-input {
  width:100%; min-width:0; height:40px; font-size:13px; font-weight:400;
  --el-input-text-color:var(--night-text,var(--text-1,#242626));
  --el-input-icon-color:var(--night-muted,#756f66);
}
.portal-date .el-input__wrapper {
  padding:0 10px; border:1px solid var(--night-control,#dedad3); border-radius:11px;
  background:var(--night-panel,#fff); box-shadow:none;
  transition:border-color .16s,box-shadow .16s;
}
.portal-date .el-input__wrapper:hover {
  border-color:var(--night-muted,#b5a79c); box-shadow:none;
}
.portal-date .el-input__wrapper:is(.is-focus,:focus-within) {
  border-color:var(--night-accent,#a23a2f); box-shadow:0 0 0 3px rgba(164,59,48,.14);
}
#app .portal-date input.el-input__inner {
  min-height:0; min-width:0; padding:0; border:0; background:transparent; outline:none; box-shadow:none;
}
.portal-calendar.el-popper {
  --el-bg-color-overlay:var(--night-panel,#fff);
  --el-bg-color:var(--night-panel,#fff);
  --el-text-color-regular:var(--night-text,var(--text-1,#242626));
  --el-text-color-primary:var(--el-text-color-regular);
  --el-text-color-secondary:var(--night-muted,#756f66);
  --el-border-color-light:var(--night-edge,#ebe6df);
  --el-border-color-lighter:var(--el-border-color-light);
  --el-color-primary:var(--night-accent,#a23a2f);
  --el-fill-color-light:var(--night-raised,#f8f5f0);
  border:1px solid var(--el-border-color-light); border-radius:16px; overflow:hidden; box-shadow:0 8px 24px #4e32151c,0 2px 5px #4e321509;
}
.portal-calendar .el-popper__arrow { display:none; }
.portal-calendar .el-date-picker { width:min(328px,calc(100vw - 24px)); }
.portal-calendar .el-picker-panel__content { width:auto; margin:8px 12px 12px; }
.portal-calendar .el-date-picker__header {
  display:flex; align-items:center; justify-content:center; margin:10px 12px 4px;
}
.portal-calendar .el-picker-panel__icon-btn,
.portal-calendar .el-date-picker__header-label {
  min-height:32px; min-width:30px; margin:0; border-radius:9px; font-size:14px;
}
.portal-calendar .el-date-picker__header-label { font-weight:600; padding:0 5px; }
.portal-calendar .el-date-picker__prev-btn { margin-right:auto; }
.portal-calendar .el-date-picker__next-btn { margin-left:auto; }
.portal-calendar .el-date-picker__header-label { display:inline-flex; align-items:center; justify-content:center; }
.portal-calendar button:hover { background:var(--night-raised,#f8f5f0); }
.portal-calendar .el-date-table td .el-date-table-cell .el-date-table-cell__text {
  width:30px; height:30px; line-height:30px; border-radius:10px; font-size:13px;
}
.portal-calendar .el-date-table td.available:not(.current):hover .el-date-table-cell__text {
  background:var(--night-tint,#fcece7); color:var(--el-color-primary);
}
.portal-calendar .el-date-table td.current:not(.disabled) .el-date-table-cell__text {
  background:var(--el-color-primary); color:var(--night-action,#fff); font-weight:600;
}
.portal-calendar .el-date-table td.current:not(.disabled):focus-visible .el-date-table-cell__text { outline:none; }
.portal-calendar :is(button,td[tabindex],.el-date-picker__header-label):focus-visible {
  outline:none; border-radius:10px; box-shadow:inset 0 0 0 2px var(--el-color-primary);
}
@media(max-width:380px) {
  .portal-date .el-input__wrapper { padding-inline:6px; }
  .portal-date .el-input__prefix-inner > :last-child { margin-right:4px; }
  .portal-date.el-date-editor.el-input { font-size:12px; }
}
</style>
