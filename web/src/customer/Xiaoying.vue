<script setup>
defineProps({ small:Boolean, entering:Boolean })
</script>
<template>
  <span class="portrait" :class="{ mini:small, entering }" aria-hidden="true">
    <span class="mascot"><i></i><b></b></span>
  </span>
</template>
<style scoped>
.portrait { flex:none; display:inline-block; }
.mascot {
  position:relative; display:block; font-size:78px; width:1em; height:.88em;
  background:radial-gradient(circle at 40% 24%,#fff6ba,#ffcd69 55%,#e79632);
  border-radius:52% 52% 52% 16%; transform:rotate(-6deg);
  box-shadow:inset 0 2px 3px #fff9,0 8px 14px #a060181f,0 0 0 7px #ffbf4329,0 0 0 14px #ffbf4317;
}
.mascot::before,.mascot::after,.mascot i,.mascot b { content:''; position:absolute; }
.mascot i { top:36%; left:31%; width:.075em; height:.135em; border-radius:50%; background:#592f20; box-shadow:.32em 0 #592f20; }
.mascot b { width:.19em; height:.11em; left:41%; top:55%; border: .04em solid #592f20; border-top:0; border-radius:0 0 1em 1em; }
.mascot::before,.mascot::after { content:'✦'; font-size:.35em; color:#d8801b; right:-23%; top:-37%; }
.mascot::after { font-size:.2em; right:108%; top:63%; }

.portrait.mini { vertical-align:middle; margin:3px 10px 6px 3px; }
.portrait.mini .mascot { font-size:24px; box-shadow:none; }
@media(max-width:600px) { .mascot { font-size:46px; } }
@media(prefers-reduced-motion:no-preference) {
  .portrait.entering { animation:xiaoying-pop 560ms cubic-bezier(.2,.75,.25,1); transform-origin:50% 85%; }
  @keyframes xiaoying-pop {
    from { scale:.58; translate:0 12px; opacity:.35; }
    58% { scale:1.12; translate:0 -4px; opacity:1; }
    80% { scale:.96; translate:0 1px; }
    to { scale:1; translate:0 0; }
  }
  .portrait:not(.mini) { view-transition-name:xiaoying; }
  .portrait:not(.mini) .mascot { animation:breathe 2.2s ease-in-out 2; }
  @keyframes breathe { 50% { scale:1.065; translate:0 -3px; } }
}
</style>
<style>
html.dark .portrait .mascot { transform:none; background:radial-gradient(ellipse at 50% 65%,#fff7bd,#95dfbf 55%,#3f9881); border-radius:40%; box-shadow:inset 0 3px 4px #fffa,0 0 0 8px #56b9971c; }
html.dark .portrait .mascot::before,html.dark .portrait .mascot::after { content:''; width:52%; left:24%; height:12%; top:-8%; border-radius:6px; background:#226451; }
html.dark .portrait .mascot::after { top:96%; box-shadow:0 .5em 0 -.15em #ddb15b; }
html.dark .portrait:not(.mini) .mascot {
  box-shadow:inset 0 3px 4px #fffa, 0 0 0 8px #56b9971c, 0 0 28px #85f7c466;
}
@media (prefers-reduced-motion:no-preference) {
  /* 单独合成头像，让它在主题扩散到欢迎卡时眨眼变身。 */
  ::view-transition-old(xiaoying) { animation:fade-away 600ms ease-in-out both; }
  ::view-transition-new(xiaoying) { animation:light-up 600ms ease-in-out both; }
  html.theme-switching .portrait:not(.mini) .mascot i { animation:xiaoying-blink 600ms ease both; }
  html.dark .portrait:not(.mini) .mascot { animation:xiaoying-sway 2.4s ease-in-out 2; transform-origin:50% 0; }
  @keyframes fade-away {
    0%, 24% { opacity:1; scale:1; }
    55%, 100% { opacity:0; scale:.8; }
  }
  @keyframes light-up {
    0%, 26% { opacity:0; scale:.8; }
    56% { opacity:1; scale:.92; }
    78% { scale:1.055; }
    100% { opacity:1; scale:1; }
  }
  @keyframes xiaoying-blink {
    0%, 38%, 66%, 100% { scale:1 1; }
    51% { scale:1 .1; }
  }
  @keyframes xiaoying-sway {
    25% { rotate:4deg; }
    75% { rotate:-4deg; }
  }
}
</style>
