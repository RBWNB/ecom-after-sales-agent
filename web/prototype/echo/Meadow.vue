<template>
  <svg class="meadow" viewBox="0 0 600 230" aria-hidden="true">
    <g fill="#fffdf1">
      <path d="M55 86q0-11 17-10c3-23 36-25 42-4q24-2 24 14z"/>
      <path d="M460 55q3-13 16-12c5-30 44-25 48-4q24 0 24 16z"/>
    </g>
    <path d="M0 230Q145 105 320 164T600 95V230" fill="#f6d58d"/>
    <path d="M110 230Q225 142 335 175Q430 187 600 124V230" fill="#acbc8c"/>
    <g fill="#fff9df">
      <path d="M461 171v-58l31-26 34 27v57"/>
      <path fill="#cb6947" d="M451 119l41-37 44 37h-15l-29-25-28 25z"/>
      <path fill="#b47847" d="M484 166v-22a9 9 0 0 1 18 0v22"/>
      <circle cx="492" cy="117" r="6" fill="#f4b750"/>
    </g>
    <g fill="#728f6f">
      <ellipse cx="553" cy="125" rx="19" ry="44"/><ellipse cx="441" cy="147" rx="12" ry="28"/>
      <ellipse cx="163" cy="167" rx="13" ry="28"/>
      <path d="M340 230Q476 122 600 152V230"/>
    </g>
    <path d="M0 230Q95 151 270 195T600 187V230" fill="#fce8ac"/>
    <path d="M280 230Q456 176 600 190V230" fill="#94a974"/>
    <path d="M477 175q-123 1-168 55h73q-25-26 95-55" fill="#fff3d7"/>
    <g fill="#fff7cf"><circle v-for="n in 14" :key="n" :cx="423+n*12" :cy="197+n*31%34" :r="n%3+1"/></g>
  </svg>
</template>
