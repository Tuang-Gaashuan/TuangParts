<script setup>
import {useId} from 'vue'
const gid='chip'+useId().replace(/[^a-z0-9]/gi,'')
</script>
<template>
<svg class="chip-art" viewBox="0 0 304 220" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
 <defs>
  <linearGradient :id="gid+'metal'" x1="0" y1="0" x2=".15" y2="1">
   <stop stop-color="#fffbdd"/><stop offset=".4" stop-color="#ffce82"/><stop offset=".8" stop-color="#bf7550"/><stop offset="1" stop-color="#ffdfa1"/>
  </linearGradient>
  <linearGradient :id="gid+'case'" x1="0" y1="0" x2=".65" y2="1">
   <stop stop-color="#55616e"/><stop offset=".8" stop-color="#283343"/><stop offset="1" stop-color="#1c2635"/>
  </linearGradient>
  <g :id="gid+'leg'">
   <path d="M0 0v4l12 7v9l10 6v-4l-7-4v-9Z" fill="#8b643f"/>
   <path d="m0 0 6-3 15 9-6 3zM15 9l6-3v9l7 4-6 3-7-4z" :fill="'url(#'+gid+'metal)'"/>
   <path d="m22 22 6-3v4l-6 3z" fill="#deaa68"/>
  </g>
 </defs>
 <g stroke="currentColor" stroke-width="1.15" opacity=".52" stroke-linejoin="round">
  <path d="m5 60 34 20h28l22 13M3 124l34-19h43M21 154l33-19h21l29-16M24 169l39-23h13l36-21m40 20v45l-32 18M101 194l33-18v-30m37-15v49l29 16h33l25 14M295 47l-42 25h-25l-48 28M299 106l-34-19h-31l-25 15m89 49-40-23h-23l-14-8M290 174l-41-24h-24l-24-13M84 16l36 21v30M177 8l-24 14v30m100-25-43 25h-32"/>
  <g v-for="([x,y],i) in [[5,60],[3,124],[21,154],[24,169],[120,208],[101,194],[258,210],[295,47],[299,106],[298,151],[290,174],[84,16],[177,8],[253,27]]" :key="i"><circle :cx="x" :cy="y" r="2.5"/></g>
  <path stroke-dasharray="3 5" d="M16 112 152 33l136 79-136 79zM152 31V8M66 64V45m172 19V45M66 161v16m172-16v16"/>
 </g>
 <path d="m47 117 105-61 105 61-105 61z" fill="#080e1b" opacity=".35"/>
 <g v-for="s in [1,-1]" :key="s" :transform="s<0?'translate(304 0) scale(-1 1)':''">
  <use v-for="n in 8" :key="n" :href="'#'+gid+'leg'" :transform="'translate('+(145+9*n)+' '+(56+5.2*n)+') scale(1 -1)'"/>
 </g>
 <path d="M68 83 152 36l84 47v28l-84 49-84-49z" fill="#101924" stroke="#8093a2" stroke-width="1"/>
 <path d="m69 84 83 48v27l-83-48z" fill="#25313d"/>
 <path d="m69 98 83 48 83-48" stroke="#070d1b" stroke-width="2"/>
 <g v-for="s in [1,-1]" :key="'f'+s" :transform="s<0?'translate(304 0) scale(-1 1)':''">
  <use v-for="n in 8" :key="n" :href="'#'+gid+'leg'" :transform="'translate('+(151+9*n)+' '+(145-5.2*n)+')'"/>
 </g>
 <path d="m68 83 84-49 84 49-84 49z" :fill="'url(#'+gid+'case)'" stroke="#a8b3bf" stroke-width="1"/>
 <path d="m76 83 76-44 76 44-76 44z" stroke="#fff" stroke-opacity=".22"/>
 <ellipse cx="152" cy="115" rx="4" ry="2.3" fill="#141e28" stroke="#6a7986"/>
 <g transform="matrix(.86 -.5 .86 .5 103 84)">
  <path d="M0 0H48V9H29V39H19V9H0Z" fill="currentColor"/>
  <path d="M0 16H11V33M48 16H38V33" stroke="currentColor" stroke-width="4"/><circle cx="11" cy="36" r="4" fill="currentColor"/><circle cx="38" cy="36" r="4" fill="currentColor"/>
 </g>
 <path d="m153 99 32-18m-28 20 20-11m-15 14 30-17" stroke="#97a9bd" stroke-width="1.5" stroke-dasharray="1 1 4 1 3 1"/>
</svg>
</template>
