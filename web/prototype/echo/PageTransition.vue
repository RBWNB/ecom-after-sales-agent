<script setup>
import { enabled } from './motion'
defineProps({ page:String })
</script>
<template>
  <main>
    <Transition name="page" :duration="enabled ? { enter:300, leave:160 } : 0">
      <section :key="page" class="scene"><slot/></section>
    </Transition>
  </main>
</template>
