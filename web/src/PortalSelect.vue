<script setup>
import { ElOption, ElSelect } from 'element-plus'
import 'element-plus/es/components/select/style/css'

defineProps({
  label: { type: String, required: true },
  options: { type: Array, required: true },
  modelValue: [String, Number],
  disabled: Boolean,
  placeholder: String,
  // 原生模态框外的节点不可交互，菜单需挂到当前 dialog。
  appendTo: Object,
})
defineEmits(['update:modelValue'])
// 空字符串可表示“全部”或“建立新档案”，不能让选择器将它渲染成占位符。
const emptyValues = [null, undefined]
</script>

<template>
  <ElSelect class="portal-select" popper-class="portal-options" :aria-label="label"
    :append-to="appendTo" :placeholder="placeholder"
    :model-value="modelValue" :empty-values="emptyValues" :disabled="disabled"
    :show-arrow="false" :offset="6" :persistent="false"
    @update:model-value="$emit('update:modelValue', $event)">
    <ElOption v-for="item in options" :key="item.value" :value="item.value" :label="item.label"/>
  </ElSelect>
</template>

<style>
/* 菜单可挂载在 body 或 dialog，日夜配色取自根节点，避免继承页面局部样式。 */
.portal-select.el-select {
  min-width:0;
  --el-text-color-regular:var(--night-text,var(--text-1,#242626));
  --el-fill-color-light:var(--night-raised,#f8f5f0);
  --el-text-color-placeholder:var(--night-muted,#756f66);
}
.portal-select .el-select__wrapper {
  min-height:40px; padding:0 10px; gap:6px; border-radius:11px;
  border:1px solid var(--night-control,#dedad3); background:var(--night-panel,#fff);
  box-shadow:none; font-size:13px; font-weight:400; text-align:left;
  transition:border-color .16s,box-shadow .16s;
}
.portal-select .el-select__wrapper.is-hovering:not(.is-focused) {
  border-color:var(--night-muted,#b5a79c); box-shadow:none;
}
.portal-select .el-select__wrapper.is-focused {
  border-color:var(--night-accent,#a23a2f); box-shadow:0 0 0 3px rgba(164,59,48,.14);
}
#app .portal-select input.el-select__input,
#app .portal-select input.el-select__input:focus {
  min-height:0; padding:0; border:none; outline:none; background:transparent; box-shadow:none;
}
.portal-options.el-popper {
  --el-bg-color-overlay:var(--night-panel,#fff);
  --el-border-color-light:var(--night-edge,#ebe6df);
  --el-text-color-regular:var(--night-text,var(--text-1,#242626));
  --el-color-primary:var(--night-accent,#a23a2f);
  --el-fill-color-light:var(--night-raised,#f8f5f0);
  max-width:calc(100vw - 24px); border-radius:14px; overflow:hidden; box-shadow:0 8px 24px #4e32151c,0 2px 5px #4e321509;
}
.portal-options .el-select-dropdown__wrap { max-height:min(370px, 44dvh); }
.portal-options .el-select-dropdown__list { padding:5px; }
.portal-options .el-select-dropdown__item {
  padding:8px 28px 8px 10px; border-radius:9px; min-height:36px; height:auto; line-height:20px;
  white-space:normal; overflow-wrap:anywhere; font-size:13px;
}
.portal-options .el-select-dropdown__item.is-selected {
  color:var(--night-accent,#a23a2f); background:var(--night-tint,#fcece7); font-weight:600;
}
.portal-options .el-select-dropdown__item.is-selected::after {
  content:''; position:absolute; right:13px; top:calc(50% - 7px); width:5px; height:10px;
  border:solid currentColor; border-width:0 2px 2px 0; transform:rotate(45deg);
}
@media (pointer:coarse) {
  .portal-options .el-select-dropdown__item { padding-block:11px; }
}
</style>
