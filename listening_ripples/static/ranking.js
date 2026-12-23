import {icon} from './graphics.js'
import {lang,t} from './i18n.js'

const keys=['likes','comments','shares','favorites']
const count=n=>n==null?'—':n.toLocaleString(lang)
const short=n=>n<100000?count(n):new Intl.NumberFormat(lang,{notation:'compact',maximumFractionDigits:1}).format(n)
const breakdown=item=>keys.map(k=>t(k)+' '+count(item[k])).join(' · ')

export function feedHeading(inbox,hot,total) {
  return `<div class="feedHeading">
    <div class="feedOrder" role="group" aria-label="${t('rankOrder')}">
      <button type="button" data-action="recentFirst" aria-pressed="${!hot}">${icon(inbox?'inbox':'radio',16)}${t(inbox?'inbox':'rankRecent')}</button>
      <button type="button" data-action="hotFirst" aria-pressed="${hot==='heat'}">${icon('heat',16)}${t('rankTitle')}</button>
      ${['growth','negative','risk'].map(k=>`<button type="button" data-action="${k}" aria-pressed="${hot===k}">${t(k+'Rank')}</button>`).join('')}
    </div>
    <small>${count(total)}</small>
  </div>`
}

export function rankingNote(data) {
  return `<div class="rankNote">${data.ranked_total?
    `<b>${t('rankCoverage',count(data.ranked_total)+' / '+count(data.total))}</b> ${t('rankFormula')}`:
    t(data.total?'rankEmpty':'none')}</div>`
}

export function rankHeading() {
  return `<span class="analysisLabel rankHeading">${t('rankHeat')}
    <button type="button" class="analysisInfo" aria-label="${t('rankHelp')}" aria-describedby="rankHelp">${icon('info',16)}</button>
    <span id="rankHelp" class="analysisTip" role="tooltip" tabindex="-1" popover="manual" hidden>
      <strong>${t('rankHelp')}</strong>
      <span>${t('rankFormula')}</span><span>${t('rankRule')}</span>
      <span>${t('rankMissing')}</span><span class="analysisCutoff">${t('rankRefresh')}</span>
    </span>
  </span>`
}

export function rankCell(item) {
  if (item.heat==null) return `<span class="rankCell unavailable" title="${t('rankNone')}" aria-label="${t('rankNone')}">—</span>`
  const rank=item.heat_rank
  const title=t('rankPosition',count(rank))+' · '+t('rankHeat')+' '+count(item.heat)+' · '+breakdown(item)
  return `<span class="rankCell" title="${title}" aria-label="${title}">
    <b class="${rank<=3?'podium place'+rank:''}">#${short(rank)}</b>${short(item.heat)}
  </span>`
}

export function rankSummary(item) {
  return `<small class="rankSummary">${item.heat==null?t('rankNone'):breakdown(item)}</small>`
}

export function rankDetails(item,time) {
  if (item.heat==null) return `<p class="rankMissing">${t('rankHeat')} · ${t('rankNone')}</p>`
  return `<div class="rankDetails">
    <div>${icon('heat',16)}${t('rankHeat')} <strong>${count(item.heat)}</strong>
      <b>${t('rankPosition',count(item.heat_rank))}</b>
    </div>
    <dl>${keys.map(k=>`<div><dt>${t(k)}</dt><dd>${count(item[k])}</dd></div>`).join('')}</dl>
    ${item.interaction_at!=null?`<small>${t('rankUpdate')} · ${time(item.interaction_at)} UTC</small>`:''}
    ${keys.some(k=>item[k]==null)?`<small>${t('rankMissing')}</small>`:''}
  </div>`
}
