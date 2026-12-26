<script setup>
import { Check } from '@element-plus/icons-vue'
defineProps({signed:Boolean})
</script>
<template>
  <div class="trace">
    <span v-for="(label,i) in ['已下单','已发货',signed?'已签收':'待签收']" :key="label"
          :class="{done:i<2||signed}" :style="{'--i':i}">
      <b><Check v-if="i<2||signed"/></b>{{label}}
    </span>
  </div>
</template>
