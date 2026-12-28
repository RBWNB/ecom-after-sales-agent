<template>
<svg viewBox="0 0 440 280" aria-hidden="true" class="listener">
  <defs>
    <radialGradient id="lemon" cx=".36" cy=".19" r=".82">
      <stop stop-color="#fff7be"/><stop offset=".63" stop-color="#ffda6e"/><stop offset=".89" stop-color="#ffc445"/><stop offset="1" stop-color="#f6a037"/>
    </radialGradient>
    <linearGradient id="shell" x2=".36" y2="1">
      <stop stop-color="#ffad83"/><stop offset=".42" stop-color="#ed7455"/><stop offset="1" stop-color="#ac392b"/>
    </linearGradient>
    <linearGradient id="foam" x2=".5" y2="1">
      <stop stop-color="#fff5df"/><stop offset=".65" stop-color="#ffe9be"/><stop offset="1" stop-color="#dc9c68"/>
    </linearGradient>
    <radialGradient id="shade"><stop stop-color="#c27936" stop-opacity=".36"/><stop offset="1" stop-color="#ce7b30" stop-opacity="0"/></radialGradient>
    <radialGradient id="bubble" cx=".36" cy=".28" r=".73"><stop stop-color="white" stop-opacity=".6"/><stop offset=".5" stop-color="#fff6de" stop-opacity=".1"/><stop offset="1" stop-color="#f7af5b" stop-opacity=".55"/></radialGradient>
    <g id="orb"><circle r="15" fill="url(#bubble)" stroke="#fff9e9" stroke-width="1.5"/><path d="M-10-4q2-6 9-6" fill="none" stroke="white" stroke-width="3" stroke-linecap="round"/></g>
    <path id="shine" d="M0-13Q1-1 11 0Q1 1 0 13Q-1 1-11 0Q-1-1 0-13"/>
    <g id="ear">
      <rect x="-12" y="-37" width="31" height="74" rx="15" fill="#963429"/>
      <rect x="-8" y="-35" width="30" height="71" rx="14" fill="url(#foam)"/>
      <rect x="-25" y="-32" width="29" height="64" rx="14" fill="url(#shell)"/>
      <ellipse cx="-22" rx="10" ry="22" fill="url(#shell)" stroke="#ef8262" stroke-width="2"/>
      <path d="M-24-14q2-4 4-4" stroke="#ffccb0" stroke-width="3" stroke-linecap="round"/>
    </g>
  </defs>
  <g fill="none" stroke="white" opacity=".6">
    <circle cx="220" cy="143" r="128"/><circle cx="220" cy="143" r="158"/><circle cx="220" cy="143" r="191"/>
  </g>
  <ellipse cx="220" cy="251" rx="97" ry="13" fill="url(#shade)"/>
  <g class="float">
    <g transform="rotate(-9 220 150)">
      <path d="M122 150C110 5 330 5 318 150" stroke="#923525" stroke-width="21" fill="none"/>
      <path d="M122 148C110 4 330 4 318 148" stroke="url(#shell)" stroke-width="17" fill="none"/>
      <path d="M130 97C160 15 290 20 311 106" stroke="#ffbe95" stroke-width="3" fill="none" stroke-linecap="round"/>
      <path d="M132 155C128 40 299 35 309 147C316 212 251 249 184 226Q159 239 130 231Q124 229 131 222Q148 209 146 198Q132 178 132 155" fill="url(#lemon)" stroke="#fff4b5" stroke-width="2"/>
      <path d="M163 105q13-19 40-21" stroke="#fffce5" fill="none" stroke-width="9" stroke-linecap="round"/>
      <circle cx="214" cy="83" r="3.5" fill="#fffef0"/>
      <g fill="#fc9160"><ellipse cx="171" cy="167" rx="13" ry="6"/><ellipse cx="266" cy="167" rx="13" ry="6"/></g>
      <g fill="#5e3223" class="eyes"><ellipse cx="190" cy="150" rx="6" ry="10"/><ellipse cx="247" cy="150" rx="6" ry="10"/></g>
      <path d="M204 165Q218 169 231 165C229 193 207 193 204 165" fill="#713021"/>
      <path d="M209 179Q217 172 227 179Q218 192 209 179" fill="#ff8567"/>
      <use href="#ear" transform="translate(129 153) rotate(-10)"/>
      <use href="#ear" transform="translate(311 153) scale(-1 1) rotate(-10)"/>
      <ellipse cx="277" cy="206" rx="17" ry="13" fill="url(#lemon)" transform="rotate(-35 277 206)"/>
    </g>
  </g>
  <g class="spark"><use href="#shine" x="91" y="84" fill="#f89f2a"/><use href="#shine" x="350" y="186" fill="#fff"/><use href="#shine" x="325" y="40" fill="#fff"/></g>
  <use href="#orb" transform="translate(46 163) scale(.65)"/><use href="#orb" transform="translate(375 101) scale(1.1)"/>
  <use href="#orb" transform="translate(115 233) scale(.82)"/>
  <g fill="#b8543a" class="notes"><path d="M0 0v27a8 6-20 1 1-4-5V-5l28-4v29a8 6-20 1 1-4-5V-2Z" transform="translate(72 122) rotate(-16) scale(.9)"/><path d="M0 0v27a8 6-20 1 1-4-5V-5Q3-4 9 1T13 14Q7 5 0 6" transform="translate(351 58) rotate(17) scale(.85)"/></g>
</svg>
</template>
