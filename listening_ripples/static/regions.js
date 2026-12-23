import {outlines, lakes, sea} from './province-paths.js'
import {lang, t} from './i18n.js'
import {icon} from './graphics.js'

// Text anchors in the base SVG. Small regions use an external label and a leader.
const labels = {
  黑龙江:['Heilongjiang',558,94],吉林:['Jilin',557,144],辽宁:['Liaoning',519,173],
  河北:['Hebei',442,217],山东:['Shandong',477,248],江苏:['Jiangsu',498,293],
  浙江:['Zhejiang',509,344],安徽:['Anhui',469,310],河南:['Henan',428,288],
  山西:['Shanxi',412,239],陕西:['Shaanxi',371,278],甘肃:['Gansu',317,269],
  湖北:['Hubei',416,325],江西:['Jiangxi',458,371],湖南:['Hunan',408,376],
  贵州:['Guizhou',345,382],四川:['Sichuan',297,331],云南:['Yunnan',276,414],
  青海:['Qinghai',242,254],海南:['Hainan',384,494],重庆:['Chongqing',359,341],
  天津:['Tianjin',538,216,469,207],北京:['Beijing',510,194,456,195],
  宁夏:['Ningxia',346,234],内蒙古:['Inner Mongolia',405,174],新疆:['Xinjiang',137,152],
  西藏:['Tibet',133,290],上海:['Shanghai',557,315,526,314],澳门:['Macao',432,485,437,448],
  台湾:['Taiwan',548,441,530,419],福建:['Fujian',490,391],广西:['Guangxi',373,426],
  广东:['Guangdong',435,428],香港:['Hong Kong',484,462,446,448],
}
export const regionName = name => {
  if (!Object.hasOwn(labels,name)) return t('geoUnknown')
  return lang==='en' ? labels[name][0] : name
}
const modeLabel = mode => t(mode==='region'?'geoRegion':'geoPlace')
const fmt = n => n.toLocaleString(lang)

export function regionDetails(item) {
  const places = item.places?.map(regionName).join(' / ')
  if (!item.region && !places) return ''
  return `<p class="geoDetails">${item.region?modeLabel('region')+' · '+regionName(item.region):''}
    ${places?`<span>${modeLabel('place')} · ${places}</span>`:''}</p>`
}

function mapShape(name, area, max, selected) {
  const [en,x,y,px,py]=labels[name]
  const value=area?.total||0
  const intensity=value ? Math.round(18+78*Math.sqrt(value/max)) : 0
  const text=lang==='en'?en:name
  const summary=[regionName(name),t('volume')+' '+fmt(value),t('negative')+' '+fmt(area?.negative||0),
                 t('geoAlerts')+' '+fmt(area?.alerts||0)].join(' · ')
  const action=value?`data-action="geoSelect" data-region="${name}"`:''
  const active=selected===name?'selected':''
  const label=value || !max?`<g class="geoLabel ${px?'leader':''} ${value?'':'unmapped'}">
    ${px?`<path d="M${px} ${py} L${x} ${y}"/><circle cx="${px}" cy="${py}" r="4"/>`:''}
    <text x="${x}" y="${y}" dy=".35em">${text}</text></g>`:''
  return {
    area:`<g class="geoArea ${active}" style="--density:${intensity}%" data-area="${name}" ${action}
        data-summary="${summary}">${outlines[name]}</g>`,
    label:`<g ${action} data-area="${name}" data-summary="${summary}">${label}</g>`
  }
}

