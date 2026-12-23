import {t} from './i18n.js'
import {icon} from './graphics.js'

// WebGradients stops (https://webgradients.com/), accent, button shade, two chart colors.
const classic = [
  ['sharpBlues',   '#00c6fb','#005bea','#005bea','#0078af','#00b9df','#8a75ed'],
  ['aquaGuidance', '#007adf','#00ecbc','#006d64','#0069bd','#00c6ac','#9571ec'],
  ['grownEarly',   '#0ba360','#3cba92','#006849','#167446','#45bf8a','#668af0'],
  ['morpheusDen',  '#30cfd0','#330867','#531585','#00737e','#28bcc9','#dd89bc'],
  ['deepBlue',     '#6a11cb','#2575fc','#1754cc','#6a11cb','#9247ee','#02bcbe'],
  ['smartIndigo',  '#b224ef','#7579ff','#5540cb','#9126bb','#cc65ed','#14b2c5'],
  ['nightParty',   '#0250c5','#d43f8d','#ad206d','#0250c5','#2472e8','#05bdc7'],
  ['orangeJuice',  '#fc6076','#ff9a44','#a64b00','#ba3350','#f86b7a','#567de5'],
  ['sunnyMorning', '#f6d365','#fda085','#9c431a','#916300','#efba37','#428bca'],
  ['nightSky',     '#1e3c72','#2a5298','#2a5298','#1e3c72','#72a2e5','#13b1c6'],
]
// Pastel buttons use the original gradient with the button shade as foreground.
const pastels = [
  ['winterNeva',    '#a1c4fd','#c2e9fb','#3164a3','#16395f','#64c5d9','#ac91e1'],
  ['temptingAzure', '#84fab0','#8fd3f4','#12716f','#114745','#66b9e3','#a795dd'],
  ['softGrass',     '#c1dfc4','#deecdd','#41704e','#24442c','#92bd78','#779ccf'],
  ['zeusMiracle',   '#cd9cf2','#f6f3ff','#71469c','#422060','#c58bde','#64bfc5'],
  ['japanBlush',    '#ddd6f3','#faaca8','#995274','#59263c','#afa0dc','#58b8bc'],
  ['juicyPeach',    '#ffecd2','#fcb69f','#a04f2a','#632c17','#edac68','#6aa7d4'],
]
const palettes = [...classic,...pastels]
const panel = document.getElementById('palettePanel')
const saved = localStorage.getItem('waves.palette')
let selected = palettes.find(([key])=>key===saved) || palettes[0]

function apply(palette) {
  const [,firstStop,lastStop,ink,button,second,third] = palette
  document.documentElement.toggleAttribute('data-pastel',pastels.includes(palette))
  const style = document.documentElement.style
  for (const [name,value] of Object.entries({firstStop,lastStop,ink,button,second,third})) {
    style.setProperty('--'+name,value)
  }
}
apply(selected)

// Both the dashboard and the team shadow root inherit these preferences.
const controlGroups = {
  controlStyle: ['soft','outline'],
  controlShape: ['small','standard','round']
}
function setControl(group, value, save = true) {
  const choices = controlGroups[group]
  if (!choices.includes(value)) value = group === 'controlShape' ? 'standard' : 'soft'
  document.documentElement.dataset[group] = value
  if (save) localStorage.setItem('waves.'+group,value)
  for (const b of panel.querySelectorAll(`[data-control="${group}"]`)) {
    b.setAttribute('aria-pressed', String(b.value === value))
  }
}
for (const group of Object.keys(controlGroups)) {
  setControl(group,localStorage.getItem('waves.'+group),false)
}
function controlPreferences() {
  return `<section class="controlPreferences" aria-labelledby="controlHeading">
    <h4 id="controlHeading">${t('controlHeading')}</h4>
    ${Object.entries(controlGroups).map(([group,values])=>`
      <div><span id="${group}">${t(group)}</span><div role="group" aria-labelledby="${group}">
        ${values.map(value=>`<button type="button" data-control="${group}" value="${value}"
          aria-pressed="${value===document.documentElement.dataset[group]}">${t('control_'+value)}</button>`).join('')}
      </div></div>`).join('')}
  </section>`
}

export function paletteButton() {
  return `<button type="button" class="plain paletteButton" popovertarget="palettePanel"
    aria-haspopup="dialog" aria-label="${t('themeSettings')}" title="${t('themeSettings')}">
    <i aria-hidden="true"></i><span>${t('theme')}</span></button>`
}

function choose(palette) {
  selected = palette
  apply(selected)
  localStorage.setItem('waves.palette',selected[0])
  for (const button of panel.querySelectorAll('[data-palette]')) {
    button.setAttribute('aria-pressed',button.dataset.palette===selected[0])
  }
}

function paletteGroup(title,items) {
  return `<h4 id="${title}">${t(title)}</h4>
    <div class="palettes" role="group" aria-labelledby="${title}">${items.map(([key,start,end])=>
      `<button type="button" data-palette="${key}" aria-pressed="${key===selected[0]}" title="${start} → ${end}">
        <i style="background:linear-gradient(115deg,${start},${end})">${icon('check',16)}</i>${t(key)}
      </button>`).join('')}
    </div>`
}

panel.addEventListener('beforetoggle',event=>{
  if (event.newState==='closed') return apply(selected)
  panel.innerHTML = `
    <div class="panelHead"><h3 id="paletteTitle">${t('themeSettings')}</h3>
      <button type="button" class="plain" popovertarget="palettePanel" popovertargetaction="hide"
        aria-label="${t('close')}">${icon('close')}</button>
    </div>
    <div class="paletteList">
      ${controlPreferences()}
      ${paletteGroup('classicColors',classic)}
      ${paletteGroup('pastelColors',pastels)}
    </div>
    <footer><a href="https://webgradients.com/" target="_blank" rel="noopener noreferrer">WebGradients ↗</a>
      <button type="button" class="link">${t('resetPalette')}</button></footer>`
  panel.querySelectorAll('[data-palette]').forEach(button=>{
    const palette = palettes.find(([key])=>key===button.dataset.palette)
    button.onpointerenter = e=>{ if (e.pointerType==='mouse') apply(palette) }
    button.onpointerleave = ()=>apply(selected)
    button.onclick = ()=>choose(palette)
  })
  for (const b of panel.querySelectorAll('[data-control]')) {
    b.onclick = ()=>setControl(b.dataset.control,b.value)
  }
  panel.querySelector('footer button').onclick = ()=>{
    choose(palettes[0])
    for (const group of Object.keys(controlGroups)) setControl(group,null)
  }
})
panel.addEventListener('toggle',event=>{
  if (event.newState==='open') panel.querySelector('.paletteList').scrollTop = 0
})