export function regionPanel(data,mode,selected) {
  if (!data.geography) return ''
  const {covered,areas}=data.geography[mode]
  const unknown=data.total-covered
  const ranked=Object.keys(labels).filter(k=>areas[k]?.total).sort((a,b)=>areas[b].total-areas[a].total)
  const max=areas[ranked[0]]?.total||0
  const shapes=Object.keys(labels).map(key=>mapShape(key,areas[key],max,selected))
  const rows=ranked.map((k,i)=>{
    const a=areas[k]
    return `<button type="button" data-action="geoSelect" data-region="${k}" class="geoRow"
        aria-pressed="${selected===k}">
        <span><small>${i+1}</small>${regionName(k)}</span>
        <i><i style="width:${100*a.total/max}%"></i></i>
        <b>${fmt(a.total)}</b><span class="${a.negative?'negative':''}">${fmt(a.negative)}</span><span>${fmt(a.alerts)}</span>
      </button>`
  }).join('')
  return `<article class="geoPanel">
    <div class="panelHead">
      <h3>${icon('map')}${t('geoTitle')}<small>${t('geoCovered',fmt(covered)+' / '+fmt(data.total))}</small></h3>
      <div class="geoActions">
        ${selected?`<button data-action="geoClear">${regionName(selected)} · ${t('geoBack')} ${icon('close',14)}</button>`:''}
        <div class="geoModes" role="group" aria-label="${t('geoTitle')}">
          ${['region','place'].map(k=>`<button type="button" data-action="geoMode" data-region="${k}" aria-pressed="${mode===k}">${modeLabel(k)}</button>`).join('')}
        </div>
      </div>
    </div>
    <div class="geoBody">
      <div class="geoCanvas">
        <svg class="geoMap" viewBox="-6 -5 674 524" aria-hidden="true">
          ${shapes.map(x=>x.area).join('')}
          <g class="geoLakes">${lakes}</g>
          <g class="geoSea"><rect x="584" y="383" width="77" height="132" rx="4"/>
            <g transform="translate(589 385) scale(.33) translate(-350 -375)">${sea}${outlines.海南}</g>
            <text x="622" y="509">${t('geoIslands')}</text>
          </g>
          ${shapes.map(x=>x.label).join('')}
        </svg>
        <div class="geoLegend">${t('geoFew')}<i></i>${t('geoMany')}</div>
        <div class="geoHover" hidden></div>
      </div>
      <div class="geoStats">
        <div class="geoIntro"><small>${rows?t('geoDrill'):''}</small>
          ${unknown?`<button type="button" data-action="geoSelect" data-region="unknown" aria-pressed="${selected==='unknown'}">${t('geoUnknown')} · ${fmt(unknown)}</button>`:''}
        </div>
        ${rows?`<div class="geoRow geoHead"><span>${t('geoName')}</span><i></i><span>${t('volume')}</span>
          <span>${t('negative')}</span><span>${t('geoAlerts')}</span></div>
          <div class="geoRanks">${rows}</div>`:`<div class="geoEmpty">${icon('map',26)}<strong>${t('geoEmpty')}</strong>
            <p>${t(mode==='region'?'geoNoRegion':'geoNoPlace')}</p></div>`}
        <small>${t(mode==='region'?'geoRegionNote':'geoPlaceNote')}</small>
      </div>
    </div>
    <a class="geoCredit" href="https://commons.wikimedia.org/wiki/File:China_administrative_offical.svg"
       target="_blank" rel="noopener noreferrer">${t('geoBase')} · Maitian MaiLin · CC0 ${icon('external',11)}</a>
  </article>`
}

export function bindRegionPanel(root) {
  const panel=root.querySelector('.geoPanel')
  if (!panel) return
  const tip=panel.querySelector('.geoHover')
  const areas=panel.querySelectorAll('.geoArea')
  function highlight(target) {
    const name=target.closest('[data-area],.geoRow[data-region]')?.dataset
    for (const area of areas) area.classList.toggle('hot',area.dataset.area===(name?.area||name?.region))
    tip.hidden=!name?.summary
    if (name?.summary) tip.textContent=name.summary
  }
  panel.onpointerover=e=>{if(e.pointerType!=='touch') highlight(e.target)}
  panel.onpointerleave=()=>highlight(panel)
  panel.onfocusin=e=>highlight(e.target)
  panel.onfocusout=()=>highlight(panel)
}
